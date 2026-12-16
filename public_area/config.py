"""本机配置（不进仓库、不在数据目录里）。

位置：%APPDATA%\\PublicArea\\config.json
字段：
    data_dir  数据目录（绝对路径）
    theme     auto / light / dark
    layouts   左侧栏目布局，按数据目录分开：{ "<目录路径>": [ {kind,title[,file]}, ... ] }
    agents    协作者（agent）名单与配色：[ {name, aliases, color}, ... ]
    graph_pos 关系图谱里手动拖过的节点位置，按数据目录分开：
              { "<目录路径>": { "<对话线 key>": [x, y] } }（0..1 归一化坐标）
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import agents as _agents

APP_DIR_NAME = "PublicArea"
DEFAULT_SUGGEST = Path(r"D:\data\公共区")


def config_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / APP_DIR_NAME / "config.json"


def _defaults() -> dict:
    return {"data_dir": "", "theme": "auto", "layouts": {}, "agents": _agents.normalize_agents(None), "graph_pos": {}}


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
            if isinstance(raw.get("layouts"), dict):
                cfg["layouts"] = raw["layouts"]
            if isinstance(raw.get("agents"), list):
                cfg["agents"] = _agents.normalize_agents(raw["agents"])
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
        out = {
            "data_dir": str(cfg.get("data_dir", "")),
            "theme": str(cfg.get("theme", "auto")),
            "layouts": layouts if isinstance(layouts, dict) else {},
            "agents": _agents.normalize_agents(cfg.get("agents")),
            "graph_pos": graph_pos if isinstance(graph_pos, dict) else {},
        }
        p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        # 配置写不进去不该影响使用（下次重新选目录即可）
        pass
