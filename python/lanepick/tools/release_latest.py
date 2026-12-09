"""把 dist/index.html 作为固定入口发布到 GitHub Release（tag: lanepick-latest）。

用法：
    python tools/release_latest.py            # 用现有 dist/index.html 发布
    python tools/release_latest.py --build    # 先重新合成 dist 再发布
    python tools/release_latest.py --dry-run  # 只打印将要做什么

固定入口的含义：tag `lanepick-latest` 每次都被删除后在新提交上重建，
附件 `lanepick-latest.html` 随之替换，因此下载链接永远不变：
    https://github.com/FanchangWang/scripts/releases/download/lanepick-latest/lanepick-latest.html

依赖 gh CLI 且已登录（gh auth status）。
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

TAG = "lanepick-latest"
TITLE = "lanepick · 曙光英雄分路点将 latest"
ASSET_NAME = "lanepick-latest.html"
REPO_URL = "https://github.com/FanchangWang/scripts"
SRC_DIR = "python/lanepick"

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist" / "index.html"

NOTES = """## 固定入口：始终指向最新版

这个 Release 是页面的固定下载地址。每次发布都会把 `{tag}` tag 移到新提交并替换附件，
所以**不用记版本号**，书签这个链接就行：

```
{repo}/releases/download/{tag}/{asset}
```

## 用法

下载 `{asset}`，双击用浏览器打开即可。整个页面（结构 / 样式 / 英雄数据 / 分路图标 / Three.js / GSAP / favicon）
都内联在这一个文件里，不请求任何外部脚本；只有英雄海报和登场语音走曙光英雄官方地址，这部分需要联网。

首次打开会看到「正在构建召唤阵」的构件进度面板（阵基 · 命运 · 符印 · 咒脉 · 星辉逐项载入），
那是 3D 召唤阵初始化，依赖已在文件内，正常情况下几百毫秒内就淡出。

## 页面里有什么

- 选路 → 召唤 5 位英雄：第 1 位是主将，其余 4 位顺位替补
- **英雄名录**：首页「查看英雄名录」可打开暗金弹窗，左栏固定五路菜单、右侧滚动按分路高亮，卡片懒加载（未加载挂分路图标占位）
- **原始皮肤**：抽到的英雄皮肤条最前面固定是原始皮肤（头像 + 原画海报），零皮肤英雄也能看；默认选中最后一件皮肤（列表顺序≈出品顺序）

## 本轮数据

- 五路：争锋 34 · 中路 38 · 赏金 23 · 打野 25 · 辅助 20
- 合计 140 人次 / 103 位英雄（一人可占多路，首页按英雄名去重）
- 分路以 `config/lanes.json` 为准，配置里没有的英雄按官方 route 兜底

## 源码与重建

{repo}/tree/main/{src}

```bash
uv sync && uv run lanepick fetch
python tools/build_page_data.py --compose
python tools/build_page.py --dist        # 生成 dist/index.html
python tools/release_latest.py           # 重新发布本 Release
```

- 文件：{kb} KB
- SHA256：`{sha}`
- 提交：`{commit}`
- 发布：{time}
"""


def run(cmd: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    print("$", " ".join(cmd))
    proc = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True)
    if proc.stdout.strip():
        print(proc.stdout.rstrip())
    if proc.stderr.strip():
        print(proc.stderr.rstrip(), file=sys.stderr)
    if check and proc.returncode != 0:
        raise SystemExit(f"命令失败（{proc.returncode}）：{' '.join(cmd)}")
    return proc


def git(*args: str) -> str:
    return run(["git", *args]).stdout.strip()


def ensure_ready() -> tuple[str, str, str]:
    if shutil.which("gh") is None:
        raise SystemExit("未找到 gh CLI，先安装 GitHub CLI 并 gh auth login")
    auth = run(["gh", "auth", "status"], check=False)
    if auth.returncode != 0:
        raise SystemExit("gh 未登录，先执行 gh auth login")

    dirty = git("status", "--porcelain")
    if dirty:
        print("注意：工作区有未提交改动，Release 会打在当前 HEAD 上：")
        print(dirty)

    # gh release create --target 只认分支名或完整 SHA，短 SHA 会被 422 拒绝
    full_commit = git("rev-parse", "HEAD")
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    if branch != "main":
        raise SystemExit(f"当前分支是 {branch}，固定入口只从 main 发布")
    return full_commit, branch, git("log", "-1", "--pretty=%s")


def release_exists() -> bool:
    return run(["gh", "release", "view", TAG], check=False).returncode == 0


def main() -> None:
    parser = argparse.ArgumentParser(description="发布 lanepick-latest 固定入口 Release")
    parser.add_argument("--build", action="store_true", help="发布前重新合成 dist/index.html")
    parser.add_argument("--dry-run", action="store_true", help="只打印，不实际发布")
    args = parser.parse_args()

    if args.build:
        run([sys.executable, str(ROOT / "tools" / "build_page.py"), "--dist"])

    if not DIST.exists():
        raise SystemExit(f"缺少 {DIST}，先运行 python tools/build_page.py --dist")

    data = DIST.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    commit, branch, subject = ensure_ready()
    short = commit[:7]
    notes = NOTES.format(
        tag=TAG,
        repo=REPO_URL,
        asset=ASSET_NAME,
        src=SRC_DIR,
        kb=round(len(data) / 1024),
        sha=sha,
        commit=f"{short} {subject}",
        time=datetime.now().strftime("%Y-%m-%d %H:%M"),
    )

    print(f"附件 {ASSET_NAME}：{round(len(data) / 1024)} KB  sha256={sha[:16]}…")
    print(f"目标提交 {branch}@{short}，已有同名 Release：{'是' if release_exists() else '否'}")

    if args.dry_run:
        print("\n--- Release 说明 ---")
        print(notes)
        print("--- dry-run，未发布 ---")
        return

    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp) / ASSET_NAME
        staged.write_bytes(data)
        notes_file = Path(tmp) / "notes.md"
        notes_file.write_text(notes, encoding="utf-8", newline="\n")

        if release_exists():
            run(["gh", "release", "delete", TAG, "--yes", "--cleanup-tag"])

        run([
            "gh", "release", "create", TAG,
            "--target", commit,
            "--title", TITLE,
            "--notes-file", str(notes_file),
            str(staged),
        ])

    url = f"{REPO_URL}/releases/download/{TAG}/{ASSET_NAME}"
    print(f"\n发布完成：{REPO_URL}/releases/tag/{TAG}")
    print(f"固定下载地址：{url}")


if __name__ == "__main__":
    main()