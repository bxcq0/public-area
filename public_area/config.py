"""本机配置（不进仓库、不在数据目录里）。

位置：%APPDATA%\\PublicArea\\config.json
字段：
    data_dir  公共区数据目录（绝对路径）
    theme     auto / light / dark
"""
from __future__ import annotations

import json
import os
from pathlib import Path

APP_DIR_NAME = "PublicArea"
DEFAULT_SUGGEST = Path(r"D:\data\公共区")

_DEFAULTS = {"data_dir": "", "theme": "auto"}


def config_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / APP_DIR_NAME / "config.json"


def load_config() -> dict:
    cfg = dict(_DEFAULTS)
    p = config_path()
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            for k in _DEFAULTS:
                if k in raw and isinstance(raw[k], str):
                    cfg[k] = raw[k]
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg: dict) -> None:
    p = config_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        out = {k: str(cfg.get(k, _DEFAULTS[k])) for k in _DEFAULTS}
        p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        # 配置写不进去不该影响使用（下次重新选目录即可）
        pass
