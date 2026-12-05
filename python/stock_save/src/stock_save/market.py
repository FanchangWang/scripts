"""今日分时行情：交易时段内只读内存，绝不落盘。

为什么要单独一个模块：

- 15:20 的定时任务负责把当天完整的分钟线落盘。如果 Web 在盘中就把数据写进
  ``data/YYYY-MM-DD.json``，文件会变成「半天数据」，既污染归档，又会让定时任务
  每次都判定为「内容不同」而反复覆盖 + 推送通知。
- 所以交易时段内只把数据放在内存里返回给页面；收盘后（15:05 之后，留 5 分钟
  等最后一根 15:00 分钟线稳定）再访问，才顺手把当天数据落盘——此时数据已经
  完整，和定时任务写出的结果一致，不会互相干扰。
- 节假日不硬编码日历：雪球返回的分钟线日期不是今天，就说明今天没有行情。
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import threading
import time
from pathlib import Path
from typing import Callable

from stock_save.config import get_cookie
from stock_save.models import AppSettings
from stock_save.xueqiu import XueqiuClient

logger = logging.getLogger(__name__)

TZ = dt.timezone(dt.timedelta(hours=8))
WEEKDAY_NAMES = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

OPEN_AM = dt.time(9, 30)
CLOSE_AM = dt.time(11, 30)
OPEN_PM = dt.time(13, 0)
CLOSE_PM = dt.time(15, 0)
# 收盘后留缓冲：15:00 那根分钟线在收盘瞬间仍可能被刷新，过早落盘会写下不完整的一天。
PERSIST_AFTER = dt.time(15, 5)
CACHE_TTL_SECONDS = 20.0

SESSION_MESSAGES = {
    "weekend": "周六、周日没有行情，下一个交易日开盘后再来查看。",
    "pre_open": "09:30 开盘后这里会显示今天的实时分时曲线。",
    "holiday": "今天休市（节假日或停牌），没有分时数据。",
    "no_cookie": "雪球的 Cookie 已失效或未配置，无法读取今日行情。",
    "error": "没取到今日行情，可能是网络波动或接口异常，稍后重试即可。",
}

RawFetcher = Callable[[AppSettings], "tuple[dict | None, str | None]"]

_cache: dict = {"key": None, "at": 0.0, "value": None}
_cache_lock = threading.Lock()


def now_local() -> dt.datetime:
    return dt.datetime.now(TZ)


def market_phase(now: dt.datetime) -> str:
    """把当前时刻映射到交易时段。"""
    if now.weekday() >= 5:
        return "weekend"
    t = now.time()
    if t < OPEN_AM:
        return "pre_open"
    if t < CLOSE_AM:
        return "morning"
    if t < OPEN_PM:
        return "lunch"
    if t < CLOSE_PM:
        return "afternoon"
    return "closed"


def read_data_file(path: Path) -> dict | None:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError) as e:
        logger.debug(f"读取 {path} 失败: {e}")
        return None


def data_date(raw: dict) -> dt.date | None:
    items = (raw.get("data") or {}).get("items") or []
    for item in items:
        ts = item.get("timestamp")
        if ts:
            return dt.datetime.fromtimestamp(ts / 1000, TZ).date()
    return None


def to_items(raw: dict) -> list[dict]:
    """把雪球原始 items 转成页面用的 {time, price, timestamp}。"""
    out: list[dict] = []
    for item in (raw.get("data") or {}).get("items") or []:
        ts = item.get("timestamp")
        price = item.get("current")
        if not ts or price is None:
            continue
        local = dt.datetime.fromtimestamp(ts / 1000, TZ)
        out.append(
            {
                "time": f"{WEEKDAY_NAMES[local.weekday()]} {local:%H:%M}",
                "price": price,
                "timestamp": ts,
            }
        )
    return out


def fetch_raw(settings: AppSettings) -> tuple[dict | None, str | None]:
    """取一次原始分钟线；返回 (数据, 错误码)。"""
    cookie = get_cookie(settings.cookie_config_path)
    if not cookie.xq_a_token or not cookie.u:
        return None, "no_cookie"
    data = XueqiuClient(cookie, settings.stock_symbol).get_minute_data()
    if not data or not (data.get("data") or {}).get("items"):
        return None, "error"
    return data, None


def _failure_message(phase: str, error: str | None) -> str:
    return SESSION_MESSAGES.get(error or "error", SESSION_MESSAGES["error"])


def build_snapshot(
    settings: AppSettings,
    now: dt.datetime | None = None,
    fetcher: RawFetcher | None = None,
) -> dict:
    """构造今日行情快照（纯逻辑，便于固定时间测试）。

    交易日判定分两层：
    - 周末绝对不开盘，直接判定，不请求接口；
    - 周一至周五则完全以接口返回的数据日期为准（工作日可能是节假日，接口会给
      上一个交易日的分钟线，此时判定为非交易日），不靠日历硬编码。
    """
    now = now or now_local()
    phase = market_phase(now)
    today = now.date()
    snap: dict = {
        "date": f"{today:%Y-%m-%d}",
        "weekday": WEEKDAY_NAMES[now.weekday()],
        "phase": phase,
        "is_trading_day": False,
        "live": False,
        "persisted": False,
        "persisted_now": False,
        "items": [],
        "message": "",
        "as_of": f"{now:%H:%M:%S}",
    }

    if phase == "weekend":
        # 周六周日绝对不开盘，不必请求接口
        snap["message"] = SESSION_MESSAGES["weekend"]
        return snap

    if phase == "pre_open":
        # 开盘前接口只有上一交易日的线，判断不了今天是否开市，先只提示未开盘
        snap["message"] = SESSION_MESSAGES["pre_open"]
        return snap

    if phase == "closed":
        # 收盘后如果当天文件已存在，直接读文件：省一次请求，也保证页面与归档一致。
        raw = read_data_file(settings.data_dir / f"{today:%Y-%m-%d}.json")
        if raw and data_date(raw) == today:
            items = to_items(raw)
            if items:
                snap.update(
                    is_trading_day=True,
                    items=items,
                    persisted=True,
                    message="今日已收盘，数据已落盘",
                )
                return snap

    # 工作日：以接口返回的数据日期为准（节假日 / 停牌时接口给的是上一交易日的线）
    raw, error = (fetcher or fetch_raw)(settings)
    if error or not raw:
        snap["message"] = _failure_message(phase, error)
        return snap

    if data_date(raw) != today:
        snap["phase"] = "holiday"
        snap["message"] = SESSION_MESSAGES["holiday"]
        return snap

    items = to_items(raw)
    if not items:
        snap["message"] = SESSION_MESSAGES["error"]
        return snap

    snap.update(is_trading_day=True, items=items)

    if phase != "closed":
        snap["live"] = True
        if phase == "lunch":
            snap["message"] = "午间休市，显示上午行情（未落盘）"
        else:
            snap["message"] = "交易中，实时读取（未落盘）"
        return snap

    snap["message"] = f"今日已收盘，{PERSIST_AFTER:%H:%M} 后查看会自动落盘"
    if now.time() >= PERSIST_AFTER:
        # 只有收盘后数据已完整时才顺手落盘；盘中任何情况都不会走到这里。
        from stock_save.cli import save_data_to_file

        status = save_data_to_file(raw, settings, notify=False)
        snap["persisted"] = True
        snap["persisted_now"] = status in ("保存成功", "已覆盖")
        snap["message"] = (
            "今日已收盘，数据已落盘" if snap["persisted_now"] else "今日已收盘，数据已存在"
        )
    return snap


def fetch_today_snapshot(settings: AppSettings) -> dict:
    """带短缓存的今日快照：多个页面/多个标签页共用同一次请求。"""
    now = now_local()
    key = (f"{now:%Y-%m-%d}", settings.stock_symbol)
    with _cache_lock:
        fresh = (
            _cache["key"] == key
            and _cache["value"] is not None
            and (time.monotonic() - _cache["at"]) < CACHE_TTL_SECONDS
        )
        if fresh:
            return _cache["value"]

    value = build_snapshot(settings, now)
    with _cache_lock:
        _cache.update(key=key, at=time.monotonic(), value=value)
    return value


def clear_cache() -> None:
    with _cache_lock:
        _cache.update(key=None, at=0.0, value=None)