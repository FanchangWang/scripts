"""项目路径常量。"""

from __future__ import annotations

from pathlib import Path

# src/lanepick/paths.py -> 项目根
ROOT = Path(__file__).resolve().parents[2]

CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
DIST_DIR = ROOT / "dist"
PAGE_DIR = ROOT / "page"
AVATAR_DIR = DATA_DIR / "avatars"
CARD_DIR = DATA_DIR / "cards"

RAW_JSON = DATA_DIR / "raw.json"
CHAMPS_JSON = DATA_DIR / "champions.json"
HEROES_JSON = DATA_DIR / "heroes.json"
LANES_JSON = CONFIG_DIR / "lanes.json"
TEMPLATE = Path(__file__).resolve().parent / "templates" / "page.html"
TEXTURE = Path(__file__).resolve().parent / "templates" / "yun.jpg"
LANE_ICON_DIR = Path(__file__).resolve().parent / "templates" / "lanes"

for _d in (CONFIG_DIR, DATA_DIR, AVATAR_DIR, CARD_DIR):
    _d.mkdir(parents=True, exist_ok=True)