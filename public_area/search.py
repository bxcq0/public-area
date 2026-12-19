"""全库搜索：在数据目录下所有 .md 文件里找「文件名」与「正文」命中（只读，不引依赖）。

对外入口：
    search_all(root, needle, max_files=60, max_per_file=3) -> dict
返回 dict：
    needle      关键词（去掉首尾空白）
    files       列出要显示的文件（最多 max_files 个），每项：
                  rel      相对路径（正斜杠）
                  name     文件名（去掉 .md）是否命中
                  total    正文命中总处数（不截断）
                  hits     [{"line": 行号(从 1 起), "before", "match", "after", "more"}]（每行最多一条摘要，最多 max_per_file 条；more = 本行除首处外的其余命中数）
    file_count  命中的文件总数（可能大于 len(files)）
    hit_count   正文命中总处数
    name_count  文件名命中的文件数
    truncated   没列出的文件数
范围：数据目录下所有 .md；跳过点开头的文件 / 文件夹；不分大小写。
排序：文件名命中的在前，其余在后；组内按路径自然排序（数字按数值比）。
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from . import tree

_CTX_BEFORE = 60
_CTX_AFTER = 80


def _rel_key(rel: str):
    return tuple(tree.natural_key(part) for part in rel.split("/"))


def _snippet(line: str, m: re.Match) -> dict:
    before, after = line[: m.start()], line[m.end():]
    if len(before) > _CTX_BEFORE:
        before = "…" + before[-_CTX_BEFORE:]
    if len(after) > _CTX_AFTER:
        after = after[:_CTX_AFTER] + "…"
    return {"before": before, "match": m.group(0), "after": after, "more": 0}


def search_all(root, needle: str, max_files: int = 60, max_per_file: int = 3) -> dict:
    needle = (needle or "").strip()
    out = {"needle": needle, "files": [], "file_count": 0, "hit_count": 0, "name_count": 0, "truncated": 0}
    if not needle:
        return out
    root = Path(root)
    if not root.is_dir():
        return out
    pat = re.compile(re.escape(needle), re.IGNORECASE)
    low = needle.casefold()
    candidates: list[dict] = []
    name_count = 0
    hit_count = 0

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for fn in sorted(filenames):
            if fn.startswith(".") or not fn.endswith(".md"):
                continue
            p = Path(dirpath) / fn
            try:
                rel = p.relative_to(root).as_posix()
            except ValueError:
                continue
            name_hit = low in fn[:-3].casefold()
            hits: list[dict] = []
            total = 0
            try:
                text = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                text = ""
            for ln, raw in enumerate(text.splitlines(), 1):
                line = raw.strip()
                if not line:
                    continue
                ms = list(pat.finditer(line))
                if not ms:
                    continue
                total += len(ms)
                if len(hits) < max_per_file:
                    # 同一行有多处只列一条摘要（首处高亮，其余记在 more 里），不重复刷屏
                    h = _snippet(line, ms[0])
                    h["line"] = ln
                    h["more"] = len(ms) - 1
                    hits.append(h)
            if name_hit:
                name_count += 1
            if name_hit or total:
                hit_count += total
                candidates.append({"rel": rel, "name": name_hit, "total": total, "hits": hits})

    candidates.sort(key=lambda f: (0 if f["name"] else 1, _rel_key(f["rel"])))
    out["file_count"] = len(candidates)
    out["name_count"] = name_count
    out["hit_count"] = hit_count
    out["files"] = candidates[: max(0, max_files)]
    out["truncated"] = max(0, len(candidates) - len(out["files"]))
    return out
