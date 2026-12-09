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
from lanepick.parse import load_heroes, load_voices, load_wiki_assets  # noqa: E402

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


def hero_item(hero, wiki: dict | None = None, fetch: bool = True, refresh: bool = False) -> dict:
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

    info = wiki or {}
    # 原始皮肤：头像用接口的方形头像，封面用 oskin 海报（图坦卡蒙这类没皮肤的也有一张）
    original = {
        "title": "原始皮肤",
        "icon": normalize_url(info.get("icon") or hero.head),
        "poster": normalize_url(info.get("poster") or hero.skin_poster),
        "figure": normalize_url(hero.figure),
    }

    return {
        "id": hero.gid,
        "name": hero.name,
        "nick": hero.nick,
        "role": "/".join(hero.roles),
        "roleTag": info.get("role_tag") or "",
        "skin": hero.skin_title,
        "art": art,
        "cover": normalize_url(hero.skin_poster),
        "portrait": normalize_url(hero.hlimg),
        "figure": normalize_url(hero.figure),
        "original": original,
        # 名录卡片图：网页版用构建期缩好的 cards/<id>.webp（由 build_page 填 card），
        # 单文件版没有本地图，退回这张官方 410×442 名录图（懒加载，不进首屏）。
        "thumb": normalize_url(info.get("thumb")),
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
    # 同一个接口还带方形头像 / 名录封面 / 原始皮肤海报，一起按 gid 合并
    wiki = load_wiki_assets(paths.CHAMPS_JSON)
    voices = load_voices(paths.CHAMPS_JSON)
    for hero in heroes:
        hero.voice = normalize_url(voices.get(hero.gid, hero.voice))
    lanes = load_lanes(paths.LANES_JSON, heroes)

    cache: dict[str, dict] = {}
    payload_lanes = []
    missing_art = []
    missing_original = []
    for lane in lanes:
        items = []
        for hero in lane["heroes"]:
            if hero.gid not in cache:
                cache[hero.gid] = hero_item(
                    hero,
                    wiki=wiki.get(hero.gid),
                    fetch=not args.no_fetch,
                    refresh=args.refresh,
                )
                if not cache[hero.gid]["art"]:
                    missing_art.append(hero.name)
                if not cache[hero.gid]["original"]["poster"]:
                    missing_original.append(hero.name)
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
    if missing_original:
        print(f"[data] ! {len(missing_original)} 位英雄没有原始皮肤封面：{'、'.join(missing_original)}")

    out = Path(args.out)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"[data] 已写入 {out}（{out.stat().st_size/1024:.0f} KB）")

    if args.compose:
        compose_file(paths.PAGE_DIR / "template.html", out, paths.PAGE_DIR / "index.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
