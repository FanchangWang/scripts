"""解析接口原文：两跳引用 + dict 表里存 JSON 字符串。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(slots=True)
class Hero:
    gid: str
    name: str
    nick: str
    roles: list[str]
    routes: list[str]
    head: str
    hlimg: str = ""
    skin_title: str = ""
    skin_icon: str = ""
    skin_poster: str = ""
    figure: str = ""
    skins: list[str] = field(default_factory=list)
    skin_assets: list[dict] = field(default_factory=list)
    voice: str = ""

    def to_dict(self) -> dict:
        return {
            "gid": self.gid,
            "name": self.name,
            "nick": self.nick,
            "roles": self.roles,
            "routes": self.routes,
            "head": self.head,
            "hlimg": self.hlimg,
            "skin_title": self.skin_title,
            "skin_icon": self.skin_icon,
            "skin_poster": self.skin_poster,
            "figure": self.figure,
            "skin_assets": self.skin_assets,
            "skins": self.skins,
            "voice": self.voice,
        }


def _first(value, default: str = "") -> str:
    if isinstance(value, list):
        return str(value[0]) if value else default
    if value is None:
        return default
    return str(value)


def _as_list(value) -> list[str]:
    if isinstance(value, list):
        return [str(v) for v in value if v]
    if value:
        return [str(value)]
    return []


def load_raw(raw_path: Path) -> dict:
    with raw_path.open(encoding="utf-8") as fp:
        return json.load(fp)


def load_heroes(raw_path: Path) -> list[Hero]:
    raw = load_raw(raw_path)
    table: dict[str, str] = raw["dict"]
    rows = raw["data"]["c_40"]["v"]

    heroes: list[Hero] = []
    seen: set[str] = set()
    for row in rows:
        key = row.get("k")
        blob = table.get(key)
        if not blob:
            continue
        payload = json.loads(blob).get("zh_CN") or {}
        gid = str(payload.get("gid") or key)
        name = str(payload.get("name") or "").strip()
        head = _first(payload.get("head"))
        if not name or not head or gid in seen:
            continue
        seen.add(gid)
        raw_skins = [s for s in (payload.get("skin") or []) if isinstance(s, dict)]
        # 接口里皮肤按发布时间排列，最后一位最新，用它当「最好的皮肤」
        best = next((s for s in reversed(raw_skins) if _first(s.get("img")) or _first(s.get("icon"))), {})
        # 海报：skin[].img 是 3000×1350 起的横版大图，做结果页整屏封面
        poster = next(
            (_first(s.get("img")) for s in reversed(raw_skins) if _first(s.get("img"))),
            "",
        )
        # 透明立绘：皮肤 skin[].np（909×457 半身）优先，退回英雄 npo
        figure = _first(best.get("np")) or _first(payload.get("npo"))
        # 皮肤切换条：每件皮肤的标题 / 头像 / 海报 / 透明立绘
        skin_assets = [
            {
                "title": str(s.get("title") or ""),
                "icon": _first(s.get("icon")),
                "poster": _first(s.get("img")),
                "figure": _first(s.get("np")),
            }
            for s in raw_skins
            if s.get("title") and (_first(s.get("icon")) or _first(s.get("img")))
        ]
        heroes.append(
            Hero(
                gid=gid,
                name=name,
                nick=str(payload.get("nick") or ""),
                roles=_as_list(payload.get("role")),
                routes=_as_list(payload.get("route")),
                head=head,
                hlimg=_first(payload.get("hlimg")),
                skin_title=str(best.get("title") or ""),
                skin_icon=_first(best.get("icon")),
                skin_poster=poster,
                figure=figure,
                skin_assets=skin_assets,
                skins=[str(s.get("title")) for s in raw_skins if s.get("title")],
            )
        )
    return heroes


def dump_heroes(heroes: list[Hero], dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(
        json.dumps([h.to_dict() for h in heroes], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


WIKI_ORIGINAL_FALLBACK = "https://webcloudplt.oss.jjbisai.com/fw/c/100016/Poster/{gid}00.png"


def load_wiki_assets(champs_path: Path) -> dict[str, dict]:
    """从英雄名录接口（category/4/14）取三样封面素材，键为 ghid。

    - ``icon``：方形英雄头像（h_h），做「原始皮肤」小图
    - ``thumb``：名录竖版封面（h_si，410×442），做英雄名录卡片图
    - ``poster``：原始皮肤海报（oskin），做结果页原始皮肤整屏封面
    """
    if not champs_path.exists():
        print(f"[parse] 缺少 {champs_path.name}，本次构建不含名录封面（可运行 fetch 补上）")
        return {}
    raw = load_raw(champs_path)
    assets: dict[str, dict] = {}
    for blob in (raw.get("dict") or {}).values():
        try:
            payload = json.loads(blob).get("zh_CN") or {}
        except (TypeError, ValueError):
            continue
        gid = str(payload.get("ghid") or "")
        if not gid or gid in assets:
            continue
        poster = _first(payload.get("oskin"))
        assets[gid] = {
            "icon": _first(payload.get("h_h")),
            "thumb": _first(payload.get("h_si")),
            "poster": poster or WIKI_ORIGINAL_FALLBACK.format(gid=gid),
            "role_tag": "/".join(_as_list(payload.get("role_t"))),
        }
    print(f"[parse] 名录素材 {len(assets)} 位英雄")
    return assets


VOICE_TITLE = "登场"


def load_voices(champs_path: Path) -> dict[str, str]:
    """从英雄分类接口里取每个英雄的「登场」语音，键为 ghid（与主表 gid 一致）。"""
    if not champs_path.exists():
        print(f"[parse] 缺少 {champs_path.name}，本次构建不含语音（可运行 fetch 补上）")
        return {}
    raw = load_raw(champs_path)
    table = raw.get("dict") or {}
    voices: dict[str, str] = {}
    for blob in table.values():
        try:
            payload = json.loads(blob).get("zh_CN") or {}
        except (TypeError, ValueError):
            continue
        gid = str(payload.get("ghid") or "")
        if not gid or gid in voices:
            continue
        for item in payload.get("h_a") or []:
            if not isinstance(item, dict) or item.get("title") != VOICE_TITLE:
                continue
            url = _first(item.get("url"))
            if url:
                voices[gid] = url
                break
    print(f"[parse] 登场语音 {len(voices)} 个")
    return voices