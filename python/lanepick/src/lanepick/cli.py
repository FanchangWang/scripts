"""命令行入口：uv run lanepick <fetch|config|build|serve>。"""

from __future__ import annotations

import argparse
import functools
import http.server
import socketserver
from pathlib import Path

from . import paths


def _cmd_fetch(args: argparse.Namespace) -> int:
    from .fetch import download, download_champs

    download(paths.RAW_JSON, force=args.force)
    download_champs(paths.CHAMPS_JSON, force=args.force)
    return 0


def _cmd_config(args: argparse.Namespace) -> int:
    from .lanes import write_seed
    from .parse import load_heroes

    heroes = load_heroes(paths.RAW_JSON)
    write_seed(heroes, paths.LANES_JSON, force=args.force)
    return 0


def _cmd_lanes(args: argparse.Namespace) -> int:
    from .lanes import audit, load
    from .parse import load_heroes

    heroes = load_heroes(paths.RAW_JSON)
    for line in audit(paths.LANES_JSON, heroes):
        print(line)
    if args.check:
        lanes = load(paths.LANES_JSON, heroes)
        short = [ln for ln in lanes if len(ln["heroes"]) < 5]
        if short:
            print(f"\n[check] {len(short)} 个分路不足 5 名，" + "抽奖时会跳过")
            return 1
    return 0


def _cmd_build(args: argparse.Namespace) -> int:
    from .build import build

    build(
        legacy=args.legacy,
        per_lane=args.per_lane,
        size=args.size,
        out=Path(args.out) if args.out else None,
        refresh=args.refresh,
    )
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    root = (paths.PAGE_DIR if args.page else paths.DIST_DIR).resolve()
    # 两个目录的成品都叫 index.html：page 是「模板 + 数据」合成的预览成品，dist 是对外分发的正式产物
    index = root / "index.html"
    if not index.exists():
        print(f"[serve] 找不到 {index}，先运行 build")
        return 1
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    with socketserver.ThreadingTCPServer(("127.0.0.1", args.port), handler) as httpd:
        print(f"[serve] http://127.0.0.1:{args.port}/{index.name}  （Ctrl+C 结束）")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n[serve] 已停止")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lanepick", description="曙光英雄 · 分路抽将构建器")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_fetch = sub.add_parser("fetch", help="下载官方英雄数据（主数据 + 语音）到 data/")
    p_fetch.add_argument("--force", action="store_true", help="忽略本地文件，强制重新下载")
    p_fetch.set_defaults(func=_cmd_fetch)

    p_cfg = sub.add_parser("config", help="按官方 route 生成 config/lanes.json（会覆盖手改内容，慎用）")
    p_cfg.add_argument("--force", action="store_true", help="覆盖已存在的配置文件")
    p_cfg.set_defaults(func=_cmd_config)

    p_lanes = sub.add_parser("lanes", help="打印配置里的 5 路名单，并核对与官方 route 的差异")
    p_lanes.add_argument("--check", action="store_true", help="顺带检查每个分路是否够 5 名")
    p_lanes.set_defaults(func=_cmd_lanes)

    p_build = sub.add_parser("build", help="构建旧版「飞星过场」页面（已停止维护，仅留入口）")
    p_build.add_argument("--legacy", action="store_true", help="只取每个分路若干名，产物体积小一些")
    p_build.add_argument("--per-lane", type=int, default=8, help="--legacy 时每个分路取几名")
    p_build.add_argument("--size", type=int, default=128, help="头像边长像素")
    p_build.add_argument("--out", default=None, help="输出路径")
    p_build.add_argument("--refresh", action="store_true", help="忽略头像缓存，重新下载压缩")
    p_build.set_defaults(func=_cmd_build)

    p_serve = sub.add_parser("serve", help="本地预览")
    p_serve.add_argument("--port", type=int, default=8800)
    p_serve.add_argument("--page", action="store_true", help="预览 page/ 目录（默认预览 dist/）")
    p_serve.set_defaults(func=_cmd_serve)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())