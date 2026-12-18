"""数据目录的目录树（左侧栏用）：真实文件夹与 .md 文件。

只读：只列目录与文件名，不改、不读内容。
节点按相对路径（统一用正斜杠 /）识别：
    公告板.md / 登记表.md            → board / registry（专门渲染）
    信箱/、已读/、日志/ 及其子夹      → 聚合/分批视图（信箱按 收件人 → 对话线）
    信箱/.../信.md、已读/.../信.md    → letter（单封信）
    日志/YYYY-MM.md                  → logmonth（该月流水）
    其余 .md 文件                    → doc
    其余文件夹                       → folder（通用文件夹视图）
排序：
    根目录：约定项按固定顺序（公告板 / 登记表 / 协议 / 信箱 / 已读 / 日志），
            其余文件夹在前、文件在后，按名字自然排序（数字按数值比，01- 前缀生效）；
    子目录：文件夹在前、文件在后，按名字自然排序。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import data

ROOT_ORDER = (data.BOARD_FILE, data.REGISTRY_FILE, "协议.md", data.MAIL_DIR, data.READ_DIR, data.LOG_DIR)


@dataclass
class TreeNode:
    rel: str                       # 相对数据目录的路径，正斜杠分隔；根节点自身为 ""
    name: str                      # 文件/文件夹名（含扩展名）
    is_dir: bool
    kind: str = "doc"
    children: list["TreeNode"] = field(default_factory=list)

    @property
    def label(self) -> str:
        if not self.is_dir and self.name.lower().endswith(".md"):
            return self.name[:-3]
        return self.name


def natural_key(name: str):
    """自然排序键：数字按数值比（2 < 10），其余不区分大小写。"""
    parts = []
    for tok in re.split(r"(\d+)", name):
        if not tok:
            continue
        if tok.isdigit():
            parts.append((0, int(tok), ""))
        else:
            parts.append((1, 0, tok.casefold()))
    return tuple(parts)


def kind_for(rel: str, is_dir: bool) -> str:
    """按相对路径判断节点类型（约定节点 / 普通文档 / 通用文件夹）。"""
    parts = [p for p in rel.split("/") if p]
    top = parts[0] if parts else ""
    n = len(parts)
    if is_dir:
        if n == 1:
            if top == data.MAIL_DIR:
                return "mail"
            if top == data.READ_DIR:
                return "read"
            if top == data.LOG_DIR:
                return "logs"
            return "folder"
        if top == data.MAIL_DIR:
            return "mailbox" if n == 2 else ("lane" if n == 3 else "folder")
        if top == data.READ_DIR:
            return "readbox" if n == 2 else ("readlane" if n == 3 else "folder")
        return "folder"
    # 文件（只有 .md 会进树）
    if n == 1:
        if top == data.BOARD_FILE:
            return "board"
        if top == data.REGISTRY_FILE:
            return "registry"
        return "doc"
    if top in (data.MAIL_DIR, data.READ_DIR):
        return "letter"
    if top == data.LOG_DIR and n == 2:
        return "logmonth"
    return "doc"


def _sort_key(node: TreeNode, is_root: bool):
    if is_root:
        for i, name in enumerate(ROOT_ORDER):
            if node.name.casefold() == name.casefold():
                return (0, i, (), 0, ())
        return (1, 0, natural_key(node.name), 0 if node.is_dir else 1, ())
    return (0 if node.is_dir else 1, natural_key(node.name))


def sort_nodes(nodes: list[TreeNode], is_root: bool = False) -> list[TreeNode]:
    return sorted(nodes, key=lambda n: _sort_key(n, is_root))


def build_tree(src: Path) -> list[TreeNode]:
    """扫描数据目录，返回排好序的树根列表（只有文件夹和 .md 文件，忽略 . 开头的隐藏项）。"""
    src = Path(src)
    if not src.is_dir():
        return []

    def scan(d: Path, rel: str, depth: int) -> list[TreeNode]:
        try:
            entries = list(os.scandir(d))
        except OSError:
            return []
        out: list[TreeNode] = []
        for e in entries:
            name = e.name
            if name.startswith("."):
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    r = f"{rel}/{name}" if rel else name
                    out.append(
                        TreeNode(
                            rel=r,
                            name=name,
                            is_dir=True,
                            kind=kind_for(r, True),
                            children=scan(Path(e.path), r, depth + 1),
                        )
                    )
                elif e.is_file() and name.lower().endswith(".md"):
                    r = f"{rel}/{name}" if rel else name
                    out.append(TreeNode(rel=r, name=name, is_dir=False, kind=kind_for(r, False)))
            except OSError:
                continue
        return sort_nodes(out, depth == 0)

    return scan(src, "", 0)


def flatten(nodes: list[TreeNode]) -> list[TreeNode]:
    """先序展开（用于找节点、取所有 rel）。"""
    out: list[TreeNode] = []
    for n in nodes:
        out.append(n)
        if n.children:
            out.extend(flatten(n.children))
    return out


def find_node(nodes: list[TreeNode], rel: str) -> TreeNode | None:
    for n in flatten(nodes):
        if n.rel == rel:
            return n
    return None


def ancestors(rel: str) -> list[str]:
    """rel 的所有上层文件夹 rel（不含自身）：信箱/WorkBuddy/毕设线/信.md → [信箱, 信箱/WorkBuddy, 信箱/WorkBuddy/毕设线]。"""
    parts = [p for p in rel.split("/") if p]
    return ["/".join(parts[:i]) for i in range(1, len(parts))]
