"""从 data/heroes.json + config/lanes.json 生成 page/page_data.json。

这是「动态填充」的数据端：分路归属来自配置文件，英雄素材来自 heroes.json，
图片按 heroes.json 里的官方地址下载、压成 WebP 后内联（缓存放在 data/avatars）。

用法：
    .venv\\Scripts\\python.exe tools\\build_page_data.py            # 全量生成（缺的图会下载）
    .venv\\Scripts\\python.exe tools\\build_page_data.py --no-fetch # 只用缓存，缺图留空
    .venv\\Scripts\\python.exe tools\\build_page_data.py --refresh  # 忽略缓存重新下载
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from lanepick import paths  # noqa: E402
from lanepick.imageops import (  # noqa: E402
    art_file,
    data_uri,
    data_uri_webp,
    ensure_art,
    ensure_avatar,
    normalize_url,
)
from lanepick.lanes import load as load_lanes  # noqa: E402
from lanepick.parse import load_heroes, load_voices  # noqa: E402

from build_page import compose_file  # noqa: E402

ART_SIZE = 128
LANE_ICON_FILES = {
    "top": "zhengfeng",
    "mid": "fashi",
    "adc": "sheshou",
    "jungle": "youxia",
    "support": "fuzhu",
}


def lane_icons() -> dict[str, str]:
    icons: dict[str, str] = {}
    for key, stem in LANE_ICON_FILES.items():
        file = paths.LANE_ICON_DIR / f"{stem}.png"
        if file.exists():
            icons[key] = "data:image/png;base64," + base64.b64encode(file.read_bytes()).decode("ascii")
    return icons


def hero_item(hero, fetch: bool = True, refresh: bool = False) -> dict:
    art = ""
    cached = art_file(hero.gid, ART_SIZE, paths.AVATAR_DIR)
    if cached.exists() and not refresh:
        art = data_uri_webp(cached.read_bytes())
    elif fetch:
        for url in (hero.hlimg, hero.skin_icon):
            blob = ensure_art(hero.gid, url, ART_SIZE, paths.AVATAR_DIR, refresh=refresh)
            if blob:
                art = data_uri_webp(blob)
                break
        else:
            jpeg = ensure_avatar(hero.gid, hero.head, ART_SIZE, paths.AVATAR_DIR, refresh=refresh)
            art = data_uri(jpeg)

    return {
        "id": hero.gid,
        "name": hero.name,
        "nick": hero.nick,
        "role": "/".join(hero.roles),
        "skin": hero.skin_title,
        "art": art,
        "cover": normalize_url(hero.skin_poster),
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
        "voice": normalize_url(hero.voice),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 page/page_data.json")
    parser.add_argument("--out", default=str(paths.PAGE_DIR / "page_data.json"))
    parser.add_argument("--no-fetch", action="store_true", help="只用本地缓存，不联网下载")
    parser.add_argument("--refresh", action="store_true", help="忽略缓存重新下载")
    parser.add_argument("--compose", action="store_true", help="生成后顺手合成 page/index.html")
    args = parser.parse_args()

    heroes = load_heroes(paths.RAW_JSON)
    # 登场语音单独来自分类接口，按 gid 合并；没有的英雄就用空串（页面自动隐藏喇叭）
    voices = load_voices(paths.CHAMPS_JSON)
    for hero in heroes:
        hero.voice = normalize_url(voices.get(hero.gid, hero.voice))
    lanes = load_lanes(paths.LANES_JSON, heroes)

    cache: dict[str, dict] = {}
    payload_lanes = []
    missing_art = []
    for lane in lanes:
        items = []
        for hero in lane["heroes"]:
            if hero.gid not in cache:
                cache[hero.gid] = hero_item(hero, fetch=not args.no_fetch, refresh=args.refresh)
                if not cache[hero.gid]["art"]:
                    missing_art.append(hero.name)
            items.append(cache[hero.gid])
        payload_lanes.append(
            {
                "key": lane["key"],
                "label": lane["label"],
                "color": lane["color"],
                "heroes": items,
            }
        )

    payload = {
        "page": True,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "lanes": payload_lanes,
        "icons": lane_icons(),
    }

    total = sum(len(ln["heroes"]) for ln in payload_lanes)
    print(f"[data] 分路 {len(payload_lanes)} 条 / {total} 人次 / {len(cache)} 位英雄")
    for lane in payload_lanes:
        print(f"[data]   {lane['label']:<4} {len(lane['heroes']):>3} 名")
    if missing_art:
        print(f"[data] ! {len(missing_art)} 位英雄没有立绘：{'、'.join(missing_art)}")

    out = Path(args.out)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"[data] 已写入 {out}（{out.stat().st_size/1024:.0f} KB）")

    if args.compose:
        compose_file(paths.PAGE_DIR / "template.html", out, paths.PAGE_DIR / "index.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
