"""关系图谱：节点 = 登记表里的对话线（每个对话一条线），
边 = 两条线之间的联系，全部从公共区现有资料自动推导，不写任何额外文件。

节点：
- 「谁在管」里写明对话名（如 `Kai · 毕设对话`）→ 一个对话一个点；
- 只写 agent 没写对话名（如 `阿深（DSH）`）→ 归到该 agent 的主线，只算一个点
  （同一对话名重复出现的行不会重复算点，例如事务性的「公共区维护」不单独成为一个点）。

边（只认明确的依据，每条边都能点开看原文）：
1. 信箱往来：只看「来信主题 + 发信人里的线名」，正文只用于展示不参与连边，避免长信里
   顺带提到别的线就拉出一堆线。
   - 发信人带线名（如 `Kai（毕设线）`）→ 以那条线为主；信的主题里点名了别的线才连过去，
     没点名就落到收信 agent 的主线（写给 DSH 的信默认连「每日委托」）。
   - 发信人没带线名 → 主题里点名了哪条线就归哪条（点名两条就两线相连）；
     主题里没点名就按「发信 agent 主线 ↔ 收信 agent 主线」兜底。
2. 同记一处：两条线的「记录在哪」指向同一个文件/目录 → 两线相连。

线名关键词只从话题标题（括号里的说明不取）、负责人里的对话名、「记录在哪」的
目录名/文件名提取，且不拆 5 字以上的词；各线共有的词不作关键词。
"""
from __future__ import annotations

import math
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
    "主线", "协议", "文档", "代码", "硬件", "论文", "表格", "排今天的",
    "公共区", "的毕设对话", "github",
}
_GENERIC_FILES = {"readme", "tests", "test", "main", "run", "build", "dist", "spec"}


def short_title(topic: str) -> str:
    """'毕设（文档 + 代码…）' → '毕设'；'公共区界面 + GitHub（12-15 新开）' → '公共区界面 + GitHub'。"""
    return re.split(r"[（(]", str(topic or ""), 1)[0].strip() or str(topic or "").strip()


def _conv_key(t: Topic) -> str:
    """这条话题属于哪个对话：写了对话名按对话名，否则按 agent 主线归并。"""
    owner = t.owner or ""
    if "·" in owner:
        p = re.split(r"[（(]", owner.split("·", 1)[1], 1)[0].replace("*", "").strip()
        p = re.sub(r"(新对话|对话|线)$", "", p).strip()
        return "c:" + p.lower()
    return "a:" + agents_mod.lead_token(owner).lower()


def _keywords_of(t: Topic) -> set[str]:
    """一条对话线的关键词（只从标题/对话名/记录路径取，不拆长词）。"""
    ks: set[str] = set()
    main = re.split(r"[（(]", t.topic or "", 1)[0]
    for tok in re.split(r"[\s+＋/、·]+", main):
        tok = tok.strip()
        if not tok:
            continue
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", tok):
            tl = tok.lower()
            if len(tl) >= 3 and tl not in _STOP:
                ks.add(tl)
            continue
        for run in re.findall(r"[\u4e00-\u9fff]+", tok):
            if len(run) < 2 or run in _STOP:
                continue
            ks.add(run)
            if len(run) == 4:  # 求职投递 → 求职 / 投递；5 字以上不拆，避免「公共区界面」拆出「界面」
                for x in (run[:2], run[2:]):
                    if x not in _STOP:
                        ks.add(x)

    owner = t.owner or ""
    if "·" in owner:
        o = re.split(r"[（(]", owner.split("·", 1)[1], 1)[0].replace("*", "").strip()
        o = re.sub(r"(新对话|对话|线)$", "", o).strip()
        if o:
            if re.fullmatch(r"[A-Za-z][A-Za-z0-9 _-]*", o):
                if len(o) >= 3:
                    ks.add(o.lower())
            elif len(o) >= 2 and o not in _STOP:
                ks.add(o)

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
        if not stem:
            continue
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", stem):
            sl = stem.lower()
            if len(sl) >= 3 and sl not in _GENERIC_FILES:
                ks.add(sl)
        elif 2 <= len(stem) <= 8 and stem not in _STOP:
            ks.add(stem)
    return {k for k in ks if k.lower() not in ("kai", "dsh", "agent")}


def _topic_keywords(topics: list[Topic]) -> list[set[str]]:
    raw = [_keywords_of(t) for t in topics]
    df: dict[str, int] = defaultdict(int)
    for s in raw:
        for k in s:
            df[k] += 1
    return [{k for k in s if df[k] == 1} for s in raw]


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
    key: str = ""  # 稳定标识（对话名 / agent 主线），手动拖过的位置按它记住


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


def _subject_hits(text: str, kws: list[set[str]]) -> dict[int, int]:
    """主题里点到了哪几条线（命中关键词按长度平方计分）。"""
    tl = (text or "").lower()
    if not tl:
        return {}
    out: dict[int, int] = {}
    for i, ks in enumerate(kws):
        hit = {k for k in ks if k.lower() in tl}
        if hit:
            out[i] = sum(len(k) * len(k) for k in hit)
    return out


def _hint_of(text: str, kws: list[set[str]]) -> dict[int, int]:
    """发信人/收件人里带的线名（如 `Kai（毕设线）`）。"""
    return _subject_hits(text, kws)


def _main_line_of_agent(agent_idx: int, nodes: list[GNode], exclude: int | None = None) -> int | None:
    for n in nodes:
        if n.agent == agent_idx and n.id != exclude:
            return n.id
    return None


def _letter_pairs(letter: Letter, nodes: list[GNode], kws: list[set[str]], agents: list[dict]) -> list[tuple[int, int]]:
    """按规则给一封信找它连接的对话线（0 或 1 对，极少数 2 对）。"""
    if not nodes:
        return []

    def ag(text: str) -> int:
        return agents_mod.agent_index_for(text or "", agents)

    sender_ag = ag(letter.sender or "")
    recv_ag = ag(letter.receiver or "")
    if recv_ag < 0 and getattr(letter, "pending", False) and letter.folder:
        recv_ag = ag(letter.folder)

    hint = _hint_of(letter.sender or "", kws)
    origin: int | None = None
    if hint:
        origin = max(hint.items(), key=lambda kv: (kv[1], -kv[0]))[0]

    subj = _subject_hits(letter.subject or "", kws)
    pairs: list[tuple[int, int]] = []

    def add(a: int | None, b: int | None) -> None:
        if a is None or b is None or a == b:
            return
        p = (a, b) if a < b else (b, a)
        if p not in pairs:
            pairs.append(p)

    def other_agent_main(node_id: int, prefer_recv: bool) -> int | None:
        own = nodes[node_id].agent
        cands = (recv_ag, sender_ag) if prefer_recv else (sender_ag, recv_ag)
        for a in cands:
            if a >= 0 and a != own:
                return _main_line_of_agent(a, nodes, node_id)
        return None

    if origin is not None:
        # 发信人带线名：主题里点到的别的线（最多两条）
        others = sorted(
            (i for i, sc in subj.items() if i != origin and sc >= 4),
            key=lambda i: (-subj[i], i),
        )
        for o in others[:2]:
            add(origin, o)
        if not others:
            add(origin, other_agent_main(origin, prefer_recv=True))
        return pairs

    prim = sorted((i for i, sc in subj.items() if sc >= 4), key=lambda i: (-subj[i], i))
    if len(prim) >= 2:
        add(prim[0], prim[1])
    elif len(prim) == 1:
        t = prim[0]
        add(t, other_agent_main(t, prefer_recv=False))
    elif sender_ag >= 0 and recv_ag >= 0 and sender_ag != recv_ag:
        a = _main_line_of_agent(sender_ag, nodes)
        b = _main_line_of_agent(recv_ag, nodes, a)
        add(a, b)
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

    # 节点：同一对话只保留一行（同一对话名/同一 agent 主线去重）
    picked: list[Topic] = []
    seen: set[str] = set()
    for t in topics:
        k = _conv_key(t)
        if k in seen:
            continue
        seen.add(k)
        picked.append(t)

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
            key=_conv_key(t),
        )
        for i, t in enumerate(picked)
    ]
    kws = _topic_keywords(picked)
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
            recv = l.receiver or ("信箱\\" + l.folder if getattr(l, "pending", False) else "（未写收件人）")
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

    # ---- 2. 同记一处 ----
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
        def _order(it: dict):
            if it.get("kind") == "信":
                return (0, tuple(-ord(c) for c in (it.get("time") or "")))
            return (1, ())

        items_sorted = sorted(items, key=_order)
        edges.append(GEdge(a=a, b=b, items=items_sorted))
    edges.sort(key=lambda e: (-e.weight, e.a, e.b))
    return Graph(nodes=nodes, edges=edges)


def layout_positions(graph: Graph, iterations: int = 180) -> dict[int, tuple[float, float]]:
    """确定性的力导向布局，返回 0..1 归一化坐标（不依赖随机数，每次结果一样）。"""
    n = len(graph.nodes)
    if n == 0:
        return {}
    if n == 1:
        return {graph.nodes[0].id: (0.5, 0.5)}

    ids = [node.id for node in graph.nodes]
    idx = {nid: k for k, nid in enumerate(ids)}
    pos = []
    for k in range(n):
        ang = 2 * math.pi * k / n - math.pi / 2
        pos.append([0.5 + 0.34 * math.cos(ang), 0.5 + 0.34 * math.sin(ang)])
    adj = [(idx[e.a], idx[e.b], float(e.weight)) for e in graph.edges if e.a in idx and e.b in idx]
    k_const = math.sqrt(0.80 / n)
    temp = 0.14
    for _it in range(iterations):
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
            f = (d * d) / k_const * min(1.0, 0.55 + 0.22 * math.log1p(w))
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
            pos[i][1] = min(0.92, max(0.08, pos[i][1]))
        temp *= 0.975

    # 拉满画布：按实际包围盒映射到 0.14..0.86，避免全部挤在一角
    xs = [p[0] for p in pos]
    ys = [p[1] for p in pos]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)

    def norm(v: float, lo: float, hi: float) -> float:
        if hi - lo < 1e-6:
            return 0.5
        return 0.14 + (v - lo) / (hi - lo) * 0.72

    return {ids[i]: (norm(pos[i][0], x0, x1), norm(pos[i][1], y0, y1)) for i in range(n)}
