"""按数据目录分开的本机配置：目录树展开状态、agent 名单与配色、图谱节点位置。

v1.3.0 起左侧栏改成数据目录的真实目录树（见 tree.py），不再有「栏目布局 / 隐藏栏目」；
这里只保留：
    dir_key        数据目录在配置里的规范化键
    get_expanded / set_expanded   目录树里展开着的文件夹（按目录分开）
    get_agents_for / set_agents_for  agent 名单与配色（按目录分开，没存过用默认）
    get_graph_pos / set_graph_pos    关系图谱里手动拖过的节点位置（按目录分开）
"""
from __future__ import annotations

import math
import os
from pathlib import Path

from . import agents as _agents


def _dir_key(data_dir) -> str:
    return os.path.normcase(os.path.normpath(str(Path(data_dir).resolve())))


def dir_key(data_dir) -> str:
    """数据目录在配置里的规范化键（大小写/斜杠/相对路径归一）。"""
    return _dir_key(data_dir)


def _expanded_map(cfg: dict, create: bool = False) -> dict:
    te = cfg.get("tree_expanded") if isinstance(cfg, dict) else None
    if not isinstance(te, dict):
        if not create or not isinstance(cfg, dict):
            return {}
        te = {}
        cfg["tree_expanded"] = te
    return te


def get_expanded(cfg: dict, data_dir) -> set[str]:
    """某数据目录在目录树里展开着的文件夹 rel 集合。"""
    if data_dir is None:
        return set()
    raw = _expanded_map(cfg).get(_dir_key(data_dir))
    if not isinstance(raw, list):
        return set()
    return {x for x in raw if isinstance(x, str) and x}


def set_expanded(cfg: dict, data_dir, expanded) -> dict:
    """保存某数据目录的展开状态；空集合就把该目录的记录删掉。"""
    if data_dir is None:
        return cfg
    te = _expanded_map(cfg, create=True)
    k = _dir_key(data_dir)
    keys: list[str] = []
    if expanded:
        for x in expanded:
            if isinstance(x, str) and x and x not in keys:
                keys.append(x)
    if keys:
        te[k] = keys
    else:
        te.pop(k, None)
    return cfg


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
            if not isinstance(k, str) or not isinstance(v, (list, tuple)) or len(v) != 2:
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
