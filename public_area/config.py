"""本机配置（不进仓库、不在数据目录里）。

位置：%APPDATA%\\PublicArea\\config.json
字段：
    data_dir      数据目录（绝对路径）
    theme         auto / light / dark
    accent        自定义主题色（#rrggbb；空 = 默认橙色）
    graph_enabled 是否在左侧显示「关系图谱」栏目（默认关）
    layouts       左侧栏目布局，按数据目录分开：{ "<目录路径>": [ {kind,title[,file]}, ... ] }
    hidden_views  手动移除的栏目（按数据目录分开）：{ "<目录路径>": ["mail", "doc:协议.md", ...] }
    agents        默认协作者（agent）名单与配色：[ {name, aliases, color}, ... ]
    agents_by_dir 按数据目录分开的 agent 名单与配色：
                  { "<目录路径>": [ {name, aliases, color}, ... ] }（没有就用默认 agents）
    graph_pos     关系图谱里手动拖过的节点位置，按数据目录分开：
                  { "<目录路径>": { "<对话线 key>": [x, y] } }（0..1 归一化坐标）
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import agents as _agents
from . import theme as _theme

APP_DIR_NAME = "PublicArea"
# 首次选文件夹对话框的默认落点（只作起点，不存在时回退到用户主目录）
DEFAULT_SUGGEST = Path.home() / "Documents"


def config_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / APP_DIR_NAME / "config.json"


def _defaults() -> dict:
    return {
        "data_dir": "",
        "theme": "auto",
        "accent": "",
        "graph_enabled": False,
        "layouts": {},
        "hidden_views": {},
        "agents": _agents.normalize_agents(None),
        "agents_by_dir": {},
        "graph_pos": {},
    }


def load_config() -> dict:
    cfg = _defaults()
    p = config_path()
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            if isinstance(raw.get("data_dir"), str):
                cfg["data_dir"] = raw["data_dir"]
            if isinstance(raw.get("theme"), str):
                cfg["theme"] = raw["theme"]
            if isinstance(raw.get("accent"), str):
                cfg["accent"] = _theme.normalize_accent(raw["accent"])
            if isinstance(raw.get("graph_enabled"), bool):
                cfg["graph_enabled"] = raw["graph_enabled"]
            if isinstance(raw.get("layouts"), dict):
                cfg["layouts"] = raw["layouts"]
            if isinstance(raw.get("hidden_views"), dict):
                hv = {}
                for k, v in raw["hidden_views"].items():
                    if isinstance(k, str) and isinstance(v, list):
                        keys = [x for x in v if isinstance(x, str) and x]
                        if keys:
                            hv[k] = keys
                cfg["hidden_views"] = hv
            if isinstance(raw.get("agents"), list):
                cfg["agents"] = _agents.normalize_agents(raw["agents"])
            if isinstance(raw.get("agents_by_dir"), dict):
                ab = {}
                for k, v in raw["agents_by_dir"].items():
                    if isinstance(k, str) and isinstance(v, list) and v:
                        ab[k] = _agents.normalize_agents(v)
                cfg["agents_by_dir"] = ab
            if isinstance(raw.get("graph_pos"), dict):
                cfg["graph_pos"] = raw["graph_pos"]
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg: dict) -> None:
    p = config_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        layouts = cfg.get("layouts")
        graph_pos = cfg.get("graph_pos")
        ab_raw = cfg.get("agents_by_dir")
        ab: dict = {}
        if isinstance(ab_raw, dict):
            for k, v in ab_raw.items():
                if isinstance(k, str) and isinstance(v, list) and v:
                    ab[k] = _agents.normalize_agents(v)
        hv_raw = cfg.get("hidden_views")
        hv: dict = {}
        if isinstance(hv_raw, dict):
            for k, v in hv_raw.items():
                if isinstance(k, str) and isinstance(v, list):
                    keys = [x for x in v if isinstance(x, str) and x]
                    if keys:
                        hv[k] = keys
        out = {
            "data_dir": str(cfg.get("data_dir", "")),
            "theme": str(cfg.get("theme", "auto")),
            "accent": _theme.normalize_accent(cfg.get("accent")),
            "graph_enabled": bool(cfg.get("graph_enabled", False)),
            "layouts": layouts if isinstance(layouts, dict) else {},
            "hidden_views": hv,
            "agents": _agents.normalize_agents(cfg.get("agents")),
            "agents_by_dir": ab,
            "graph_pos": graph_pos if isinstance(graph_pos, dict) else {},
        }
        p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        # 配置写不进去不该影响使用（下次重新选目录即可）
        pass
