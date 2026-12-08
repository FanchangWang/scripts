"""把 page/template.html + page/page_data.json 合成为一个可直接打开的单文件 index.html。

页面结构在 template.html 里改，英雄/分路/皮肤数据在 page_data.json 里改，
3D 依赖来自 page/vendor.js（esbuild 打的 IIFE，见 tools/build_vendor.mjs），
图标来自 page/icon-32.png / icon-180.png——全部内联，成品不请求任何外部脚本。

用法：
    .venv\\Scripts\\python.exe tools\\build_page.py            # 输出 page/index.html（预览）
    .venv\\Scripts\\python.exe tools\\build_page.py --dist     # 输出 dist/index.html（对外分发）
    .venv\\Scripts\\python.exe tools\\build_page.py --check    # 只校验，不写文件
"""

from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "page"
MARKER = "window.GACHA_DATA"
SLOTS = ("__PAGE_DATA__", "/*__VENDOR__*/", "__FAVICON32__", "__FAVICON180__")


def data_uri(path: Path) -> str:
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def compose(template_path: Path, data_path: Path, out_path: Path, dry_run: bool = False) -> Path | None:
    """合成页面：返回输出路径；dry_run 时只打印不写文件。"""
    template = template_path.read_text(encoding="utf-8")
    missing = [s for s in SLOTS if s not in template]
    if missing:
        raise SystemExit(f"[page] 模板缺少占位符：{'、'.join(missing)}")
    if MARKER not in template:
        raise SystemExit(f"[page] 模板缺少 {MARKER}，页面读不到数据")

    vendor = PAGE / "vendor.js"
    if not vendor.exists():
        raise SystemExit(f"[page] 找不到 {vendor}，先跑 node tools/build_vendor.mjs")
    vendor_js = vendor.read_text(encoding="utf-8")
    if "window.THREE_ADDONS" not in vendor_js:
        raise SystemExit("[page] vendor.js 内容不对（缺少 window.THREE_ADDONS），请重新打包")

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

    html = (
        template.replace("__PAGE_DATA__", json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
        .replace("/*__VENDOR__*/", vendor_js)
        .replace("__FAVICON32__", data_uri(PAGE / "icon-32.png"))
        .replace("__FAVICON180__", data_uri(PAGE / "icon-180.png"))
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8", newline="\n")
    print(
        f"[page] 已生成 {out_path}（{len(html.encode())/1024:.0f} KB，"
        f"vendor {len(vendor_js.encode())/1024:.0f} KB 已内联）"
    )
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description="合成 page/index.html")
    parser.add_argument("--template", default=str(PAGE / "template.html"))
    parser.add_argument("--data", default=str(PAGE / "page_data.json"))
    parser.add_argument("--out", default=str(PAGE / "index.html"))
    parser.add_argument("--dist", action="store_true", help="输出到 dist/index.html（对外分发的正式产物）")
    parser.add_argument("--check", action="store_true", help="只校验不写文件")
    args = parser.parse_args()

    out = ROOT / "dist" / "index.html" if args.dist else Path(args.out)
    compose(Path(args.template), Path(args.data), out, dry_run=args.check)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())