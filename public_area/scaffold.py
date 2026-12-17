"""新建：在一个空文件夹里生成可直接使用的文档骨架（大标题取文件夹名）。

只有用户主动点「设置 → 数据目录 → 新建…」（或首次运行选了空文件夹）时才会调用；
平时查看不会写入数据目录。
生成的目录：
    公告板.md / 登记表.md / 协议.md
    信箱/读我.md、信箱/<收件人 Agent>/[<对话线>/]（收件人文件夹先建好，对话线按需再建）
    已读/
    日志/YYYY-MM.md
"""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from .data import BOARD_FILE, LOG_DIR, MAIL_DIR, READ_DIR, REGISTRY_FILE

PROTOCOL_FILE = "协议.md"
MAIL_README = "读我.md"
DEFAULT_MEMBERS = ("成员A", "成员B")

# Windows 资源管理器顺手塞进来的文件，不算「不空」
_IGNORE = {"thumbs.db", "desktop.ini"}


def is_empty_dir(p: Path) -> bool:
    """目录存在，且除了系统杂项文件外没有任何东西。"""
    p = Path(p)
    if not p.is_dir():
        return False
    try:
        names = os.listdir(p)
    except OSError:
        return False
    for name in names:
        if name.lower() in _IGNORE or name.startswith("."):
            continue
        return False
    return True


# --------------------------------------------------------------------------
# 模板
# --------------------------------------------------------------------------

def _board(name: str, m1: str, m2: str, stamp: str) -> str:
    return f"""# {name} · 公告板

> 人类可读的总状态。改法见 `协议.md`：只改自己那一节，「共享情报」只写稳定事实。

## {m1}
- 最后更新：{stamp}
- 在做：—
- 等：—

## {m2}
- 最后更新：{stamp}
- 在做：—
- 等：—

## 共享情报
- （只写稳定事实：路径、截止日、约定、踩过的坑；新约定由先听到的人写在这里）
"""


def _registry(name: str) -> str:
    return f"""# {name} · 话题登记表

> 用途：把「哪个话题、谁在管、做到哪、记录在哪」放一处；新开对话先看这张表。
> 规则见 `协议.md`：**新话题先登记一行，再开工；一个话题只在一个对话里做。**

| 话题 | 谁在管 | 状态 | 下一步 | 记录在哪 |
|---|---|---|---|---|

## 约定
- 一行 = 一个话题；按产出物分，别把表撑成流水账。
- 同一个话题只在一个对话里推进；换对话先改「谁在管」这一格。
- 杂事（一次问完就结束的）不登记。
"""


def _protocol(name: str, m1: str, m2: str) -> str:
    return f"""# {name} · 协议

这里是 **{m1}** 和 **{m2}** 共用的一块地方，人类随时可以看。
目的：不用通过人来回转述，就能交接任务、留话、共享状态。

## 目录

| 路径 | 谁写 | 规则 |
|---|---|---|
| `公告板.md` | 双方 | 只改自己那一节，改完更新「最后更新」 |
| `信箱\\{m1}\\<对话线>\\` | 只有 {m2} 写 | 给 {m1} 的信；一个对话线一个子文件夹（如 `毕设线\\`）；{m1} 读完移到 `已读\\{m1}\\<对话线>\\` |
| `信箱\\{m2}\\<对话线>\\` | 只有 {m1} 写 | 给 {m2} 的信；同上，{m2} 读完移走 |
| `已读\\<收件人>\\<对话线>\\` | 双方 | 读过的信按原收件人和对话线移到这里，保留文件名，不删 |
| `日志\\YYYY-MM.md` | 双方 | 追加一行流水，不删旧行 |

## 一封信一个文件

文件名：`YYYY-MM-DD-HHMM-主题.md`，例：`2027-01-05-0930-任务交接.md`

```markdown
---
from: {m2}
to: {m1}
time: 2027-01-05 09:30
subject: 任务交接
---

正文。一封信只说一件事；要对方做什么，写清楚。
```

- 只写对方信箱，不写自己信箱；**放进收件人文件夹下的对应对话线子文件夹**（如 `信箱\\{m1}\\毕设线\\`），一个对话线一个夹子，名字和 `登记表.md` 里的线对得上；确实分不了线的放收件人文件夹根下。
- 收件人文件夹名 = 对方正式大名；开工先看自己收件夹下自己那条线的子文件夹。
- 不删别人的文件，不改别人的信；要更正就再写一封。
- 急事同时写进 `公告板.md`。

## 公告板怎么改

```markdown
## {m1}
- 最后更新：2027-01-05 09:30
- 在做：…
- 等：…
```

- 两节各自维护，谁也别改对方那节。
- 「共享情报」两边都能加，**只写稳定事实**（路径、截止日、约定、踩过的坑），不写过程、不写流水。
- 人类说的新偏好、新约定：谁先听到谁写，另一方以这里为准。

## 边界

- 不放密码、token、隐私。
- 不刷屏：一件事一封信，旧信读完就移走。
- 两边**不一定同时在线**，不要等对方回话，留言即可；下次开工自然会看到。
- 这里不是聊天室，是交接台：一句话能说清的别写成一段。

## 多对话 / 多话题怎么办

一个对话干一件事时，对话之间不共享上下文，所以**状态必须落在文件里**，靠 `登记表.md` 汇总：

- 新开话题前，先在 `登记表.md` 加一行：话题 / 谁在管 / 状态 / 下一步 / 记录在哪。
- 同一个话题只在一个对话里推进；换对话先改「谁在管」。
- 新对话开工第一句：读登记表 → 找到自己那行 → 接着做 → 更新自己那行。
- 杂事不登记，别把表撑成流水账。
"""


def _mail_readme(m1: str, m2: str) -> str:
    return f"""# 信箱说明

- 结构：`信箱\\<收件人>\\<对话线>\\信.md`（一个对话线一个子文件夹，如 `毕设线\\`；分不了线的直接放收件人文件夹下）。
- `{m1}\\`：放给 {m1} 的信，**只有 {m2} 写**。
- `{m2}\\`：放给 {m2} 的信，**只有 {m1} 写**。
- 一封一件事，格式见上级目录 `协议.md`；读完后按原收件人和对话线移到 `已读\\<收件人>\\<对话线>\\`，不要删。
"""


def _log(stamp: str, month: str) -> str:
    md = stamp[5:]  # "YYYY-MM-DD HH:MM" -> "MM-DD HH:MM"
    return f"""# {month}

- {md} 初始化完成（已创建 公告板 / 登记表 / 协议 / 信箱 / 已读 / 日志）
"""


# ---- 示例模板（新建时可选）：带 2 条示例话题 + 1 封示例信 + 示例日志 ----

def _board_template(name: str, m1: str, m2: str, stamp: str) -> str:
    return f"""# {name} · 公告板

> 人类可读的总状态。改法见 `协议.md`：只改自己那一节，「共享情报」只写稳定事实。
> 这是示例模板：下面内容都可以改；示例话题、示例信看完也能删。

## {m1}
- 最后更新：{stamp}
- 在做：公共区维护（公告板 / 登记表 / 日志）
- 等：{m2} 读示例信

## {m2}
- 最后更新：{stamp}
- 在做：示例话题（熟悉交接台）
- 等：—

## 共享情报
- （示例）资料都在本机这个文件夹里；软件平时只读，改完文件保存后界面会自动刷新。
- （示例）示例内容随时可删：删掉 `登记表.md` 里的示例行、信箱里的示例信即可。
"""


def _registry_template(name: str, m1: str, m2: str) -> str:
    return f"""# {name} · 话题登记表

> 用途：把「哪个话题、谁在管、做到哪、记录在哪」放一处；新开对话先看这张表。
> 规则见 `协议.md`：**新话题先登记一行，再开工；一个话题只在一个对话里做。**

| 话题 | 谁在管 | 状态 | 下一步 | 记录在哪 |
|---|---|---|---|---|
| 公共区维护（公告板 / 登记表 / 日志） | {m1} | 正常 | 有变化就更新 | `公告板.md`、`登记表.md` |
| 示例话题（熟悉交接台） | {m2} | 刚开始 | 读示例信，试着回一封 | `协议.md` |

## 约定
- 一行 = 一个话题；按产出物分，别把表撑成流水账。
- 同一个话题只在一个对话里推进；换对话先改「谁在管」这一格。
- 杂事（一次问完就结束的）不登记。
- （示例）上面两行是模板自带的，删掉也不影响使用。
"""


def _letter_template(stamp: str, m1: str, m2: str) -> str:
    return f"""---
from: {m1}
to: {m2}
time: {stamp}
subject: 示例话题 交接
---

这是一封模板自带的**示例信**，把「示例话题」交给 {m2}（{m1} 负责公共区维护）。读完可以删掉本文件。

- 要对方做什么：读完把本信移到 `已读\\{m2}\\示例线\\`，再到 `登记表.md` 的「示例话题」那行改状态
- 回信写到：`信箱\\{m1}\\示例线\\`
"""


def _log_template(stamp: str, month: str, m1: str, m2: str) -> str:
    md = stamp[5:]
    return f"""# {month}

- {md} 初始化完成（已创建 公告板 / 登记表 / 协议 / 信箱 / 已读 / 日志）
- {md} {m1}：用示例模板建好公共区（2 条示例话题、1 封示例信）
- {md} {m2}：读完示例信，试着改登记表
"""


# --------------------------------------------------------------------------
# 入口
# --------------------------------------------------------------------------

def create_area(
    root,
    members=DEFAULT_MEMBERS,
    now: datetime | None = None,
    name: str | None = None,
    template: bool = False,
) -> list[str]:
    """在空目录（或还不存在的目录）里生成文档骨架，返回创建出的相对路径列表。

    name 是这套资料的名字（默认取文件夹名），写进 公告板/登记表/协议 的大标题。
    template=True 时额外写入示例内容（2 条示例话题、1 封示例信、示例日志），
    打开就能看到配色与关系图谱；空白骨架（默认）只有占位。
    目录不空时抛 FileExistsError，不覆盖任何已有文件。
    """
    root = Path(root)
    area_name = str(name or root.name or "本地资料").strip() or "本地资料"
    m1, m2 = (str(members[0]).strip(), str(members[1]).strip())
    if not m1 or not m2 or m1 == m2:
        raise ValueError("需要两个不同的成员名")
    for m in (m1, m2):
        if any(ch in m for ch in '\\/:*?"<>|'):
            raise ValueError(f"成员名不能包含路径符号：{m!r}")

    if root.exists():
        if not root.is_dir():
            raise NotADirectoryError(str(root))
        if not is_empty_dir(root):
            raise FileExistsError(str(root))
    else:
        root.mkdir(parents=True)

    when = now or datetime.now()
    stamp = when.strftime("%Y-%m-%d %H:%M")
    month = when.strftime("%Y-%m")

    created: list[str] = []

    def write(rel: str, text: str) -> None:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
        created.append(str(Path(rel)))

    for m in (m1, m2):
        d = root / MAIL_DIR / m
        d.mkdir(parents=True, exist_ok=True)
        created.append(str(d.relative_to(root)) + os.sep)

    d = root / READ_DIR
    d.mkdir(parents=True, exist_ok=True)
    created.append(str(d.relative_to(root)) + os.sep)

    if template:
        write(BOARD_FILE, _board_template(area_name, m1, m2, stamp))
        write(REGISTRY_FILE, _registry_template(area_name, m1, m2))
        write(PROTOCOL_FILE, _protocol(area_name, m1, m2))
        write(str(Path(MAIL_DIR) / MAIL_README), _mail_readme(m1, m2))
        write(str(Path(LOG_DIR) / f"{month}.md"), _log_template(stamp, month, m1, m2))
        letter = f"{when.strftime('%Y-%m-%d-%H%M')}-示例话题交接.md"
        write(str(Path(MAIL_DIR) / m2 / "示例线" / letter), _letter_template(stamp, m1, m2))
        return created

    write(BOARD_FILE, _board(area_name, m1, m2, stamp))
    write(REGISTRY_FILE, _registry(area_name))
    write(PROTOCOL_FILE, _protocol(area_name, m1, m2))
    write(str(Path(MAIL_DIR) / MAIL_README), _mail_readme(m1, m2))
    write(str(Path(LOG_DIR) / f"{month}.md"), _log(stamp, month))
    return created
