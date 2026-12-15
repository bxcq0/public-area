"""读取数据目录（公告板 / 登记表 / 信箱 / 日志）为结构化数据。

只读：本模块不会向数据目录写任何东西。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .markdown import parse_blocks

BOARD_FILE = "公告板.md"
REGISTRY_FILE = "登记表.md"
LOG_DIR = "日志"
MAIL_DIR = "信箱"
READ_DIR = "已读"


# --------------------------------------------------------------------------
# 数据结构
# --------------------------------------------------------------------------

@dataclass
class Section:
    title: str
    updated: str
    blocks: list[dict] = field(default_factory=list)


@dataclass
class Topic:
    topic: str
    owner: str
    status: str
    next: str
    where: str


@dataclass
class Letter:
    file: str
    folder: str          # "Kai" / "DSH"（待读）或 "已读"
    sender: str
    receiver: str
    time: str
    subject: str
    blocks: list[dict] = field(default_factory=list)

    @property
    def key(self) -> str:
        return self.folder + "/" + self.file

    @property
    def pending(self) -> bool:
        return self.folder != READ_DIR


@dataclass
class LogEntry:
    time: str
    who: str
    text: str


@dataclass
class LogMonth:
    month: str
    heading: str
    entries: list[LogEntry] = field(default_factory=list)


@dataclass
class PublicData:
    src: Path
    board_title: str = "公告板"
    board_intro: list[dict] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)

    registry_title: str = "登记表"
    registry_intro: list[dict] = field(default_factory=list)
    registry_columns: list[str] = field(default_factory=list)
    topics: list[Topic] = field(default_factory=list)
    registry_more: list[dict] = field(default_factory=list)

    pending: list[Letter] = field(default_factory=list)
    read: list[Letter] = field(default_factory=list)

    logs: list[LogMonth] = field(default_factory=list)

    @property
    def log_count(self) -> int:
        return sum(len(m.entries) for m in self.logs)


# --------------------------------------------------------------------------
# 工具
# --------------------------------------------------------------------------

def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def looks_like_public_area(src: Path) -> bool:
    """目录里至少要有公告板或登记表之一，才认为是公共区数据目录。"""
    if not src or not src.is_dir():
        return False
    return (src / BOARD_FILE).is_file() or (src / REGISTRY_FILE).is_file()


def signature(src: Path | None, docs=()) -> tuple:
    """数据目录的「指纹」：相关 markdown 的路径 + 修改时间 + 大小。

    监听线程每轮比较指纹，变了就重读。docs 是左侧自定义文档栏目的文件名（数据目录根下）。
    """
    if not src or not src.is_dir():
        return ()
    items: list[tuple] = []

    def add(p: Path) -> None:
        try:
            st = p.stat()
            items.append((str(p), st.st_mtime_ns, st.st_size))
        except OSError:
            pass

    for name in (BOARD_FILE, REGISTRY_FILE):
        p = src / name
        if p.is_file():
            add(p)
    for name in docs or ():
        p = src / name
        if p.is_file():
            add(p)

    dirs: list[Path] = []
    for sub in (LOG_DIR, READ_DIR):
        d = src / sub
        if d.is_dir():
            dirs.append(d)
    mail_root = src / MAIL_DIR
    if mail_root.is_dir():  # 信箱下每个子文件夹 = 某个成员的信箱（名字不限）
        try:
            dirs.extend(sorted(p for p in mail_root.iterdir() if p.is_dir()))
        except OSError:
            pass
    for d in dirs:
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for name in names:
            if name.lower().endswith(".md"):
                add(d / name)

    return tuple(items)


# --------------------------------------------------------------------------
# 四块解析
# --------------------------------------------------------------------------

def parse_board(text: str) -> tuple[str, list[dict], list[Section]]:
    title = ""
    intro: list[str] = []
    raw: list[dict] = []
    cur: dict | None = None

    for line in text.splitlines():
        if line.startswith("# ") and not title:
            title = line[2:].strip()
        elif line.startswith("## "):
            cur = {"title": line[3:].strip(), "lines": []}
            raw.append(cur)
        elif cur is None:
            intro.append(line)
        else:
            cur["lines"].append(line)

    sections: list[Section] = []
    for sec in raw:
        updated = ""
        for line in sec["lines"]:
            m = re.match(r"^-\s*最后更新[:：]\s*(.+)$", line.strip())
            if m:
                updated = m.group(1).strip()
                break
        sections.append(
            Section(title=sec["title"], updated=updated, blocks=parse_blocks("\n".join(sec["lines"])))
        )
    return title or "公告板", parse_blocks("\n".join(intro)), sections


def parse_registry(text: str) -> tuple[str, list[dict], list[str], list[Topic], list[dict]]:
    lines = text.splitlines()
    title = ""
    pre: list[str] = []
    post: list[str] = []
    columns: list[str] = []
    rows: list[list[str]] = []

    i, n = 0, len(lines)
    seen_table = False
    while i < n:
        line = lines[i]
        if not title and line.startswith("# "):
            title = line[2:].strip()
            i += 1
            continue
        if (not seen_table) and line.strip().startswith("|") and i + 1 < n and _is_table_sep(lines[i + 1]):
            columns = _split_row(line.strip())
            i += 2
            while i < n and lines[i].strip().startswith("|"):
                rows.append(_split_row(lines[i].strip()))
                i += 1
            seen_table = True
            continue
        (post if seen_table else pre).append(line)
        i += 1

    topics: list[Topic] = []
    for row in rows:
        cells = row + [""] * (5 - len(row))
        topics.append(Topic(topic=cells[0], owner=cells[1], status=cells[2], next=cells[3], where=cells[4]))

    return (
        title or "登记表",
        parse_blocks("\n".join(pre)),
        columns,
        topics,
        parse_blocks("\n".join(post)),
    )


def _is_table_sep(line: str) -> bool:
    return bool(re.match(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?$", line.strip()))


def _split_row(row: str) -> list[str]:
    s = row.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def parse_letter(path: Path, folder: str) -> Letter:
    raw = read_text(path)
    meta: dict[str, str] = {}
    body = raw

    if raw.startswith("---"):
        m = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n?(.*)$", raw, re.S)
        if m:
            fm, body = m.group(1), m.group(2)
            for line in fm.splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip()

    if not meta.get("subject"):
        m = re.search(r"^#\s+(.+)$", body, re.M)
        if m:
            meta["subject"] = m.group(1).strip()
    for key, pat in (
        ("time", r"^-\s*时间[:：]\s*(.+)$"),
        ("from", r"^-\s*来源[:：]\s*(.+)$"),
        ("to", r"^-\s*收件[:：]\s*(.+)$"),
    ):
        if not meta.get(key):
            m = re.search(pat, body, re.M)
            if m:
                meta[key] = m.group(1).strip()
    if not meta.get("time"):
        m = re.match(r"(\d{4}-\d{2}-\d{2})-(\d{2})(\d{2})", path.name)
        if m:
            meta["time"] = f"{m.group(1)} {m.group(2)}:{m.group(3)}"

    return Letter(
        file=path.name,
        folder=folder,
        sender=meta.get("from", ""),
        receiver=meta.get("to", ""),
        time=meta.get("time", ""),
        subject=meta.get("subject", ""),
        blocks=parse_blocks(body.strip()),
    )


def collect_mail(src: Path) -> tuple[list[Letter], list[Letter]]:
    pending: list[Letter] = []
    read_list: list[Letter] = []
    mail_root = src / MAIL_DIR
    if mail_root.is_dir():
        # 信箱下任意子文件夹都是待读（文件夹名 = 收件人），不写死成员名
        try:
            boxes = sorted(p for p in mail_root.iterdir() if p.is_dir())
        except OSError:
            boxes = []
        for d in boxes:
            # 兼容旧结构：信箱下若还有「已读」子文件夹，里面的信归入已读，不算待读
            bucket = read_list if d.name == READ_DIR else pending
            for p in sorted(d.glob("*.md")):
                try:
                    bucket.append(parse_letter(p, d.name))
                except OSError:
                    continue
    d = src / READ_DIR
    if d.is_dir():
        for p in sorted(d.glob("*.md")):
            try:
                read_list.append(parse_letter(p, READ_DIR))
            except OSError:
                continue
    pending.sort(key=lambda x: (x.time, x.file), reverse=True)
    read_list.sort(key=lambda x: (x.time, x.file), reverse=True)
    return pending, read_list


_LOG_ENTRY = re.compile(r"^-\s*(\d{1,2}-\d{1,2}\s+\d{1,2}:\d{2})\s*(.*)$")
_KNOWN_SPEAKERS = ("DSH", "Kai", "阿深")


def parse_logs(log_dir: Path, speakers=()) -> list[LogMonth]:
    months: list[LogMonth] = []
    if not log_dir.is_dir():
        return months
    names = _KNOWN_SPEAKERS + tuple(s for s in speakers if s)
    for p in sorted(log_dir.glob("*.md"), reverse=True):
        try:
            text = read_text(p)
        except OSError:
            continue
        heading = p.stem
        entries: list[LogEntry] = []
        cur: LogEntry | None = None
        for line in text.splitlines():
            raw = line.strip()
            if raw.startswith("# "):
                heading = raw[2:].strip()
                continue
            m = _LOG_ENTRY.match(raw)
            if m and line.lstrip().startswith("- "):
                rest = m.group(2).strip()
                who, content = "", rest
                mm = re.match(r"^([^：:]{1,24})[：:]\s*(.*)$", rest)
                if mm and mm.group(1).strip().startswith(names):
                    who = mm.group(1).strip()
                    content = mm.group(2).strip()
                cur = LogEntry(time=m.group(1), who=who, text=content)
                entries.append(cur)
            elif cur is not None and raw:
                cur.text += "<br>" + raw
        entries.reverse()  # 新的在上
        months.append(LogMonth(month=p.stem, heading=heading, entries=entries))
    return months


# --------------------------------------------------------------------------
# 总入口
# --------------------------------------------------------------------------

def load_doc(src: Path, name: str) -> tuple[bool, str]:
    """读数据目录根下的自定义文档：返回 (文件是否存在, 文本)。"""
    p = Path(src) / name
    if not p.is_file():
        return False, ""
    return True, read_text(p)


def load(src: Path) -> PublicData:
    src = Path(src)
    d = PublicData(src=src)

    board_file = src / BOARD_FILE
    if board_file.is_file():
        d.board_title, d.board_intro, d.sections = parse_board(read_text(board_file))

    reg_file = src / REGISTRY_FILE
    if reg_file.is_file():
        (
            d.registry_title,
            d.registry_intro,
            d.registry_columns,
            d.topics,
            d.registry_more,
        ) = parse_registry(read_text(reg_file))

    d.pending, d.read = collect_mail(src)
    # 日志里的发言人：已知名字 + 成员名（公告板小节标题 / 信箱文件夹 / 信件收发人）
    speakers = {s.title for s in d.sections}
    speakers.update(l.folder for l in d.pending if l.folder != READ_DIR)
    for l in (*d.pending, *d.read):
        speakers.update(x for x in (l.sender, l.receiver) if x)
    d.logs = parse_logs(src / LOG_DIR, tuple(sorted(speakers)))
    return d
