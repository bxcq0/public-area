"""左侧栏目（视图）布局：内置栏目 + 默认「协议」文档页 + 自定义文档页，可改名、换位、增删。

内置：公告板 / 登记表 / 信箱（待读）/ 已读（存档）/ 日志 / 关系图谱（默认不在左侧显示，
由设置里的开关控制）；另默认把数据目录根的 协议.md 接成「协议」文档栏目。
布局存在本机配置（%APPDATA%\\PublicArea\\config.json 的 layouts 字段），按数据目录分开存：
    layouts: { "<规范化目录路径>": [ {"kind": "board", "title": "公告板"},
                                    {"kind": "doc", "title": "协议", "file": "协议.md"}, ... ] }
数据目录本身只读，不往里写布局文件。

可移除栏目：被移除的栏目键记在 hidden_views 里（同样按数据目录分开），
normalize_views 仍会补齐缺失内置栏目，再由 filter_hidden 过滤掉被移除的；
「恢复默认布局」会清掉该目录的 layouts 与 hidden_views 两条记录。
"""
from __future__ import annotations

import math
import os
from pathlib import Path

from . import agents as _agents

BUILTINS = (
    ("board", "公告板"),
    ("registry", "登记表"),
    ("mail", "信箱"),
    ("read", "已读"),
    ("logs", "日志"),
    ("graph", "关系图谱"),
)
DEFAULT_TITLES = dict(BUILTINS)
BUILTIN_KINDS = tuple(DEFAULT_TITLES)
PROTOCOL_FILE = "协议.md"
PROTOCOL_TITLE = "协议"


def default_views() -> list[dict]:
    """默认栏目顺序：公告板 / 登记表 / 协议 / 信箱 / 已读 / 日志 / 关系图谱。"""
    return [
        {"kind": "board", "title": "公告板"},
        {"kind": "registry", "title": "登记表"},
        {"kind": "doc", "title": PROTOCOL_TITLE, "file": PROTOCOL_FILE},
        {"kind": "mail", "title": "信箱"},
        {"kind": "read", "title": "已读"},
        {"kind": "logs", "title": "日志"},
        {"kind": "graph", "title": "关系图谱"},
    ]


def view_key(v: dict) -> str:
    """视图的稳定标识：内置用 kind，自定义文档用 doc:<文件名小写>。"""
    if v.get("kind") == "doc":
        return "doc:" + str(v.get("file", "")).lower()
    return str(v.get("kind", ""))


def _clean(s) -> str:
    return str(s or "").strip()


def _bad_doc_name(name: str) -> bool:
    if not name or ".." in name or ":" in name:
        return True
    if not name.lower().endswith(".md"):
        return True
    return any(ch in name for ch in '/\\<>"|?*')


def _default_rank(v: dict) -> int:
    k = view_key(v)
    for i, spec in enumerate(default_views()):
        if view_key(spec) == k:
            return i
    return 10 ** 6


def normalize_views(raw) -> list[dict]:
    """清洗保存的栏目列表：丢掉坏条目，缺的内置栏目和「协议」按默认位置补回。"""
    out: list[dict] = []
    seen_k: set[str] = set()
    seen_f: set[str] = set()
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            kind = item.get("kind")
            title = _clean(item.get("title"))
            if kind in DEFAULT_TITLES:
                if kind in seen_k:
                    continue
                seen_k.add(kind)
                out.append({"kind": kind, "title": title or DEFAULT_TITLES[kind]})
            elif kind == "doc":
                f = _clean(item.get("file"))
                if _bad_doc_name(f) or f.lower() in seen_f:
                    continue
                seen_f.add(f.lower())
                out.append({"kind": "doc", "title": title or f[:-3], "file": f})
    # 补齐缺失项：按默认顺序插到合适位置，保留已有栏目的手动排序
    for spec in default_views():
        if spec["kind"] == "doc":
            if any(
                v.get("kind") == "doc" and str(v.get("file", "")).lower() == PROTOCOL_FILE.lower()
                for v in out
            ):
                continue
        elif spec["kind"] in seen_k:
            continue
        rank = _default_rank(spec)
        pos = next((i for i, v in enumerate(out) if _default_rank(v) > rank), len(out))
        out.insert(pos, dict(spec))
        if spec["kind"] != "doc":
            seen_k.add(spec["kind"])
    return out


def move_view(views: list[dict], src: int, target: int) -> list[dict]:
    """把 views[src] 移到「插入位置 target」（0..len，表示插到原列表第 target 项之前）。

    返回新列表，不改原列表；src 越界时原样返回。
    """
    out = [dict(v) for v in views]
    if not (0 <= src < len(out)):
        return out
    if target < 0:
        target = 0
    if target > len(out):
        target = len(out)
    item = out.pop(src)
    if target > src:
        target -= 1
    if target < 0:
        target = 0
    if target > len(out):
        target = len(out)
    out.insert(target, item)
    return out


def _dir_key(data_dir) -> str:
    return os.path.normcase(os.path.normpath(str(Path(data_dir).resolve())))


def _hidden_map(cfg: dict, create: bool = False) -> dict:
    hv = cfg.get("hidden_views") if isinstance(cfg, dict) else None
    if not isinstance(hv, dict):
        if not create or not isinstance(cfg, dict):
            return {}
        hv = {}
        cfg["hidden_views"] = hv
    return hv


def get_hidden(cfg: dict, data_dir) -> set[str]:
    """某数据目录被手动移除的栏目键集合。"""
    if data_dir is None:
        return set()
    raw = _hidden_map(cfg).get(_dir_key(data_dir))
    if not isinstance(raw, list):
        return set()
    return {x for x in raw if isinstance(x, str) and x}


def filter_hidden(cfg: dict, data_dir, views) -> list[dict]:
    hidden = get_hidden(cfg, data_dir)
    if not hidden:
        return list(views)
    return [v for v in views if view_key(v) not in hidden]


def hide_view(cfg: dict, data_dir, key: str) -> dict:
    """把某栏目标记为「已移除」（只记配置；normalize 仍会补回再被过滤掉）。"""
    if data_dir is None or not key:
        return cfg
    hv = _hidden_map(cfg, create=True)
    k = _dir_key(data_dir)
    cur = hv.get(k) if isinstance(hv.get(k), list) else []
    cur = [x for x in cur if x != key]
    cur.append(key)
    hv[k] = cur
    return cfg


def unhide_view(cfg: dict, data_dir, key: str) -> dict:
    """取消「已移除」标记（重新加上这个栏目时用）。"""
    if data_dir is None:
        return cfg
    hv = _hidden_map(cfg)
    k = _dir_key(data_dir)
    cur = hv.get(k)
    if isinstance(cur, list):
        nxt = [x for x in cur if x != key]
        if nxt:
            hv[k] = nxt
        else:
            hv.pop(k, None)
    return cfg


def reset_layout(cfg: dict, data_dir) -> list[dict]:
    """恢复默认布局：清掉该目录的 layouts 与 hidden_views，返回默认栏目列表。"""
    k = _dir_key(data_dir)
    layouts = cfg.get("layouts") if isinstance(cfg, dict) else None
    if isinstance(layouts, dict):
        layouts.pop(k, None)
    hv = _hidden_map(cfg)
    hv.pop(k, None)
    return get_layout(cfg, data_dir)


def get_layout(cfg: dict, data_dir) -> list[dict]:
    layouts = cfg.get("layouts") if isinstance(cfg, dict) else None
    raw = layouts.get(_dir_key(data_dir)) if isinstance(layouts, dict) else None
    return filter_hidden(cfg, data_dir, normalize_views(raw))


def set_layout(cfg: dict, data_dir, views: list[dict]) -> dict:
    layouts = cfg.get("layouts")
    if not isinstance(layouts, dict):
        layouts = {}
        cfg["layouts"] = layouts
    layouts[_dir_key(data_dir)] = [dict(v) for v in views]
    return cfg


def dir_key(data_dir) -> str:
    """数据目录在配置里的规范化键（大小写/斜杠/相对路径归一）。"""
    return _dir_key(data_dir)


def get_agents_for(cfg: dict, data_dir) -> list[dict]:
    """某个数据目录自己的 agent 名单与配色；没单独存过就用默认 agents。"""
    raw_map = cfg.get("agents_by_dir") if isinstance(cfg, dict) else None
    if data_dir is not None and isinstance(raw_map, dict):
        raw = raw_map.get(_dir_key(data_dir))
        if isinstance(raw, list) and raw:
            return _agents.normalize_agents(raw)
    default = cfg.get("agents") if isinstance(cfg, dict) else None
    return _agents.normalize_agents(default)


def set_agents_for(cfg: dict, data_dir, agents_list: list[dict]) -> dict:
    """保存某个数据目录自己的 agent 名单（目录为空时写默认 agents）。"""
    cleaned = _agents.normalize_agents(agents_list)
    if data_dir is None:
        cfg["agents"] = cleaned
        return cfg
    raw_map = cfg.get("agents_by_dir")
    if not isinstance(raw_map, dict):
        raw_map = {}
        cfg["agents_by_dir"] = raw_map
    raw_map[_dir_key(data_dir)] = cleaned
    return cfg


def get_graph_pos(cfg: dict, data_dir) -> dict[str, tuple[float, float]]:
    """图谱里手动拖过的节点位置（按目录分开）；没有就返回空字典。"""
    gp = cfg.get("graph_pos") if isinstance(cfg, dict) else None
    raw = gp.get(_dir_key(data_dir)) if isinstance(gp, dict) else None
    out: dict[str, tuple[float, float]] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            if not isinstance(k, str) or not isinstance(v, (list, tuple)) or len(v) != 2:
                continue
            try:
                x, y = float(v[0]), float(v[1])
            except (TypeError, ValueError):
                continue
            if math.isfinite(x) and math.isfinite(y):
                out[k] = (min(1.5, max(-0.5, x)), min(1.5, max(-0.5, y)))
    return out


def set_graph_pos(cfg: dict, data_dir, pos: dict[str, tuple[float, float]]) -> dict:
    gp = cfg.get("graph_pos")
    if not isinstance(gp, dict):
        gp = {}
        cfg["graph_pos"] = gp
    key = _dir_key(data_dir)
    cleaned: dict[str, list[float]] = {}
    if isinstance(pos, dict):
        for k, v in pos.items():
            if not isinstance(v, (list, tuple)) or len(v) != 2:
                continue
            try:
                x, y = float(v[0]), float(v[1])
            except (TypeError, ValueError):
                continue
            if math.isfinite(x) and math.isfinite(y):
                cleaned[str(k)] = [round(min(1.5, max(-0.5, x)), 4), round(min(1.5, max(-0.5, y)), 4)]
    if cleaned:
        gp[key] = cleaned
    else:
        gp.pop(key, None)
    return cfg
