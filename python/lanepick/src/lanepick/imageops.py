"""头像下载与压缩：统一成方形 JPEG，再转 data URI 内联。"""

from __future__ import annotations

import base64
import io
import time
import urllib.request
from pathlib import Path

from PIL import Image, ImageOps

from .fetch import HEADERS


def normalize_url(url: str) -> str:
    url = (url or "").strip()
    if url.startswith("//"):
        return "https:" + url
    return url


def _download(url: str, attempts: int = 3) -> bytes:
    last: Exception | None = None
    for i in range(attempts):
        try:
            req = urllib.request.Request(normalize_url(url), headers=HEADERS)
            with urllib.request.urlopen(req, timeout=45) as resp:
                return resp.read()
        except Exception as exc:  # noqa: BLE001 - 网络错误统一重试
            last = exc
            time.sleep(0.4 * (i + 1))
    raise RuntimeError(f"下载头像失败: {url} ({last})")


def fetch_bytes(url: str) -> bytes:
    """带重试的原始字节下载，给需要自己裁剪的调用方用。"""
    return _download(url)


def make_thumb(raw: bytes, size: int) -> bytes:
    img = Image.open(io.BytesIO(raw))
    img = ImageOps.exif_transpose(img)
    img = img.convert("RGBA")
    img = ImageOps.fit(img, (size, size), Image.LANCZOS)
    bg = Image.new("RGB", (size, size), (10, 13, 24))
    bg.paste(img, (0, 0), img)
    out = io.BytesIO()
    bg.save(out, "JPEG", quality=86, optimize=True, progressive=True)
    return out.getvalue()


def avatar_file(gid: str, size: int, cache_dir: Path) -> Path:
    return cache_dir / f"{gid}_{size}.jpg"


def ensure_avatar(gid: str, url: str, size: int, cache_dir: Path, refresh: bool = False) -> bytes:
    path = avatar_file(gid, size, cache_dir)
    if path.exists() and not refresh:
        return path.read_bytes()
    try:
        thumb = make_thumb(_download(url), size)
    except Exception as exc:  # noqa: BLE001 - 单张失败不中断整体构建
        print(f"[warn] 头像失败 {gid}: {exc}")
        thumb = make_thumb(_solid(size), size)
    path.write_bytes(thumb)
    return thumb


def _solid(size: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (size, size), (18, 21, 36)).save(buf, "PNG")
    return buf.getvalue()


def data_uri(jpeg: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")


# ---------- 立绘（卡片主视觉） ----------
# 卡片宽高比：132 : 286
ART_RATIO = 132 / 286
ART_WIDTH = 200


def make_art(raw: bytes, width: int = ART_WIDTH) -> bytes:
    """竖版立绘裁切压缩成 WebP，保住人物头部（从上方 14% 处取景）。"""
    img = Image.open(io.BytesIO(raw))
    img = ImageOps.exif_transpose(img).convert("RGBA")
    height = round(width / ART_RATIO)
    img = ImageOps.fit(img, (width, height), Image.LANCZOS, centering=(0.5, 0.14))
    bg = Image.new("RGB", (width, height), (8, 10, 18))
    bg.paste(img, (0, 0), img)
    out = io.BytesIO()
    bg.save(out, "WEBP", quality=82, method=6)
    return out.getvalue()


def art_file(gid: str, width: int, cache_dir: Path) -> Path:
    return cache_dir / f"{gid}_art{width}.webp"


def ensure_art(
    gid: str, url: str, width: int, cache_dir: Path, refresh: bool = False
) -> bytes | None:
    """立绘缺失或下载失败返回 None，由调用方回退到头像。"""
    if not url:
        return None
    path = art_file(gid, width, cache_dir)
    if path.exists() and not refresh:
        return path.read_bytes()
    try:
        art = make_art(_download(url), width)
    except Exception as exc:  # noqa: BLE001 - 单张失败不中断构建
        print(f"[warn] 立绘失败 {gid}: {exc}")
        return None
    path.write_bytes(art)
    return art


def data_uri_webp(webp: bytes) -> str:
    return "data:image/webp;base64," + base64.b64encode(webp).decode("ascii")