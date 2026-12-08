"""下载官方英雄数据。

- 主接口：曜石 wiki 场景接口，英雄基础信息 + 皮肤
- 语音接口：英雄分类列表，含每个英雄的「登场 / 移动 / 大招」语音

本地已有文件时默认跳过；`--force` 强制覆盖。两份原始数据都被 git 忽略。
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

from . import paths

URL = (
    "https://www.vs.cn/cloudplt/api/space-wiki/wiki/client/scene/6/10"
    "?sname=officialWebsitePC&gameId=100016"
)
CHAMPS_URL = (
    "https://www.vs.cn/cloudplt/api/space-wiki/wiki/client/category/4/14"
    "?sname=officialWebsitePC&gameId=100016"
)
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.vs.cn/",
    "Accept": "application/json, text/plain, */*",
}


def _fetch(url: str, dest: Path, force: bool, min_bytes: int, label: str) -> Path:
    if dest.exists() and not force:
        size = dest.stat().st_size / 1024
        print(f"[fetch] {label} 已存在 {dest.name}（{size:.0f} KB），跳过。--force 可覆盖。")
        return dest

    print(f"[fetch] GET {url}")
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=120) as resp:
        body = resp.read()
        status = resp.status
    if status != 200:
        raise RuntimeError(f"{label} 接口返回 {status}")

    data = json.loads(body)
    if data.get("code") not in (0, "0", None):
        raise RuntimeError(f"{label} 业务码异常: {data.get('code')} {data.get('msg')}")
    if len(body) < min_bytes:
        raise RuntimeError(f"{label} 体积异常（{len(body) / 1024:.0f} KB），疑似接口改版")

    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(body)
    print(f"[fetch] 已保存 {dest.name}（{len(body) / 1024:.0f} KB）")
    return dest


def download(dest: Path = paths.RAW_JSON, force: bool = False) -> Path:
    """下载英雄主数据；已存在且未强制时直接返回。"""
    dest = _fetch(URL, dest, force, 200_000, "英雄主数据")
    data = json.loads(dest.read_text(encoding="utf-8"))
    heroes = data.get("data", {}).get("c_40", {}).get("v", [])
    if len(heroes) < 50:
        raise RuntimeError(f"英雄数量异常（{len(heroes)}），疑似接口改版")
    print(f"[fetch] 英雄 {len(heroes)} 条")
    return dest


def download_champs(dest: Path = paths.CHAMPS_JSON, force: bool = False) -> Path:
    """下载英雄分类列表（含语音）。"""
    dest = _fetch(CHAMPS_URL, dest, force, 500_000, "英雄语音")
    data = json.loads(dest.read_text(encoding="utf-8"))
    rows = data.get("data", {}).get("c_14", {}).get("v", [])
    print(f"[fetch] 分类条目 {len(rows)} 条")
    if len(rows) < 50:
        raise RuntimeError(f"分类条目过少（{len(rows)}），疑似接口改版")
    return dest