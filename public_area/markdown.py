"""轻量 Markdown 解析（公共区用到的语法子集，不引第三方库）。

对外入口：
    inline_tokens(text) -> list[(text, tags)]   # 行内：**加粗**、`代码`、[链接](url)
    parse_blocks(text)  -> list[dict]           # 块级：标题 / 列表 / 引用 / 表格 / 代码块 / 段落
    strip_frontmatter(text) -> str              # 去掉文档开头的 YAML 头（--- ... ---）
"""
from __future__ import annotations

import re

BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
CODE_RE = re.compile(r"`([^`]+)`")
LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_OL_RE = re.compile(r"^\d+[.)]\s+")
_BLOCK_START_RE = re.compile(r"^(#{1,6}\s|>|\||-\s|\d+[.)]\s|```)")
_FRONTMATTER_RE = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n?", re.S)


def strip_frontmatter(text: str) -> str:
    """去掉文档开头的 YAML 头（--- ... ---），正文照常显示。"""
    m = _FRONTMATTER_RE.match(text or "")
    return text[m.end():] if m else text


# --------------------------------------------------------------------------
# 行内
# --------------------------------------------------------------------------

def _links(text: str) -> list[tuple[str, set]]:
    out: list[tuple[str, set]] = []
    pos = 0
    for m in LINK_RE.finditer(text):
        if m.start() > pos:
            out.append((text[pos:m.start()], set()))
        out.append((m.group(1), {("link", m.group(2))}))
        pos = m.end()
    if pos < len(text):
        out.append((text[pos:], set()))
    return out


def _plain(text: str) -> list[tuple[str, set]]:
    """处理 `code` 与链接（不含加粗）。"""
    out: list[tuple[str, set]] = []
    pos = 0
    for m in CODE_RE.finditer(text):
        if m.start() > pos:
            out.extend(_links(text[pos:m.start()]))
        out.append((m.group(1), {"code"}))
        pos = m.end()
    if pos < len(text):
        out.extend(_links(text[pos:]))
    return out


def inline_tokens(text: str) -> list[tuple[str, set]]:
    """把一行文字切成 (片段, 样式标签集合)。

    标签集合里可能有："bold"、"code"、("link", url)。
    """
    out: list[tuple[str, set]] = []
    pos = 0
    for m in BOLD_RE.finditer(text):
        if m.start() > pos:
            out.extend(_plain(text[pos:m.start()]))
        for seg, tags in _plain(m.group(1)):
            out.append((seg, tags | {"bold"}))
        pos = m.end()
    if pos < len(text):
        out.extend(_plain(text[pos:]))
    return out


# --------------------------------------------------------------------------
# 块级
# --------------------------------------------------------------------------

def _split_row(row: str) -> list[str]:
    s = row.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _is_sep(line: str) -> bool:
    return bool(re.match(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?$", line.strip()))


def parse_blocks(text: str) -> list[dict]:
    """把 markdown 正文切成块，供界面层按样式渲染。"""
    lines = text.splitlines()
    blocks: list[dict] = []
    i, n = 0, len(lines)

    while i < n:
        s = lines[i].strip()
        if not s:
            i += 1
            continue

        # 代码块
        if s.startswith("```"):
            j = i + 1
            buf: list[str] = []
            while j < n and not lines[j].strip().startswith("```"):
                buf.append(lines[j])
                j += 1
            blocks.append({"type": "code", "text": "\n".join(buf)})
            i = j + 1
            continue

        # 标题
        m = _HEADING_RE.match(s)
        if m:
            blocks.append({"type": "h", "level": min(len(m.group(1)), 3), "text": m.group(2).strip()})
            i += 1
            continue

        # 表格
        if s.startswith("|") and i + 1 < n and _is_sep(lines[i + 1]):
            header = _split_row(s)
            i += 2
            rows: list[list[str]] = []
            while i < n and lines[i].strip().startswith("|"):
                rows.append(_split_row(lines[i].strip()))
                i += 1
            blocks.append({"type": "table", "header": header, "rows": rows})
            continue

        # 引用
        if s.startswith(">"):
            buf = []
            while i < n and lines[i].strip().startswith(">"):
                buf.append(lines[i].strip()[1:].strip())
                i += 1
            blocks.append({"type": "quote", "text": " ".join(b for b in buf if b)})
            continue

        # 无序列表（带缩进续行）
        if s.startswith("- "):
            items: list[str] = []
            while i < n:
                raw = lines[i]
                cur = raw.strip()
                if cur.startswith("- "):
                    items.append(cur[2:].strip())
                elif items and raw[:1] in (" ", "\t") and cur:
                    items[-1] += " " + cur
                else:
                    break
                i += 1
            blocks.append({"type": "ul", "items": items})
            continue

        # 有序列表
        if _OL_RE.match(s):
            items = []
            while i < n and _OL_RE.match(lines[i].strip()):
                items.append(_OL_RE.sub("", lines[i].strip()))
                i += 1
            blocks.append({"type": "ol", "items": items})
            continue

        # 段落
        buf = []
        while i < n:
            cur = lines[i].strip()
            if not cur:
                break
            if _BLOCK_START_RE.match(cur):
                break
            buf.append(cur)
            i += 1
        if buf:
            blocks.append({"type": "p", "text": " ".join(buf)})

    return blocks
