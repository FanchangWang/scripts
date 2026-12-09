"""生成英雄名录卡片图：取官方名录接口的 h_si（410×442）直接缩成 300×324 WebP。

h_si 就是官网 champion 列表用的那张竖版立绘，比例 0.928 与卡片 0.926 几乎一致，
所以不需要任何裁切，人物构图原样保留。产物缓存在 data/cards/<gid>.webp，
再由 tools/build_page.py --web 复制到 cloudflare/lanepick/dist/cards/。

用法：
    .venv\\Scripts\\python.exe tools\\build_cards.py            # 缺的才下，有缓存跳过
    .venv\\Scripts\\python.exe tools\\build_cards.py --refresh  # 全部重下
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PIL import Image, ImageOps  # noqa: E402

from lanepick import paths  # noqa: E402
from lanepick.imageops import fetch_bytes, normalize_url  # noqa: E402
from lanepick.parse import load_wiki_assets  # noqa: E402

CARD_SIZE = (300, 324)


def make_card(raw: bytes) -> bytes:
    img = Image.open(io.BytesIO(raw))
    img = ImageOps.exif_transpose(img).convert("RGB")
    img = img.resize(CARD_SIZE, Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "WEBP", quality=84, method=5)
    return out.getvalue()


def main() -> int:
    parser = argparse.ArgumentParser(description="生成英雄名录卡片图")
    parser.add_argument("--refresh", action="store_true", help="忽略缓存重新下载")
    args = parser.parse_args()

    heroes = json.loads(paths.HEROES_JSON.read_text(encoding="utf-8"))
    wiki = load_wiki_assets(paths.CHAMPS_JSON)

    jobs = []
    missing = []
    for hero in heroes:
        gid = str(hero["gid"])
        path = paths.CARD_DIR / f"{gid}.webp"
        if path.exists() and not args.refresh:
            continue
        thumb = normalize_url((wiki.get(gid) or {}).get("thumb") or "")
        if not thumb:
            missing.append(hero["name"])
            continue
        jobs.append((gid, hero["name"], thumb, path))

    if missing:
        print(f"[cards] ! {len(missing)} 位英雄没有名录封面：{'、'.join(missing)}")

    if not jobs:
        total = sum(p.stat().st_size for p in paths.CARD_DIR.glob("*.webp"))
        print(f"[cards] 缓存已是最新（{len(list(paths.CARD_DIR.glob('*.webp')))} 张 / {total/1024/1024:.1f} MB）")
        return 0

    failed = []

    def work(job):
        gid, name, url, path = job
        try:
            path.write_bytes(make_card(fetch_bytes(url)))
            return path.stat().st_size
        except Exception as exc:  # noqa: BLE001 - 单张失败不中断整体构建
            failed.append(f"{name}({exc.__class__.__name__})")
            return 0

    with ThreadPoolExecutor(max_workers=10) as pool:
        sizes = [s for s in pool.map(work, jobs) if s]

    if failed:
        print(f"[cards] ! {len(failed)} 张失败：{'、'.join(failed)}")
    all_cards = list(paths.CARD_DIR.glob("*.webp"))
    total = sum(p.stat().st_size for p in all_cards)
    avg = total / max(len(all_cards), 1)
    print(
        f"[cards] 新增 {len(sizes)} 张，缓存共 {len(all_cards)} 张 / {total/1024/1024:.1f} MB，"
        f"平均 {avg/1024:.0f} KB"
    )
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())