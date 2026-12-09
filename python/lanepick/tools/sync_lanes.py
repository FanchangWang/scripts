"""把 config/lanes.json 的分路结果同步进 page/page_data.json，并重新合成 page/index.html。

数据与页面已经分离：
- page/page_data.json —— 英雄/分路/皮肤/图标数据（本脚本按分路配置重排）
- page/template.html —— 页面结构与样式
- page/index.html —— 由 tools/build_page.py 合成出来的成品

规则：
- 配置里写了名字的，按配置顺序排；
- 页面数据里没有素材的英雄，只报告（缺图片，需重新抓图才能补）；
- 原本在页面里、但现在任何分路都没有的英雄，会被移出。

用法：
    .venv\\Scripts\\python.exe tools\\sync_lanes.py --dry-run
    .venv\\Scripts\\python.exe tools\\sync_lanes.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from lanepick import paths  # noqa: E402
from lanepick.lanes import load as load_lanes  # noqa: E402
from lanepick.parse import load_heroes  # noqa: E402

from build_page import compose_file  # noqa: E402

PAGE = ROOT / "page"


def main() -> int:
    parser = argparse.ArgumentParser(description="同步分路配置到 page/page_data.json 并重新合成页面")
    parser.add_argument("--data", default=str(PAGE / "page_data.json"))
    parser.add_argument("--template", default=str(PAGE / "template.html"))
    parser.add_argument("--out", default=str(PAGE / "index.html"))
    parser.add_argument("--per-lane", type=int, default=0, help="每个分路最多保留几名（默认 0＝不限制，全部按配置保留）")
    parser.add_argument("--dry-run", action="store_true", help="只打印差异，不写文件")
    args = parser.parse_args()

    data_path = Path(args.data)
    payload = json.loads(data_path.read_text(encoding="utf-8"))

    heroes = load_heroes(paths.RAW_JSON)
    lanes = load_lanes(paths.LANES_JSON, heroes)

    embedded: dict[str, dict] = {}
    for lane in payload["lanes"]:
        for item in lane["heroes"]:
            embedded.setdefault(item["name"], item)

    new_lanes, missing, dropped = [], [], []
    kept: set[str] = set()
    for lane in lanes:
        items = []
        for hero in lane["heroes"]:
            item = embedded.get(hero.name)
            if item is None:
                missing.append(f"{hero.name}（{lane['label']}）")
                continue
            if args.per_lane and len(items) >= args.per_lane:
                continue
            items.append(item)
            kept.add(hero.name)
        new_lanes.append({"key": lane["key"], "label": lane["label"], "color": lane["color"], "heroes": items})

    dropped = [name for name in embedded if name not in kept]

    print(f"[sync] 配置 {sum(len(ln['heroes']) for ln in lanes)} 人次 / 页面数据 {len(embedded)} 名")
    for lane in new_lanes:
        print(f"[sync]   {lane['label']:<4} {len(lane['heroes']):>2} 名：" + "、".join(h["name"] for h in lane["heroes"]))
    if missing:
        print(f"[sync] 配置里有 {len(missing)} 人次页面缺素材（需重新抓图才能补）：{'、'.join(missing)}")
    if dropped:
        print(f"[sync] 页面里有 {len(dropped)} 名英雄不再属于任何配置分路，将被移除：{'、'.join(dropped)}")
    short = [ln for ln in new_lanes if len(ln["heroes"]) < 5]
    if short:
        print(f"[sync] ! {len(short)} 个分路不足 5 名，页面抽奖会跳过：" + "、".join(ln["label"] for ln in short))

    if args.dry_run:
        print("[sync] --dry-run，未写文件")
        return 0

    payload["lanes"] = new_lanes
    data_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"[sync] 已更新 {data_path}")
    compose_file(Path(args.template), data_path, Path(args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
