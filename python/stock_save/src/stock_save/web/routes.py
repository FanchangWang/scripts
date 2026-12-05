import datetime
import json
import logging
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from stock_save.cli import save_data_to_file
from stock_save.config import get_cookie, get_settings, save_cookie
from stock_save.market import PERSIST_AFTER, TZ, WEEKDAY_NAMES, fetch_today_snapshot
from stock_save.models import CookieConfig, DayData, StockData, WeekData
from stock_save.xueqiu import XueqiuClient

router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
logger = logging.getLogger(__name__)


def load_week_data(
    data_dir: Path,
    weeks: int = 4,
    today: dict | None = None,
    now: datetime.datetime | None = None,
) -> StockData:
    """按周汇总磁盘归档，并把今日实时行情挂到本周（磁盘上还没有今天文件时）。"""
    now = now or datetime.datetime.now(TZ)
    # 以快照日期为锚点：保证「今天」一定落在本周，不会因为跨日/时区漂移而漏掉注入
    if today and (date_str := today.get("date")):
        try:
            snap_day = datetime.date.fromisoformat(date_str)
        except ValueError:
            snap_day = None
        if snap_day and snap_day != now.date():
            now = datetime.datetime(
                snap_day.year, snap_day.month, snap_day.day,
                now.hour, now.minute, tzinfo=TZ,
            )
    stock_data = StockData(weeks=[])
    current = now

    live_date = None
    live_items = None
    if today and today.get("items") and today.get("is_trading_day"):
        try:
            live_date = datetime.date.fromisoformat(today["date"])
        except (KeyError, ValueError):
            live_date = None
        live_items = today["items"]

    week_labels = ["本周", "上周"] + [f"{i}周前" for i in range(3, weeks + 1)]

    for i in range(weeks):
        days_since_monday = current.weekday()
        monday = current - datetime.timedelta(days=days_since_monday)
        week_days: list[DayData] = []

        for j in range(5):
            date = monday + datetime.timedelta(days=j)
            if date.date() > now.date():
                break

            file_path = data_dir / f"{date.strftime('%Y-%m-%d')}.json"
            if not file_path.exists():
                continue

            try:
                with open(file_path, encoding="utf-8") as f:
                    raw = json.load(f)
            except (FileNotFoundError, json.JSONDecodeError) as e:
                logger.warning(f"读取文件失败: {file_path}: {e}")
                continue

            items = []
            for item in raw.get("data", {}).get("items", []):
                if ts := item.get("timestamp"):
                    dt = datetime.datetime.fromtimestamp(ts / 1000, TZ)
                    items.append(
                        {
                            "time": f"{WEEKDAY_NAMES[j]} {dt.strftime('%H:%M')}",
                            "price": item.get("current"),
                            "timestamp": ts,
                        }
                    )

            if items:
                week_days.append(DayData(date=date.strftime("%m-%d"), items=items))

        # 今日实时数据：只有磁盘上没有今天的文件时才注入，避免和归档重复。
        if live_date and live_items:
            span_start = monday.date()
            span_end = (monday + datetime.timedelta(days=4)).date()
            label = live_date.strftime("%m-%d")
            if span_start <= live_date <= span_end and not any(
                d.date == label for d in week_days
            ):
                week_days.append(
                    DayData(date=label, items=list(live_items), live=True)
                )

        if week_days:
            stock_data.weeks.append(
                WeekData(
                    week_start=monday.strftime("%Y-%m-%d"),
                    week_display=week_labels[i]
                    if i < len(week_labels)
                    else f"{i + 1}周前",
                    days=week_days,
                )
            )

        current = monday - datetime.timedelta(days=1)

    return stock_data


@router.get("/", response_class=HTMLResponse)
async def index(request: Request):
    data_dir = get_settings().data_dir
    files = sorted(data_dir.glob("*.json"), reverse=True)[:5]
    recent_files = []
    for f in files:
        dt = datetime.datetime.strptime(f.stem, "%Y-%m-%d")
        recent_files.append({"date": f.stem, "weekday": WEEKDAY_NAMES[dt.weekday()]})
    return templates.TemplateResponse(
        request, "index.html.jinja", {"recent_files": recent_files}
    )


@router.get("/cookie", response_class=HTMLResponse)
async def cookie_page(request: Request):
    return templates.TemplateResponse(request, "cookie.html.jinja")


@router.get("/chart", response_class=HTMLResponse)
async def chart_page(request: Request):
    initial_mode = request.query_params.get("mode", "trend")
    if initial_mode not in ("trend", "compare", "today"):
        initial_mode = "trend"
    try:
        initial_weeks = int(request.query_params.get("weeks", "2"))
    except ValueError:
        initial_weeks = 2
    initial_weeks = min(4, max(1, initial_weeks))
    return templates.TemplateResponse(
        request,
        "chart.html.jinja",
        {"initial_mode": initial_mode, "initial_weeks": initial_weeks},
    )


@router.get("/api/stock-data")
def get_stock_data():
    # 同步函数：FastAPI 会把它丢到线程池，网络请求不会阻塞事件循环
    settings = get_settings()
    today = fetch_today_snapshot(settings)
    stock_data = load_week_data(settings.data_dir, today=today)
    weeks_json = []
    for w in stock_data.weeks:
        days_json = [
            {"date": d.date, "items": d.items, "live": d.live} for d in w.days
        ]
        weeks_json.append(
            {
                "week_start": w.week_start,
                "week_display": w.week_display,
                "days": days_json,
            }
        )
    return {"weeks": weeks_json, "today": today}


@router.get("/api/files/recent")
async def get_recent_files():
    data_dir = get_settings().data_dir
    files = sorted(data_dir.glob("*.json"), reverse=True)[:5]
    return {"files": [f.stem for f in files]}


@router.put("/api/cookie")
async def update_cookie(data: dict):
    cfg = get_cookie()
    if xq := data.get("xq_a_token"):
        cfg.xq_a_token = xq
    if u := data.get("u"):
        cfg.u = u
    save_cookie(cfg)
    return {"status": "ok"}


@router.post("/api/cookie/test")
async def test_cookie(data: dict):
    saved = get_cookie()
    xq = data.get("xq_a_token") or saved.xq_a_token
    u = data.get("u") or saved.u
    cfg = CookieConfig(xq_a_token=xq or "", u=u or "")
    settings = get_settings()
    client = XueqiuClient(cfg, settings.stock_symbol)
    result = client.get_minute_data()
    if result and (items := result.get("data", {}).get("items")):
        ts = items[0]["timestamp"]
        dt = datetime.datetime.fromtimestamp(ts / 1000, TZ)
        date_str = dt.strftime("%Y-%m-%d")

        now = datetime.datetime.now(TZ)
        today_str = now.strftime("%Y-%m-%d")

        save_status: str | None = None
        # 与今日实时曲线同一规则：盘中只校验不落盘，收盘缓冲后才写归档
        if today_str != date_str or now.time() >= PERSIST_AFTER:
            save_status = save_data_to_file(result, settings)

        return {"valid": True, "date": date_str, "save_status": save_status}
    return {"valid": False, "error": "Cookie 无效或网络错误"}
