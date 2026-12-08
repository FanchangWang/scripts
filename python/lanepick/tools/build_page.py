"""把 demo/template.html + demo/page_data.json 合成为一个可直接打开的 demo/index.html。

页面结构在 template.html 里改，英雄/分路/皮肤数据在 page_data.json 里改，
两者都不需要手工维护那一整行超长 JSON；每次改完跑一次本脚本即可。

用法：
    .venv\\Scripts\\python.exe tools\\build_page.py
    .venv\\Scripts\\python.exe tools\\build_page.py --check   # 只校验，不写文件
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "demo"
PLACEHOLDER = "__PAGE_DATA__"
MARKER = "window.GACHA_DATA"


def compose(template_path: Path, data_path: Path, out_path: Path, dry_run: bool = False) -> Path | None:
    """合成页面：返回输出路径；dry_run 时只打印不写文件。"""
    template = template_path.read_text(encoding="utf-8")
    if PLACEHOLDER not in template:
        raise SystemExit(f"[page] 模板缺少占位符 {PLACEHOLDER}")
    if MARKER not in template:
        raise SystemExit(f"[page] 模板缺少 {MARKER}，页面读不到数据")

    payload = json.loads(data_path.read_text(encoding="utf-8"))
    lanes = payload.get("lanes") or []
    if len(lanes) != 5:
        print(f"[page] ! 期望 5 个分路，实际 {len(lanes)}")
    for lane in lanes:
        n = len(lane.get("heroes") or [])
        flag = "!" if n < 5 else " "
        print(f"[page] {flag} {lane.get('label'):<4} {n:>2} 名")
    if not payload.get("icons"):
        print("[page] ! 缺少分路图标 icons，页面上的分路图标会显示空白")

    total = sum(len(lane.get("heroes") or []) for lane in lanes)
    unique = len({h.get("name") for lane in lanes for h in lane.get("heroes") or []})
    print(f"[page] 共 {total} 人次 / {unique} 位英雄")

    if dry_run:
        print("[page] dry-run，未写文件")
        return None

    html = template.replace(PLACEHOLDER, json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    out_path.write_text(html, encoding="utf-8", newline="\n")
    print(f"[page] 已生成 {out_path}（{len(html.encode())/1024:.0f} KB）")
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description="合成 demo/index.html")
    parser.add_argument("--template", default=str(DEMO / "template.html"))
    parser.add_argument("--data", default=str(DEMO / "page_data.json"))
    parser.add_argument("--out", default=str(DEMO / "index.html"))
    parser.add_argument("--dist", action="store_true", help="输出到 dist/index.html（对外分发的正式产物）")
    parser.add_argument("--check", action="store_true", help="只校验不写文件")
    args = parser.parse_args()

    out = ROOT / "dist" / "index.html" if args.dist else Path(args.out)
    compose(Path(args.template), Path(args.data), out, dry_run=args.check)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
