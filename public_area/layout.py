"""左侧栏目（视图）布局：内置四块 + 自定义文档页，可改名、换位、增删。

布局存在本机配置（%APPDATA%\\PublicArea\\config.json 的 layouts 字段），按数据目录分开存：
    layouts: { "<规范化目录路径>": [ {"kind": "board", "title": "公告板"},
                                    {"kind": "doc", "title": "协议", "file": "协议.md"}, ... ] }
数据目录本身只读，不往里写布局文件。
"""
from __future__ import annotations

import os
from pathlib import Path

BUILTINS = (
    ("board", "公告板"),
    ("registry", "登记表"),
    ("mail", "信箱"),
    ("logs", "日志"),
    ("graph", "关系图谱"),
)
DEFAULT_TITLES = dict(BUILTINS)
BUILTIN_KINDS = tuple(DEFAULT_TITLES)


def default_views() -> list[dict]:
    return [{"kind": k, "title": t} for k, t in BUILTINS]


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


def normalize_views(raw) -> list[dict]:
    """清洗保存的栏目列表：丢掉坏条目，缺的内置栏目按默认名补回。"""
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
    for k, t in BUILTINS:
        if k not in seen_k:
            out.append({"kind": k, "title": t})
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


def get_layout(cfg: dict, data_dir) -> list[dict]:
    layouts = cfg.get("layouts") if isinstance(cfg, dict) else None
    raw = layouts.get(_dir_key(data_dir)) if isinstance(layouts, dict) else None
    return normalize_views(raw)


def set_layout(cfg: dict, data_dir, views: list[dict]) -> dict:
    layouts = cfg.get("layouts")
    if not isinstance(layouts, dict):
        layouts = {}
        cfg["layouts"] = layouts
    layouts[_dir_key(data_dir)] = [dict(v) for v in views]
    return cfg
