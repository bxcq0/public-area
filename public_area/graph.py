"""关系图谱：节点 = 登记表里的每条对话线（毕设线、实习线、界面线…），
边 = 两条线之间的联系，全部从公共区现有资料自动推导，不写任何额外文件。

自动推导规则（每条边都带「依据」原文，点开线能看到）：
1. 信箱往来：来信/去信里提到的对话线。
   - 发信人带线名（如 `Kai（界面对话）`）→ 以那条线为主，连到信里提到的别的线；
     信里没提到别的线时，连到收件 agent 的第一条线（例如写给阿深默认落到「每日委托」）。
   - 发信人没带线名时，按信的主题 + 正文里命中的线名判断：命中两条就两线相连，
     只命中一条就连到对方 agent 的第一条线。
2. 登记表互提：某条线的「状态 / 下一步」里写到了别的线的名字（如每日委托里排到
   界面 / Linux / 投递）→ 两线相连。
3. 同记一处：「记录在哪」指向同一个文件/目录 → 两线相连。

线名关键词从每条话题的标题（含括号说明）、负责人里的对话名、「记录在哪」里的
文件名自动提取，并在各条线之间去重（两条线都有的通用词不作关键词）。
"""
from __future__ import annotations

import os
import re
from collections import defaultdict
from dataclasses import dataclass, field

from . import agents as agents_mod
from .data import Letter, Topic
from .markdown import inline_tokens

_STOP = {
    "公共", "学习", "学习线", "新开", "全归", "对话", "测试", "新增", "校正",
    "主人", "每天", "今日", "不是", "实习对话", "新对话", "只记", "重置",
    "本身", "一起", "可以", "什么", "怎么", "这个", "那个",
    "主线", "协议",
}
_JUNK = re.compile(r"^\d|^2026|^kai$|^dsh$|^agent", re.I)


def short_title(topic: str) -> str:
    """'毕设（文档 + 代码…）' → '毕设'；'公共区界面 + GitHub（12-15 新开）' → '公共区界面 + GitHub'。"""
    return re.split(r"[（(]", str(topic or ""), 1)[0].strip() or str(topic or "").strip()


def _add_cjk(ks: set[str], run: str, split: bool = True) -> None:
    if len(run) < 2:
        return
    ks.add(run)
    if split and len(run) == 4:
        ks |= {run[:2], run[2:]}
    elif split and len(run) >= 5:
        ks |= {run[:2], run[-2:]}


def _topic_keywords(topics: list[Topic]) -> list[set[str]]:
    """从话题的标题 / 括号说明 / 负责人对话名 / 记录路径里提取关键词，并去掉多条线共有的词。"""
    raw_sets: list[set[str]] = []
    for t in topics:
        ks: set[str] = set()
        cell = t.topic or ""
        main = re.split(r"[（(]", cell, 1)[0]
        for tok in re.split(r"[\s+＋/、·]+", main):
            tok = tok.strip()
            if not tok:
                continue
            if re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", tok):
                if len(tok) >= 3:
                    ks.add(tok.lower())
            else:
                for run in re.findall(r"[\u4e00-\u9fff]+", tok):
                    _add_cjk(ks, run)
        # 括号里的说明（如「文档 + 代码 + 硬件」「协议/表格本身」）
        par = cell[len(main):]
        for tok in re.split(r"[\s+＋/、·,，；;（）()：:]+", par):
            tok = tok.strip()
            if len(tok) < 2 or re.fullmatch(r"[A-Za-z0-9_\-.]+", tok):
                continue
            for run in re.findall(r"[\u4e00-\u9fff]+", tok):
                if 2 <= len(run) <= 7:
                    _add_cjk(ks, run, split=False)
        # 负责人里的对话名：'Kai · 毕设对话' → 毕设；'Kai · 界面新对话' → 界面
        owner = t.owner or ""
        if "·" in owner:
            o = re.split(r"[（(]", owner.split("·", 1)[1], 1)[0].replace("*", "").strip()
            o = re.sub(r"(新对话|对话|线)$", "", o).strip()
            if o:
                if re.fullmatch(r"[A-Za-z][A-Za-z0-9 _-]*", o) and len(o) >= 3:
                    ks.add(o.lower())
                elif len(o) >= 2:
                    _add_cjk(ks, o, split=False)
        # 记录在哪：Markdown 文件名 / 目录名
        for m in re.findall(r"`([^`]+)`", t.where or ""):
            s = m.strip().replace("\\", "/").strip("/")
            if not s:
                continue
            name = s.split("/")[-1]
            if name.lower().endswith(".md"):
                stem = name[:-3]
            elif "." not in name:
                stem = name
            else:
                continue
            if re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", stem):
                if len(stem) >= 3:
                    ks.add(stem.lower())
            elif len(stem) <= 12:
                ks.add(stem)
        raw_sets.append({k for k in ks if k not in _STOP and not _JUNK.search(k)})

    df: dict[str, int] = defaultdict(int)
    for s in raw_sets:
        for k in s:
            df[k] += 1
    return [{k for k in s if df[k] == 1} for s in raw_sets]


def plain_inline(text: str) -> str:
    """去掉行内 Markdown 记号（**加粗** / `代码` / 链接），只留可读文字。"""
    return "".join(seg for seg, _tags in inline_tokens(str(text or "")))


def blocks_text(blocks: list[dict]) -> str:
    """把一封信/一段文档的 blocks 还原成纯文本（给详情面板看）。"""
    out: list[str] = []
    for b in blocks:
        k = b.get("type")
        if k in ("h", "p", "quote", "code"):
            out.append(plain_inline(str(b.get("text", ""))))
        elif k in ("ul", "ol"):
            for it in b.get("items", []):
                out.append("• " + plain_inline(str(it)))
        elif k == "table":
            rows = [b.get("header", [])] + list(b.get("rows", []))
            for row in rows:
                out.append(" | ".join(plain_inline(str(c)) for c in row))
        out.append("")
    return "\n".join(out).strip()


@dataclass
class GNode:
    id: int
    title: str
    topic: str
    owner: str
    status: str
    next: str
    where: str
    agent: int  # agents 里的下标，-1 = 没匹配到


@dataclass
class GEdge:
    a: int
    b: int
    items: list[dict] = field(default_factory=list)

    @property
    def weight(self) -> int:
        return len(self.items)

    def has(self, nid: int) -> bool:
        return nid == self.a or nid == self.b

    def other(self, nid: int) -> int:
        return self.b if nid == self.a else self.a


@dataclass
class Graph:
    nodes: list[GNode] = field(default_factory=list)
    edges: list[GEdge] = field(default_factory=list)

    def edge(self, a: int, b: int) -> GEdge | None:
        lo, hi = (a, b) if a <= b else (b, a)
        for e in self.edges:
            if e.a == lo and e.b == hi:
                return e
        return None

    def neighbors(self, nid: int) -> list[tuple[int, GEdge]]:
        out = [(e.other(nid), e) for e in self.edges if e.has(nid)]
        out.sort(key=lambda x: (-x[1].weight, x[0]))
        return out

    def degree(self, nid: int) -> int:
        return sum(1 for e in self.edges if e.has(nid))


def _score(text: str, kws: list[set[str]], weight: int = 1) -> dict[int, int]:
    tl = (text or "").lower()
    if not tl:
        return {}
    out: dict[int, int] = {}
    for i, ks in enumerate(kws):
        s = 0
        for k in ks:
            c = tl.count(k.lower())
            if c:
                s += len(k) * len(k) * min(c, 3) * weight
        if s:
            out[i] = s
    return out


def _first_topic_of_agent(agent_idx: int, nodes: list[GNode], exclude: int) -> int | None:
    for n in nodes:
        if n.agent == agent_idx and n.id != exclude:
            return n.id
    return None


def _letter_pairs(letter: Letter, nodes: list[GNode], kws: list[set[str]], agents: list[dict]) -> list[tuple[int, int]]:
    """按规则给一封信找它连接的对话线（0、1 或最多几对）。"""
    if not nodes:
        return []
    sender_text = letter.sender or ""
    recv_text = letter.receiver or ""
    body = blocks_text(letter.blocks)

    subj = _score(letter.subject or "", kws, 4)
    bodysc = _score(body, kws, 1)
    tot: dict[int, int] = {}
    for d in (subj, bodysc):
        for i, s in d.items():
            tot[i] = tot.get(i, 0) + s
    ranked = sorted(tot.items(), key=lambda kv: (-kv[1], kv[0]))
    top = ranked[0][1] if ranked else 0

    hint = _score(sender_text, kws, 1)
    origin: int | None = None
    if hint:
        origin = sorted(hint.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]

    sender_agent = agents_mod.agent_index_for(sender_text, agents)
    recv_agent = agents_mod.agent_index_for(recv_text, agents)
    if recv_agent < 0 and letter.folder and letter.folder != "已读":
        recv_agent = agents_mod.agent_index_for(letter.folder, agents)

    pairs: list[tuple[int, int]] = []

    def other_agent_for(node_id: int) -> int | None:
        own = nodes[node_id].agent
        cands = []
        for ag in (sender_agent, recv_agent):
            if ag >= 0 and ag != own and ag not in cands:
                cands.append(ag)
        if not cands:
            return None
        cands.sort()
        return cands[0]

    def add(a: int, b: int) -> None:
        if a == b or a < 0 or b < 0:
            return
        lo, hi = (a, b) if a < b else (b, a)
        if (lo, hi) not in pairs:
            pairs.append((lo, hi))

    if origin is not None:
        others = [i for i, sc in ranked if i != origin and sc >= max(4, int(0.15 * top))]
        if others:
            for o in others[:2]:
                add(origin, o)
        else:
            oa = other_agent_for(origin)
            if oa is not None:
                t = _first_topic_of_agent(oa, nodes, origin)
                if t is not None:
                    add(origin, t)
        return pairs

    prim = [i for i, sc in ranked if sc >= max(4, 0.5 * top)]
    if len(prim) >= 2:
        for o in prim[1:3]:
            add(prim[0], o)
    elif len(prim) == 1:
        t = prim[0]
        oa = other_agent_for(t)
        if oa is not None:
            d = _first_topic_of_agent(oa, nodes, t)
            if d is not None:
                add(t, d)
    return pairs


_PATH_RE = re.compile(r"`([^`]+)`")


def _paths(where: str) -> set[str]:
    out: set[str] = set()
    for m in _PATH_RE.findall(where or ""):
        s = m.strip().replace("\\", "/").strip("/")
        if "/" in s or s.lower().endswith(".md"):
            out.add(os.path.normcase(s))
    return out


def build_graph(d, agents: list[dict]) -> Graph:
    """从 PublicData + agents 配置构造图谱。"""
    topics = list(getattr(d, "topics", []) or [])
    agents = agents_mod.normalize_agents(agents)

    nodes = [
        GNode(
            id=i,
            title=short_title(t.topic),
            topic=t.topic,
            owner=t.owner,
            status=t.status,
            next=t.next,
            where=t.where,
            agent=agents_mod.agent_index_for(t.owner, agents),
        )
        for i, t in enumerate(topics)
    ]
    kws = _topic_keywords(topics)
    ev: dict[tuple[int, int], list[dict]] = defaultdict(list)

    def push(a: int, b: int, item: dict) -> None:
        if a == b or a < 0 or b < 0:
            return
        lo, hi = (a, b) if a < b else (b, a)
        ev[(lo, hi)].append(item)

    # ---- 1. 信箱 ----
    letters = sorted(
        list(getattr(d, "pending", []) or []) + list(getattr(d, "read", []) or []),
        key=lambda l: (l.time or "", l.file or ""),
        reverse=True,
    )
    for l in letters:
        for a, b in _letter_pairs(l, nodes, kws, agents):
            sender = l.sender or "（未署名）"
            recv = l.receiver or ("信箱\\" + l.folder if l.pending else "（未写收件人）")
            push(
                a,
                b,
                {
                    "kind": "信",
                    "title": l.subject or "（无主题）",
                    "time": l.time or "",
                    "meta": f"{sender} → {recv}",
                    "body": blocks_text(l.blocks) or "（正文为空）",
                },
            )

    # ---- 2. 登记表互提 ----
    for i, n in enumerate(nodes):
        own = n.status + "\n" + n.next
        ownl = own.lower()
        mentioned: dict[int, list[str]] = defaultdict(list)
        for j, ks in enumerate(kws):
            if j == i:
                continue
            for k in ks:
                if len(k) >= 2 and k.lower() in ownl:
                    mentioned[j].append(k)
        for j, hits in mentioned.items():
            hits = sorted(set(hits), key=len, reverse=True)
            push(
                i,
                j,
                {
                    "kind": "登记表",
                    "title": f"「{nodes[i].title}」的登记里提到「{'、'.join(hits[:3])}」",
                    "time": "",
                    "meta": f"登记表 · {nodes[i].title} ↔ {nodes[j].title}",
                    "body": f"【状态】{n.status}\n\n【下一步】{n.next}",
                },
            )

    # ---- 3. 同记一处 ----
    paths = [_paths(n.where) for n in nodes]
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            common = sorted(paths[i] & paths[j])
            if common:
                push(
                    i,
                    j,
                    {
                        "kind": "同记",
                        "title": "记录都写在：" + "、".join(common[:3]),
                        "time": "",
                        "meta": "记录在哪 · 同一处",
                        "body": f"【{nodes[i].title}】{nodes[i].where}\n\n【{nodes[j].title}】{nodes[j].where}",
                    },
                )

    edges: list[GEdge] = []
    for (a, b), items in sorted(ev.items()):
        # 信新的在前，其余按加入顺序
        def _order(it: dict):
            if it.get("kind") == "信":
                return (0, tuple(-ord(c) for c in (it.get("time") or "")))
            return (1, ())

        items_sorted = sorted(items, key=_order)
        edges.append(GEdge(a=a, b=b, items=items_sorted))
    # 权重高的边排前面，布局/命中用
    edges.sort(key=lambda e: (-e.weight, e.a, e.b))
    return Graph(nodes=nodes, edges=edges)


def layout_positions(graph: Graph, iterations: int = 160) -> dict[int, tuple[float, float]]:
    """确定性的力导向布局，返回 0..1 归一化坐标（不依赖随机数，每次结果一样）。"""
    n = len(graph.nodes)
    if n == 0:
        return {}
    if n == 1:
        return {graph.nodes[0].id: (0.5, 0.5)}
    import math

    ids = [node.id for node in graph.nodes]
    idx = {nid: k for k, nid in enumerate(ids)}
    pos = []
    for k in range(n):
        ang = 2 * math.pi * k / n - math.pi / 2
        pos.append([0.5 + 0.32 * math.cos(ang), 0.5 + 0.32 * math.sin(ang)])
    adj = [(idx[e.a], idx[e.b], float(e.weight)) for e in graph.edges if e.a in idx and e.b in idx]
    k_const = math.sqrt(0.72 / n)
    temp = 0.12
    for it in range(iterations):
        disp = [[0.0, 0.0] for _ in range(n)]
        for i in range(n):
            for j in range(i + 1, n):
                dx = pos[i][0] - pos[j][0]
                dy = pos[i][1] - pos[j][1]
                d2 = dx * dx + dy * dy
                if d2 < 1e-6:
                    dx, dy, d2 = 0.01 * (i + 1), 0.01, 1e-4
                d = math.sqrt(d2)
                f = (k_const * k_const) / d
                ux, uy = dx / d, dy / d
                disp[i][0] += ux * f
                disp[i][1] += uy * f
                disp[j][0] -= ux * f
                disp[j][1] -= uy * f
        for a, b, w in adj:
            dx = pos[a][0] - pos[b][0]
            dy = pos[a][1] - pos[b][1]
            d = math.sqrt(dx * dx + dy * dy) or 1e-4
            f = (d * d) / k_const * min(1.0, 0.6 + 0.25 * math.log1p(w))
            ux, uy = dx / d, dy / d
            disp[a][0] -= ux * f
            disp[a][1] -= uy * f
            disp[b][0] += ux * f
            disp[b][1] += uy * f
        for i in range(n):
            dx, dy = disp[i]
            d = math.sqrt(dx * dx + dy * dy) or 1e-4
            step = min(d, temp)
            pos[i][0] += dx / d * step
            pos[i][1] += dy / d * step
            pos[i][0] = min(0.92, max(0.08, pos[i][0]))
            pos[i][1] = min(0.90, max(0.10, pos[i][1]))
        temp *= 0.975
    return {ids[i]: (pos[i][0], pos[i][1]) for i in range(n)}
