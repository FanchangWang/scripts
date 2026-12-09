"""把 page/template.html + page/page_data.json 合成为页面，两种产物：

- 单文件（默认 / --dist）：结构、数据、立绘、依赖、图标全内联，双击就能开，方便分享。
- 网页版（--web）：拆成 index.html + app.js + vendor.js + data/lanes.json + art/*.webp + icons/*.png，
  首屏只加载骨架和几十 KB 数据，立绘按 gid 单独请求，输出到 cloudflare/lanepick/dist 由 cf 部署。

页面结构在 template.html 里改，英雄/分路/皮肤数据在 page_data.json 里改，
3D 依赖来自 page/vendor.js（esbuild 打的 IIFE，见 tools/build_vendor.mjs），
图标来自 page/icon-32.png / icon-180.png。

用法：
    .venv\\Scripts\\python.exe tools\\build_page.py              # 单文件预览 page/index.html
    .venv\\Scripts\\python.exe tools\\build_page.py --dist       # 单文件对外产物 dist/index.html
    .venv\\Scripts\\python.exe tools\\build_page.py --web        # 网页版 cloudflare/lanepick/dist/
    .venv\\Scripts\\python.exe tools\\build_page.py --check      # 只校验，不写文件
"""

from __future__ import annotations

import argparse
import base64
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "page"
CARD_CACHE = ROOT / "data" / "cards"
WEB_OUT = ROOT.parents[1] / "cloudflare" / "lanepick" / "dist"
MARKER = "window.GACHA_DATA"
SLOTS = ("__PAGE_DATA__", "__BOOT__", "/*__VENDOR__*/", "__FAVICON32__", "__FAVICON180__")
APP_BEGIN = "/*__APP_BEGIN__*/"
APP_END = "/*__APP_END__*/"
APP_BLOCK = re.compile(
    r'<script id="app">' + re.escape(APP_BEGIN) + r".*?" + re.escape(APP_END) + r"\s*</script>", re.S
)
DATA_URI = re.compile(r"^data:(?P<mime>[\w/+.-]+);base64,(?P<data>.*)$", re.S)

HEADERS = """\
# 由 tools/build_page.py --web 生成，Cloudflare Workers 静态资源会读取这个文件。

/vendor.js
  Cache-Control: public, max-age=31536000, immutable

/art/*
  Cache-Control: public, max-age=604800

/icons/*
  Cache-Control: public, max-age=604800

/cards/*
  Cache-Control: public, max-age=604800

/icon-32.png
  Cache-Control: public, max-age=604800

/icon-180.png
  Cache-Control: public, max-age=604800

/data/*
  Cache-Control: public, max-age=300

/app.js
  Cache-Control: public, max-age=0, must-revalidate

/index.html
  Cache-Control: public, max-age=0, must-revalidate
"""


def data_uri(path: Path) -> str:
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def decode(uri: str) -> tuple[str, bytes] | None:
    m = DATA_URI.match(uri or "")
    if not m:
        return None
    return m.group("mime"), base64.b64decode(m.group("data"))


def load(template_path: Path, data_path: Path) -> tuple[str, str, dict]:
    template = template_path.read_text(encoding="utf-8")
    missing = [s for s in SLOTS if s not in template]
    if missing:
        raise SystemExit(f"[page] 模板缺少占位符：{'、'.join(missing)}")
    if MARKER not in template:
        raise SystemExit(f"[page] 模板缺少 {MARKER}，页面读不到数据")
    for marker in (APP_BEGIN, APP_END):
        if marker not in template:
            raise SystemExit(f"[page] 模板缺少 {marker}")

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
    return template, vendor_js, payload


def compose(template: str, vendor_js: str, payload: dict, out_path: Path, dry_run: bool = False) -> Path | None:
    """单文件版：数据、依赖、图标全部内联。"""
    if dry_run:
        print("[page] dry-run，未写文件")
        return None

    html = (
        template.replace("__PAGE_DATA__", json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
        .replace("__BOOT__", json.dumps({"mode": "inline"}, ensure_ascii=False))
        .replace("/*__VENDOR__*/", vendor_js)
        .replace(APP_BEGIN, "")
        .replace(APP_END, "")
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


def compose_web(template: str, vendor_js: str, payload: dict, out_dir: Path, dry_run: bool = False) -> Path | None:
    """网页版：数据与立绘拆成独立请求，vendor / app 走文件，首屏只剩骨架。"""
    slim = json.loads(json.dumps(payload, ensure_ascii=False))  # 深拷贝，避免改动调用方的对象
    art_files: dict[str, bytes] = {}
    icons: dict[str, str] = {}

    for lane in slim.get("lanes") or []:
        for hero in lane.get("heroes") or []:
            decoded = decode(hero.get("art") or "")
            if not decoded:
                continue
            mime, raw = decoded
            ext = {"image/webp": "webp", "image/png": "png", "image/jpeg": "jpg"}.get(mime, "webp")
            name = f"art/{hero.get('id') or hero.get('name')}.{ext}"
            # 同一英雄可能跨多个分路出现，文件只写一份
            art_files[name] = raw
            hero["art"] = name

    for key, uri in (slim.get("icons") or {}).items():
        decoded = decode(uri)
        if not decoded:
            icons[key] = uri
            continue
        mime, raw = decoded
        ext = {"image/png": "png", "image/webp": "webp"}.get(mime, "png")
        name = f"icons/{key}.{ext}"
        art_files[name] = raw
        icons[key] = name
    slim["icons"] = icons

    # 名录卡片图：构建期从官方 h_si 缩好的 300×324 WebP，缺图时页面回退到 art 立绘
    card_files: dict[str, bytes] = {}
    for lane in slim.get("lanes") or []:
        for hero in lane.get("heroes") or []:
            name = f"cards/{hero.get('id')}.webp"
            path = CARD_CACHE / f"{hero.get('id')}.webp"
            if not path.exists():
                continue
            card_files[name] = path.read_bytes()
            hero["card"] = name

    app = template.split(APP_BEGIN, 1)[1].split(APP_END, 1)[0]
    data_js = json.dumps(slim, ensure_ascii=False, separators=(",", ":"))

    # 加载页按真实字节推进，所以把三个网络资源的解码后大小写进 BOOT，浏览器用它当分母。
    boot = {
        "mode": "web",
        "sizes": {
            "vendor": len(vendor_js.encode()),
            "app": len(app.encode()),
            "data": len(data_js.encode()),
        },
    }
    html = (
        template.replace("__PAGE_DATA__", "(window.GACHA_DATA||{lanes:[],icons:{}})")
        .replace("__BOOT__", json.dumps(boot, ensure_ascii=False))
        .replace("<script>/*__VENDOR__*/</script>", "<!-- vendor.js 由页头加载器按进度注入 -->")
        .replace("__FAVICON32__", "/icon-32.png")
        .replace("__FAVICON180__", "/icon-180.png")
    )
    html = APP_BLOCK.sub("<!-- app.js 由页头加载器在 vendor 之后注入 -->", html)

    leftovers = [s for s in ("__PAGE_DATA__", "__BOOT__", "/*__VENDOR__*/", APP_BEGIN, APP_END) if s in html]
    if leftovers:
        raise SystemExit(f"[page] 网页版还有未替换的占位符：{'、'.join(leftovers)}")

    art_kb = sum(len(v) for v in art_files.values()) / 1024
    card_kb = sum(len(v) for v in card_files.values()) / 1024
    print(f"[page] 数据 {len(data_js.encode())/1024:.0f} KB，拆分立绘/图标 {len(art_files)} 个共 {art_kb:.0f} KB")
    print(f"[page] 名录卡片 {len(card_files)} 张共 {card_kb:.0f} KB（tools/build_cards.py 生成）")

    if dry_run:
        print("[page] dry-run，未写文件")
        return None

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "index.html").write_text(html, encoding="utf-8", newline="\n")
    (out_dir / "app.js").write_text(app, encoding="utf-8", newline="\n")
    (out_dir / "vendor.js").write_text(vendor_js, encoding="utf-8", newline="\n")
    (out_dir / "_headers").write_text(HEADERS, encoding="utf-8", newline="\n")
    (out_dir / "data").mkdir(exist_ok=True)
    (out_dir / "data" / "lanes.json").write_text(data_js, encoding="utf-8", newline="\n")
    for name, raw in art_files.items():
        path = out_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    for name, raw in card_files.items():
        path = out_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    for icon in ("icon-32.png", "icon-180.png"):
        (out_dir / icon).write_bytes((PAGE / icon).read_bytes())

    print(
        f"[page] 已生成 {out_dir}（index {len(html.encode())/1024:.0f} KB + app {len(app.encode())/1024:.0f} KB "
        f"+ vendor {len(vendor_js.encode())/1024:.0f} KB + 数据 {len(data_js.encode())/1024:.0f} KB）"
    )
    return out_dir


def compose_file(template_path: Path, data_path: Path, out_path: Path, dry_run: bool = False) -> Path | None:
    """按文件路径合成单文件版，给 build_page_data.py / sync_lanes.py 复用。"""
    template, vendor_js, payload = load(template_path, data_path)
    return compose(template, vendor_js, payload, out_path, dry_run=dry_run)


def main() -> int:
    parser = argparse.ArgumentParser(description="合成页面（单文件 / 网页版）")
    parser.add_argument("--template", default=str(PAGE / "template.html"))
    parser.add_argument("--data", default=str(PAGE / "page_data.json"))
    parser.add_argument("--out", default=str(PAGE / "index.html"))
    parser.add_argument("--dist", action="store_true", help="单文件版输出到 dist/index.html")
    parser.add_argument("--web", action="store_true", help="网页版输出到 cloudflare/lanepick/dist")
    parser.add_argument("--web-out", default=str(WEB_OUT), help="网页版输出目录")
    parser.add_argument("--check", action="store_true", help="只校验不写文件")
    args = parser.parse_args()

    template, vendor_js, payload = load(Path(args.template), Path(args.data))
    if args.web:
        compose_web(template, vendor_js, payload, Path(args.web_out), dry_run=args.check)
    else:
        out = ROOT / "dist" / "index.html" if args.dist else Path(args.out)
        compose(template, vendor_js, payload, out, dry_run=args.check)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())