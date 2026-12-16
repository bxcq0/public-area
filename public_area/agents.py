"""Agent（协作者）及其配色。

配置存在本机 config.json：
    agents         默认名单：[ {"name": "DeepSeek Harness", "aliases": ["DSH", "阿深"], "color": "#1d4ed8"}, ... ]
    agents_by_dir  按数据目录分开存自己的名单（layout.get_agents_for / set_agents_for）

**name 写正式大名**（DeepSeek Harness / WorkBuddy）；DSH、Kai、阿深只是自称/简称，
放在 aliases（匹配词）里，这样数据里写旧名或简称也照样认得出、上对色。
数据目录里出现的「谁在管」/ 公告板小节 / 信件收发人 / 日志发言人，
按「开头那个词」去匹配 agents 的 name 或 aliases（不区分大小写），
匹配到的就用这个 agent 的颜色上色；匹配不到用默认灰。
名字、颜色、匹配词都可以在设置页里改，也可以新增/移除。
"""
from __future__ import annotations

import re

DEFAULT_AGENTS = [
    {"name": "DeepSeek Harness", "aliases": ["DSH", "阿深"], "color": "#1d4ed8"},
    {"name": "WorkBuddy", "aliases": ["Kai"], "color": "#047857"},
]

# 新增 agent 时依次挑一个没用过的颜色
PALETTE = [
    "#1d4ed8", "#047857", "#b45309", "#7c3aed", "#be123c",
    "#0e7490", "#4d7c0f", "#c2410c", "#9333ea", "#0369a1",
]

_HEX = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def normalize_color(value, fallback: str = "#475569") -> str:
    s = str(value or "").strip()
    if not _HEX.match(s):
        return fallback
    if len(s) == 4:
        s = "#" + "".join(ch * 2 for ch in s[1:])
    return s.lower()


def normalize_agents(raw) -> list[dict]:
    """清洗 agents 配置：保证 name/aliases/color 字段合法，重名去重。"""
    out: list[dict] = []
    seen: set[str] = set()
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name or name.lower() in seen:
                continue
            seen.add(name.lower())
            aliases_raw = item.get("aliases")
            aliases: list[str] = []
            if isinstance(aliases_raw, str):
                aliases_raw = re.split(r"[,，、;；\s]+", aliases_raw)
            if isinstance(aliases_raw, list):
                for a in aliases_raw:
                    a = str(a or "").strip()
                    if a and a.lower() != name.lower() and a.lower() not in {x.lower() for x in aliases}:
                        aliases.append(a)
            if not aliases:
                aliases = [name]
            # 旧配置迁移：以前默认名称写的是简称 DSH，现在正式名统一为 DeepSeek Harness
            if name.lower() == "dsh":
                name = "DeepSeek Harness"
                if not any(a.lower() == "dsh" for a in aliases):
                    aliases.insert(0, "DSH")
            out.append({"name": name, "aliases": aliases, "color": normalize_color(item.get("color"))})
    if not out:
        out = [dict(a) for a in DEFAULT_AGENTS]
    return out


def lead_token(text: str) -> str:
    """取「谁」的开头身份词：'Kai · 毕设对话' / '阿深（DSH）' / 'Kai（界面线）' → 开头那段。

    只看开头，避免括号里「阿深只排任务」这类补充说明把身份认错。
    """
    s = str(text or "").strip().strip("*").strip()
    s = re.split(r"[·（(]", s, 1)[0]
    return s.replace("*", "").strip()


def agent_index_for(text: str, agents: list[dict]) -> int:
    """开头身份词匹配 agents（name 或 aliases，不区分大小写），没有返回 -1。"""
    lead = lead_token(text).lower()
    if not lead:
        return -1
    for i, ag in enumerate(agents):
        keys = [ag.get("name", "")] + list(ag.get("aliases") or [])
        for k in keys:
            k = str(k or "").strip().lower()
            if k and lead == k:
                return i
    # 开头词包含某个 alias（如「Kai（界面线）」理论上已被 lead_token 截掉括号）
    for i, ag in enumerate(agents):
        keys = [ag.get("name", "")] + list(ag.get("aliases") or [])
        for k in keys:
            k = str(k or "").strip().lower()
            if k and k in lead:
                return i
    return -1


def free_text_agent_index(text: str, agents: list[dict]) -> int:
    """整段文字里是否出现某个 agent 的名字/别名（用于任意位置匹配）。"""
    tl = str(text or "").lower()
    if not tl:
        return -1
    # 别名长的优先，避免短词误命中
    pairs = []
    for i, ag in enumerate(agents):
        for k in [ag.get("name", "")] + list(ag.get("aliases") or []):
            k = str(k or "").strip().lower()
            if len(k) >= 2:
                pairs.append((len(k), i, k))
    pairs.sort(reverse=True)
    for _, i, k in pairs:
        if k in tl:
            return i
    return -1


def next_color(agents: list[dict]) -> str:
    used = {str(a.get("color", "")).lower() for a in agents}
    for c in PALETTE:
        if c.lower() not in used:
            return c
    return PALETTE[len(agents) % len(PALETTE)]


def next_agent_name(agents: list[dict]) -> str:
    used = {str(a.get("name", "")).lower() for a in agents}
    n = 1
    while f"agent{n}".lower() in used:
        n += 1
    return f"Agent{n}"


def is_default_agents(agents: list[dict]) -> bool:
    """当前名单是不是还没动过的出厂默认（DeepSeek Harness / WorkBuddy 两条）。"""
    cur = normalize_agents(agents)
    if len(cur) != len(DEFAULT_AGENTS):
        return False
    for a, d in zip(cur, DEFAULT_AGENTS):
        if a.get("name") != d["name"] or a.get("color") != d["color"]:
            return False
        if list(a.get("aliases") or []) != list(d["aliases"]):
            return False
    return True


def ensure_agents_for(agents: list[dict], names, fresh_defaults: bool = False) -> list[dict]:
    """保证 names 里的协作者名都在 agent 名单里；缺的按调色板补一个颜色。

    新建骨架时用：公告板小节标题、登记表徽标、图谱节点按「名字」认 agent，
    名单里没有就只能显示灰色。fresh_defaults=True 且名单还是出厂默认时，直接换成这些成员名
    （给第一次用这套软件的人：不留 DeepSeek Harness / WorkBuddy 两个用不上的默认项）。
    """
    out = [] if fresh_defaults else normalize_agents(agents)
    changed = bool(fresh_defaults)
    for raw in names or ():
        name = str(raw or "").strip()
        if not name:
            continue
        if agent_index_for(name, out) >= 0:
            continue
        out.append({"name": name, "aliases": [name], "color": next_color(out)})
        changed = True
    return normalize_agents(out) if (changed and out) else normalize_agents(agents)


def _rgb(hex_color: str) -> tuple[int, int, int]:
    s = hex_color.lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def blend(fg: str, bg: str, ratio: float) -> str:
    """把 fg 按比例混进 bg，得到同色系浅底（不依赖固定色板）。"""
    fr, fg_, fb = _rgb(fg)
    br, bg_, bb = _rgb(bg)
    ratio = max(0.0, min(1.0, ratio))
    r = int(round(br + (fr - br) * ratio))
    g = int(round(bg_ + (fg_ - bg_) * ratio))
    b = int(round(bb + (fb - bb) * ratio))
    return f"#{r:02x}{g:02x}{b:02x}"


def soft_bg(color: str, pal: dict, dark: bool) -> str:
    """徽标/节点底色：把 agent 颜色轻轻混进当前主题的面板底色。"""
    base = pal.get("panel", "#ffffff")
    return blend(color, base, 0.16 if dark else 0.11)


def node_bg(color: str, pal: dict, dark: bool) -> str:
    """关系图谱节点底色：比徽标底更实一点，深浅主题下都能明显看出是哪个 agent 的颜色。"""
    base = pal.get("panel", "#ffffff")
    return blend(color, base, 0.55 if dark else 0.30)


def text_on(color: str, dark: bool) -> str:
    """深色主题下把偏暗的 agent 颜色提亮一点，保证文字看得清。"""
    if not dark:
        return color
    r, g, b = _rgb(color)
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    if lum >= 140:
        return color
    return blend(color, "#ffffff", 0.38 if lum < 90 else 0.24)
