"""分路配置：默认按官方 route 生成，之后完全以 config/lanes.json 为准。"""

from __future__ import annotations

import json
from pathlib import Path

from .parse import Hero

# 分路名沿用接口 route 原文
LANE_DEFS = [
    {"key": "top", "label": "争锋", "route": "争锋", "color": "#ff5b5b"},
    {"key": "mid", "label": "中路", "route": "中路", "color": "#a76bff"},
    {"key": "adc", "label": "赏金", "route": "赏金", "color": "#ffc24b"},
    {"key": "jungle", "label": "打野", "route": "打野", "color": "#43e3a1"},
    {"key": "support", "label": "辅助", "route": "辅助", "color": "#4cc3ff"},
]

_NOTE = (
    "分路名单：这是唯一的分路依据。heroes 里写名字即可（也接受 gid），顺序就是抽卡池的展示顺序。"
    "一个英雄可以同时出现在多个分路；没写进任何分路的英雄，会自动回落到 heroes.json 的官方 route。"
    "每个分路至少 5 名才能抽。"
)


def seed(heroes: list[Hero]) -> dict:
    lanes = []
    for definition in LANE_DEFS:
        route = definition["route"]
        picked = [h.name for h in heroes if route in h.routes]
        lanes.append(
            {
                "key": definition["key"],
                "label": definition["label"],
                "color": definition["color"],
                "route": route,
                "heroes": picked,
            }
        )
    return {"_note": _NOTE, "version": 1, "lanes": lanes}


def write_seed(heroes: list[Hero], dest: Path, force: bool = False) -> Path:
    if dest.exists() and not force:
        print(f"[config] 已存在 {dest}，跳过（加 --force 重新生成）")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    data = seed(heroes)
    dest.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[config] 已写入 {dest}")
    for lane in data["lanes"]:
        print(f"[config]   {lane['label']:<4} {len(lane['heroes']):>3} 名")
    return dest


def load(config_path: Path, heroes: list[Hero], fallback_unlisted: bool = True) -> list[dict]:
    """返回 [{key,label,color,heroes:[Hero...]}]，顺序与配置文件一致。

    配置里手写了名单的，完全按配置来；配置里一次都没出现的英雄，
    按 heroes.json 的官方 routes 自动补进对应分路（追加在末尾）。
    """
    if not config_path.exists():
        raise SystemExit(f"缺少配置文件 {config_path}，先运行：uv run lanepick config")

    data = json.loads(config_path.read_text(encoding="utf-8"))
    by_name = {h.name: h for h in heroes}
    by_gid = {h.gid: h for h in heroes}

    result = []
    manual: set[str] = set()
    for lane in data.get("lanes", []):
        members: list[Hero] = []
        missing: list[str] = []
        for item in lane.get("heroes", []):
            hero = by_name.get(str(item)) or by_gid.get(str(item))
            if hero is None:
                missing.append(str(item))
            elif hero not in members:
                members.append(hero)
                manual.add(hero.gid)
        if missing:
            print(f"[warn] {lane.get('label')} 里有 {len(missing)} 个名字在接口中找不到：{'、'.join(missing[:6])}")
        result.append(
            {
                "key": lane.get("key") or lane.get("label"),
                "label": lane.get("label") or lane.get("key"),
                "route": lane.get("route") or lane.get("label") or lane.get("key"),
                "color": lane.get("color") or "#8b5cff",
                "heroes": members,
            }
        )

    if fallback_unlisted:
        appended = _append_unlisted(result, heroes, manual)
        if appended:
            print(f"[config] {len(appended)} 名英雄未写进配置，已按官方 route 自动补位：{'、'.join(appended)}")

    for lane in result:
        if len(lane["heroes"]) < 5:
            print(f"[warn] {lane['label']} 只有 {len(lane['heroes'])} 名英雄，不足 5 名，抽奖时会跳过该项")
    return result


def _append_unlisted(result: list[dict], heroes: list[Hero], manual: set[str]) -> list[str]:
    """把没写进配置的英雄按官方 routes 追加到对应分路，返回被补位的英雄名。"""
    by_route = {lane.get("route") or lane["label"]: lane for lane in result}
    appended: list[str] = []
    for hero in heroes:
        if hero.gid in manual or not hero.routes:
            continue
        hit = False
        for route in hero.routes:
            lane = by_route.get(route)
            if lane is None or hero in lane["heroes"]:
                continue
            lane["heroes"].append(hero)
            hit = True
        if hit:
            appended.append(hero.name)
    return appended


def audit(config_path: Path, heroes: list[Hero]) -> list[str]:
    """核对配置与官方 route 的差异，返回可直接 print 的报告行。"""
    data = json.loads(config_path.read_text(encoding="utf-8"))
    by_name = {h.name: h for h in heroes}
    lines: list[str] = []
    manual: dict[str, set[str]] = {}

    for lane in data.get("lanes", []):
        label = lane.get("label") or lane.get("key")
        names = [str(x) for x in lane.get("heroes", [])]
        found = [by_name[n] for n in names if n in by_name]
        unknown = [n for n in names if n not in by_name]
        manual[label] = {h.name for h in found}
        lines.append(f"{label}（{len(found)} 名）：{'、'.join(h.name for h in found)}")
        if unknown:
            lines.append(f"  ! 配置里有 {len(unknown)} 个名字在 heroes.json 中不存在：{'、'.join(unknown)}")
        dup = {n for n in names if names.count(n) > 1}
        if dup:
            lines.append(f"  ! 同一分路里重复出现：{'、'.join(sorted(dup))}")

    lines.append("")
    lines.append("与官方 route 不一致（以配置为准）：")
    diff = 0
    for hero in heroes:
        in_manual = {label for label, names in manual.items() if hero.name in names}
        official = set(hero.routes)
        if in_manual and in_manual != official:
            diff += 1
            lines.append(
                f"  {hero.name}：配置={'/'.join(sorted(in_manual))}，官方={'/'.join(sorted(official)) or '无'}"
            )
    if not diff:
        lines.append("  无，配置与官方 route 完全一致")

    unlisted = [h.name for h in heroes if not any(h.name in n for n in manual.values())]
    lines.append("")
    lines.append(f"未写进配置、走官方 route 兜底的英雄（{len(unlisted)} 名）：{'、'.join(unlisted) or '无'}")
    return lines