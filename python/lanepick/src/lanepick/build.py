"""把英雄数据 + 分路配置渲染成一个可离线打开的单文件 HTML。"""

from __future__ import annotations

import base64
import datetime
import json
from pathlib import Path

from . import paths
from .imageops import data_uri, data_uri_webp, ensure_art, ensure_avatar, normalize_url
from .lanes import load as load_lanes
from .lanes import write_seed
from .parse import Hero, dump_heroes, load_heroes, load_voices


def build(
    demo: bool = False,
    per_lane: int = 8,
    size: int = 128,
    out: Path | None = None,
    refresh: bool = False,
) -> Path:
    heroes = load_heroes(paths.RAW_JSON)
    voices = load_voices(paths.CHAMPS_JSON)
    for hero in heroes:
        hero.voice = normalize_url(voices.get(hero.gid, ""))
    dump_heroes(heroes, paths.HEROES_JSON)

    if not paths.LANES_JSON.exists():
        write_seed(heroes, paths.LANES_JSON)
    lanes = load_lanes(paths.LANES_JSON, heroes)

    usable = [ln for ln in lanes if len(ln["heroes"]) >= 5]
    if not usable:
        raise SystemExit("[build] 没有任何一个分路达到 5 名英雄，检查 config/lanes.json")

    art_cache: dict[str, str] = {}
    payload_lanes = []
    covers = 0
    voiced = 0
    for lane in lanes:
        members = lane["heroes"][:per_lane] if demo else lane["heroes"]
        items = []
        for hero in members:
            if hero.gid not in art_cache:
                art_cache[hero.gid] = _hero_art(hero, size, refresh)
            cover = normalize_url(hero.skin_poster)
            covers += 1 if cover else 0
            voiced += 1 if hero.voice else 0
            items.append(
                {
                    "id": hero.gid,
                    "name": hero.name,
                    "role": "/".join(hero.roles),
                    "skin": hero.skin_title,
                    "art": art_cache[hero.gid],
                    "cover": cover,
                    "portrait": normalize_url(hero.hlimg),
                    "figure": normalize_url(hero.figure),
                    "skins": [
                        {
                            "title": s["title"],
                            "icon": normalize_url(s["icon"]),
                            "poster": normalize_url(s["poster"]),
                            "figure": normalize_url(s["figure"]),
                        }
                        for s in hero.skin_assets
                    ],
                    "voice": hero.voice,
                }
            )
        payload_lanes.append(
            {
                "key": lane["key"],
                "label": lane["label"],
                "color": lane["color"],
                "heroes": items,
            }
        )
        print(f"[build] {lane['label']:<4} {len(items):>3} 名")

    payload = {
        "demo": demo,
        "generated": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "lanes": payload_lanes,
        "icons": _lane_icons(),
    }

    html = paths.TEMPLATE.read_text(encoding="utf-8")
    if "__DATA__" not in html:
        raise SystemExit("[build] 模板缺少 __DATA__ 占位符")
    if "__TEXTURE__" not in html:
        raise SystemExit("[build] 模板缺少 __TEXTURE__ 占位符")
    html = html.replace("__TEXTURE__", _texture_uri())
    html = html.replace("__DATA__", json.dumps(payload, ensure_ascii=False))

    target = out or (paths.DEMO_DIR / "index-legacy.html" if demo else paths.DIST_DIR / "index-legacy.html")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html, encoding="utf-8")

    kb = target.stat().st_size / 1024
    print(
        f"[build] 已生成 {target}（{kb:.0f} KB，立绘 {len(art_cache)} 张，"
        f"远程封面 {covers} 个，登场语音 {voiced} 个）"
    )
    return target


def _texture_uri() -> str:
    """祥云底纹内联成 data URI，保证单文件离线可用。"""
    if not paths.TEXTURE.exists():
        return ""
    data = base64.b64encode(paths.TEXTURE.read_bytes()).decode("ascii")
    return f"url(data:image/jpeg;base64,{data})"


def _lane_icons() -> dict[str, str]:
    """游戏原版分路图标（透明 PNG）内联成 data URI，保证单文件可用。"""
    icons: dict[str, str] = {}
    for key in ("top", "mid", "adc", "jungle", "support"):
        file = paths.LANE_ICON_DIR / f"{_ICON_FILE[key]}.png"
        if not file.exists():
            continue
        data = base64.b64encode(file.read_bytes()).decode("ascii")
        icons[key] = f"data:image/png;base64,{data}"
    return icons


_ICON_FILE = {
    "top": "zhengfeng",
    "mid": "fashi",
    "adc": "sheshou",
    "jungle": "youxia",
    "support": "fuzhu",
}


def _hero_art(hero: Hero, size: int, refresh: bool) -> str:
    """优先竖版立绘，其次皮肤头像，最后普通头像。"""
    for url in (hero.hlimg, hero.skin_icon):
        art = ensure_art(hero.gid, url, size, paths.AVATAR_DIR, refresh=refresh)
        if art:
            return data_uri_webp(art)
    jpeg = ensure_avatar(hero.gid, hero.head, size, paths.AVATAR_DIR, refresh=refresh)
    return data_uri(jpeg)