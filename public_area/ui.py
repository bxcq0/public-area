"""Tkinter 界面：左侧目录树（真实文件夹/文件）+ 只读文档卡片 + 设置页 + 自动监听刷新。

平时只读：不改数据目录、不发网络请求；写入只有两处明确的用户动作：
  「新建…」在空文件夹里生成骨架（scaffold.py）；
  右键「新建文档…」在指定文件夹下新建一个空 .md。
本机配置（展开状态 / agent 配色 / 图谱位置）写在用户目录（config.py / layout.py）。
"""
from __future__ import annotations

import math
import os
import re
import subprocess
import sys
import time
import traceback
import webbrowser
from pathlib import Path

import tkinter as tk
from tkinter import colorchooser, filedialog, font as tkfont, messagebox, simpledialog, ttk

from . import __version__
from . import agents as agents_mod
from . import config, data, graph as graph_mod, icon as icon_mod, layout, scaffold, search as search_mod, theme, tree
from .data import PublicData
from .markdown import inline_tokens, parse_blocks, strip_frontmatter

VIEW_INFO = {
    "board": ("公告板", "谁在做什么、在等什么 —— 人类可读的总状态"),
    "registry": ("登记表", "每个话题：谁在管、做到哪、下一步、记录在哪"),
    "mail": ("信箱", "待读的交接信；读完按原收件人和对话线移到 已读\\ 存档"),
    "mailbox": ("信箱", "该收件人的待读信"),
    "lane": ("信箱", "该对话线的待读信"),
    "read": ("已读", "读过的信存档，保留原文件名、不删"),
    "readbox": ("已读", "该收件人的已读存档"),
    "readlane": ("已读", "该对话线的已读存档"),
    "logs": ("日志", "每天做的事留一行流水，新的在上"),
    "logmonth": ("日志", "该月流水，新的在上"),
    "folder": ("文件夹", ""),
    "doc": ("文档", "Markdown 文档"),
    "graph": ("关系图谱", "点 = 对话线，线 = 联系；点节点看它负责什么，点线看两段对话之间聊了什么"),
}
POLL_MS = 1500


def find_matches(text: str, needle: str) -> list[tuple[int, int]]:
    """文档内查找：忽略大小写、不重叠地找全部命中，返回字符偏移区间 [(start, end), ...]。"""
    if not text or not needle:
        return []
    return [(m.start(), m.end()) for m in re.finditer(re.escape(needle), text, re.IGNORECASE)]


# --------------------------------------------------------------------------
# 小部件
# --------------------------------------------------------------------------

class NavRow:
    """侧栏目录树的一行：文件夹（点箭头展开/收起，点名字看聚合视图）或文件（点名字看内容）。

    v1.3.1 起不是独立控件，而是画在侧栏 Canvas 上的几个图形项：展开 已读 这类
    几十封信的文件夹时整栏重画只要十几毫秒，不再逐行建控件卡顿、闪白。
    """

    __slots__ = ("rel", "node", "depth", "expanded", "active", "hover", "count", "y0", "y1", "arrow_x0", "arrow_x1", "items")

    def __init__(self, node, depth: int, expanded: bool):
        self.rel = node.rel
        self.node = node
        self.depth = depth
        self.expanded = expanded
        self.active = False
        self.hover = False
        self.count = ""
        self.y0 = 0
        self.y1 = 0
        self.arrow_x0 = 0
        self.arrow_x1 = 0
        self.items: dict = {}


class FlatButton(tk.Label):
    """扁平按钮（带 hover），样式由 style() 统一给。"""

    def __init__(self, master, text: str, command, fonts: dict, **kw):
        super().__init__(
            master,
            text=text,
            cursor="hand2",
            padx=kw.get("padx", 12),
            pady=kw.get("pady", 5),
            anchor=kw.get("anchor", "center"),
            font=fonts["sub_bold"],
        )
        self.command = command
        self.hover = False
        self._st = None
        self.bind("<Button-1>", lambda e: self.command())
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)

    def _enter(self, _e):
        self.hover = True
        self._paint()

    def _leave(self, _e):
        self.hover = False
        self._paint()

    def style(self, bg: str, fg: str, hover: str, border: str):
        self._st = (bg, fg, hover, border)
        self._paint()

    def _paint(self):
        if not self._st:
            return
        bg, fg, hover, border = self._st
        self.config(
            bg=hover if self.hover else bg,
            fg=fg,
            highlightthickness=1,
            highlightbackground=border,
            highlightcolor=border,
            bd=0,
        )


class Doc:
    """往 Text 里写内容的小助手：负责把行内标记换成 tag。"""

    def __init__(self, app, text):
        self.app = app
        self.t = text

    def ins(self, s: str, *tags):
        self.t.insert("end", s, tuple(t for t in tags if t))

    def nl(self):
        self.t.insert("end", "\n")

    def inline(self, text: str, base=(), bold: str = "bold"):
        for seg, tags in inline_tokens(text or ""):
            tg = list(base)
            if "bold" in tags:
                tg.append(bold)
            if "code" in tags:
                tg.append("code")
            link = next((x for x in tags if isinstance(x, tuple)), None)
            if link is not None:
                tg.append("link")
                tg.append(self.app.bind_link(link[1]))
            self.t.insert("end", seg, tuple(tg))

    def blocks(self, blocks, indent: bool = False):
        suff = "_in" if indent else ""
        for b in blocks:
            kind = b["type"]
            if kind == "h":
                lvl = b["level"]
                self.inline(b["text"], (f"h{lvl}{suff}",), bold=f"bold_h{lvl}")
                self.nl()
            elif kind == "p":
                self.inline(b["text"], (f"para{suff}",))
                self.nl()
            elif kind == "ul":
                for it in b["items"]:
                    self.ins("•  ", f"bullet_mark{suff}")
                    self.inline(it, (f"bullet{suff}",))
                    self.nl()
            elif kind == "ol":
                for i, it in enumerate(b["items"], 1):
                    self.ins(f"{i}.  ", f"bullet_mark{suff}")
                    self.inline(it, (f"bullet{suff}",))
                    self.nl()
            elif kind == "quote":
                self.ins("▎ ", f"quote_mark{suff}")
                self.inline(b["text"], (f"quote{suff}",))
                self.nl()
            elif kind == "code":
                for line in b["text"].split("\n"):
                    self.ins(line if line else " ", f"codeblock{suff}")
                    self.nl()
            elif kind == "table":
                self.inline("  ·  ".join(b["header"]), (f"para{suff}",), bold="bold")
                self.nl()
                for row in b["rows"]:
                    self.inline("  ·  ".join(row), (f"para{suff}",))
                    self.nl()


# --------------------------------------------------------------------------
# 主窗口
# --------------------------------------------------------------------------

class App:
    def __init__(self, root: tk.Tk, args):
        self.root = root
        self.args = args
        self.cfg = config.load_config()
        self.cfg["agents"] = agents_mod.normalize_agents(self.cfg.get("agents"))
        self.theme_mode = self.cfg.get("theme", "auto")
        if self.theme_mode not in theme.THEME_MODES:
            self.theme_mode = "auto"
        self.accent = theme.normalize_accent(self.cfg.get("accent"))
        self.zoom = config.normalize_zoom(self.cfg.get("font_zoom", 1.0))
        self.graph_enabled = bool(self.cfg.get("graph_enabled", False))
        self.pal = theme.palette(self.theme_mode, self.accent)

        self.dpi = max(1.0, root.winfo_fpixels("1i") / 96.0)
        self.fonts = self._make_fonts()
        self._icon_img = icon_mod.apply(root)

        # 先确定数据目录，再读它自己的 agent 名单（不同数据目录互不串名单）
        arg_dir = getattr(args, "data_dir", None)
        self.missing_dir: Path | None = None   # 记过 / 传入、但目录已找不到的路径
        if arg_dir:
            self.data_dir: Path | None = Path(arg_dir)
        elif self.cfg.get("data_dir"):
            saved = Path(self.cfg["data_dir"])
            if saved.is_dir():
                self.data_dir = saved
            else:
                # 上次用的数据目录不见了（移动/删除/盘没连上）：先记着，给提示页
                self.data_dir = None
                self.missing_dir = saved
        else:
            self.data_dir = None
        self.agents: list[dict] = layout.get_agents_for(self.cfg, self.data_dir)

        self.data: PublicData | None = None
        self.error: str | None = None
        self.sig: tuple | None = None
        self.sync_kind = "idle"          # ok / err / idle
        self.current = ""
        self.tree: list = []
        self.expanded: set[str] = set()
        self.nav_n = 0
        self.settings_open = False
        self.settings_frame: tk.Frame | None = None
        self.open_letters: set[str] = set()
        self.known_letters: set[str] = set()
        self._repaint_job = None
        self.link_n = 0
        self.letter_n = 0

        # 开始页 / 数据目录不见了提示页（盖在卡片上）
        self._home_frame: tk.Frame | None = None
        self._home_mode: str | None = None       # "start" / "missing" / None
        self._home_missing: Path | None = None

        # 文档内查找条（Ctrl+F）
        self._find_bar: tk.Frame | None = None
        self._find_entry: tk.Entry | None = None
        self._find_var: tk.StringVar | None = None
        self._find_info: tk.Label | None = None
        self._find_open = False
        self._find_needle = ""
        self._find_hits: list[tuple[int, int]] = []
        self._find_idx = -1

        # 全库搜索（Ctrl+Shift+F）
        self._search_bar: tk.Frame | None = None
        self._search_entry: tk.Entry | None = None
        self._search_var: tk.StringVar | None = None
        self._search_info: tk.Label | None = None
        self._search_title: tk.Label | None = None
        self._search_close: FlatButton | None = None
        self._search_open = False
        self._search_needle = ""
        self._search_last: dict | None = None
        self._search_prev: tuple[str, str] | None = None
        self.search_n = 0
        self._status_job = None

        # 关系图谱
        self.graph_frame: tk.Frame | None = None
        self.graph_canvas: tk.Canvas | None = None
        self.graph_detail: tk.Frame | None = None
        self.graph_detail_text: tk.Text | None = None
        self._graph: graph_mod.Graph | None = None
        self._graph_sel: tuple | None = None      # ("node", id) / ("edge", (a, b))
        self._graph_nodes: list[tuple] = []       # (id, x, y, r) 屏幕坐标
        self._graph_edges: list[tuple] = []       # (edge, x1, y1, x2, y2)
        self._graph_key_of: dict[int, str] = {}   # 节点 id -> 稳定 key
        self._graph_world: dict[str, tuple[float, float]] = {}  # key -> 0..1 世界坐标
        self._graph_pos: dict[str, tuple[float, float]] = {}    # 手动拖过的位置（按当前目录）
        self._gframe: dict | None = None          # 当前屏幕变换参数（世界→屏幕：缩放/平移/详情让位）
        self._gv_zoom = 1.0                       # 滚轮缩放
        self._gv_pan = [0.0, 0.0]                 # 拖空白平移（像素）
        self._g_drag: dict | None = None          # 按下-拖动-松开 状态
        self._graph_reset_bb: tuple | None = None  # 「重置布局」文字命中区
        self._graph_hint_bb: tuple | None = None
        self._graph_fit_t = 0.0                    # 详情面板打开时「整体等比缩放让位」的动画进度 0..1
        self._graph_fit_target = 0.0
        self._graph_fit_job = None
        self._graph_fit_running = False
        self._graph_fit_on = False
        self._graph_detail_w = 0

        self._build()
        self._style()

        self._graph_pos = layout.get_graph_pos(self.cfg, self.data_dir) if self.data_dir is not None else {}
        self.expanded = layout.get_expanded(self.cfg, self.data_dir) if self.data_dir is not None else set()
        self.tree = []
        self._ensure_current()
        self._rebuild_nav()
        self._show_view_meta()
        self.reload(keep_scroll=False)

        self.root.after(POLL_MS, self._poll)

    # ---------------- 字体 / 尺寸 ----------------

    def S(self, n: float) -> int:
        return max(1, int(round(n * self.dpi)))

    def _make_fonts(self) -> dict:
        fams = set(tkfont.families(self.root))
        ui = next((f for f in ("Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC") if f in fams), None)
        mono = next((f for f in ("Cascadia Mono", "Cascadia Code", "Consolas", "Menlo", "Courier New") if f in fams), None)

        # key -> (基准字号, 加粗, 字体族 "mono" 或 "")
        specs = {
            "body": (10, False, ""),
            "bold": (10, True, ""),
            "small": (8, False, ""),
            "small_bold": (8, True, ""),
            "sub": (9, False, ""),
            "sub_bold": (9, True, ""),
            "h1": (18, True, ""),
            "h2": (14, True, ""),
            "h3": (13, True, ""),
            "bold_h1": (18, True, ""),
            "bold_h2": (14, True, ""),
            "bold_h3": (13, True, ""),
            "board_sec": (17, True, ""),
            "nav": (10, True, ""),
            "brand_mark": (16, True, ""),
            "mono": (9, False, "mono"),
            "mono_small": (8, False, "mono"),
        }
        self._font_specs = specs
        fam_default = ui or self.root.tk.call("font", "actual", "TkDefaultFont", "-family")
        out = {}
        for k, (size, bold, fam) in specs.items():
            kw = {"family": mono if (fam == "mono" and mono) else fam_default, "size": max(6, int(round(size * self.zoom)))}
            if bold:
                kw["weight"] = "bold"
            out[k] = tkfont.Font(self.root, **kw)
        return out

    def _apply_font_sizes(self):
        """按 self.zoom 重设各字体字号（控件和文本标签共用这些 Font 对象，会自动跟着变）。"""
        for k, (size, _bold, _fam) in self._font_specs.items():
            try:
                self.fonts[k].configure(size=max(6, int(round(size * self.zoom))))
            except tk.TclError:
                pass

    def set_zoom(self, delta: float = 0.0, absolute=None):
        """统一缩放界面字号（0.8–1.5），记入配置；侧栏行高缓存清掉后按新字重重排。"""
        new = self.zoom + delta if absolute is None else absolute
        new = config.normalize_zoom(round(new, 2))
        if abs(new - self.zoom) < 1e-6:
            self._flash_status(f"字号 {int(round(self.zoom * 100))}%（已到边界）")
            return
        self.zoom = new
        self._apply_font_sizes()
        self.cfg["font_zoom"] = new
        config.save_config(self.cfg)
        self._nrow_h_cache = 0
        try:
            if self._rows:
                self._nav_draw_all()
        except tk.TclError:
            pass
        self._repaint_soon()
        self._flash_status(f"字号 {int(round(self.zoom * 100))}%")

    def _zoom_step(self, delta: float):
        self.set_zoom(delta=delta)
        return "break"

    def _zoom_reset(self, _e=None):
        self.set_zoom(absolute=1.0)
        return "break"

    def _flash_status(self, msg: str, ms: int = 1300):
        """左下角状态文字临时显示一句话（字号 / 已复制），过一会儿恢复。"""
        try:
            self.status_lbl.config(text=msg)
        except tk.TclError:
            return
        if self._status_job is not None:
            try:
                self.root.after_cancel(self._status_job)
            except Exception:
                pass
        self._status_job = self.root.after(ms, self._restore_status)

    def _restore_status(self):
        self._status_job = None
        try:
            self.status_lbl.config(text="自动监听中 · 每 1.5 秒")
        except tk.TclError:
            pass

    # ---------------- 搭建界面 ----------------

    def _build(self):
        root = self.root
        root.title("交接台")
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w = min(self.S(1100), int(sw * 0.94))
        h = min(self.S(710), int(sh * 0.88))
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h - self.S(40)) // 2)
        root.geometry(f"{w}x{h}+{x}+{y}")
        root.minsize(min(self.S(880), w), min(self.S(560), h))

        # ---- 侧边栏 ----
        self.side = tk.Frame(root, width=self.S(236))
        self.side.pack(side="left", fill="y")
        self.side.pack_propagate(False)

        self.brand = tk.Frame(self.side)
        self.brand.pack(fill="x", padx=self.S(18), pady=(self.S(20), self.S(16)))
        self.mark = tk.Label(self.brand, text="交", font=self.fonts["brand_mark"], fg="#ffffff", padx=self.S(10), pady=self.S(6))
        self.mark.pack(side="left")
        btxt = tk.Frame(self.brand)
        btxt.pack(side="left", padx=(self.S(11), 0))
        self.brand_eyebrow = tk.Label(btxt, text="交接台 · 本地文档", font=self.fonts["small"], anchor="w")
        self.brand_eyebrow.pack(fill="x")
        self.brand_title = tk.Label(btxt, text="交接台", font=self.fonts["h2"], anchor="w")
        self.brand_title.pack(fill="x")

        # 目录树放在可滚动的画布里（展开 已读 等大文件夹时侧栏可上下滚）
        self.nav_holder = tk.Frame(self.side)
        self.nav_holder.pack(fill="both", expand=True, padx=self.S(8))
        self.nav_canvas = tk.Canvas(self.nav_holder, highlightthickness=0, bd=0, takefocus=0)
        self.nav_vbar = ttk.Scrollbar(
            self.nav_holder, orient="vertical", command=self._nav_scroll_cmd, style="Area.Vertical.TScrollbar"
        )
        self.nav_canvas.configure(yscrollcommand=self.nav_vbar.set)
        self.nav_vbar.pack(side="right", fill="y")
        self.nav_canvas.pack(side="left", fill="both", expand=True)
        self.nav_canvas.bind("<Configure>", self._on_nav_canvas_configure)
        self.nav_canvas.bind("<Button-1>", self._nav_click)
        self.nav_canvas.bind("<Button-3>", self._nav_ctx_menu)
        self.nav_canvas.bind("<Motion>", self._nav_motion)
        self.nav_canvas.bind("<Leave>", self._nav_leave)
        self._nav_bar_visible = True
        self.navs: dict[str, NavRow] = {}
        self._rows: list[NavRow] = []      # 当前显示的行（按上下顺序）
        self._nrow_h_cache = 0
        self._nav_total_h = 0
        self._nav_width = 0
        self._nav_hover = None

        self.bottom = tk.Frame(self.side)
        self.bottom.pack(side="bottom", fill="x", padx=self.S(18), pady=(self.S(8), self.S(16)))

        st_row = tk.Frame(self.bottom)
        st_row.pack(fill="x", pady=(0, self.S(10)))
        self.status_dot = tk.Label(st_row, text="●", font=self.fonts["small"])
        self.status_dot.pack(side="left")
        self.status_lbl = tk.Label(st_row, text="自动监听中 · 每 1.5 秒", font=self.fonts["small"], anchor="w")
        self.status_lbl.pack(side="left", padx=(self.S(5), 0))

        self.btn_settings = FlatButton(self.bottom, "设置", self.open_settings, self.fonts, anchor="w", pady=self.S(6))
        self.btn_settings.pack(fill="x")

        # ---- 主区域 ----
        self.main = tk.Frame(root)
        self.main.pack(side="left", fill="both", expand=True)

        self.top = tk.Frame(self.main)
        self.top.pack(fill="x", padx=self.S(28), pady=(self.S(18), self.S(10)))
        right = tk.Frame(self.top)
        right.pack(side="right", anchor="n", pady=(self.S(4), 0))
        self.sync_lbl = tk.Label(right, text="", font=self.fonts["small"], anchor="e")
        self.sync_lbl.pack(side="left", padx=(0, self.S(12)))
        self.btn_search = FlatButton(right, "搜索", self.open_search, self.fonts, padx=self.S(10), pady=self.S(4))
        self.btn_search.pack(side="left", padx=(0, self.S(6)))
        self.btn_refresh = FlatButton(right, "刷新", self.manual_refresh, self.fonts, padx=self.S(12), pady=self.S(4))
        self.btn_refresh.pack(side="left")

        left = tk.Frame(self.top)
        left.pack(side="left", fill="x", expand=True)
        self.title_lbl = tk.Label(left, text="", font=self.fonts["h1"], anchor="w")
        self.title_lbl.pack(fill="x")
        self.sub_lbl = tk.Label(left, text="", font=self.fonts["sub"], anchor="w")
        self.sub_lbl.pack(fill="x")

        self.holder = tk.Frame(self.main)
        self.holder.pack(fill="both", expand=True, padx=self.S(22), pady=(0, self.S(18)))
        self.card = tk.Frame(self.holder, highlightthickness=1, bd=0)
        self.card.pack(fill="both", expand=True)
        self.card.grid_rowconfigure(0, weight=1)
        self.card.grid_columnconfigure(0, weight=1)

        self.text = tk.Text(
            self.card,
            wrap="word",
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=self.S(30),
            pady=self.S(22),
            font=self.fonts["body"],
            cursor="arrow",
            state="disabled",
        )
        self.text.grid(row=0, column=0, sticky="nsew")

        # 滚动条用 ttk(clam) —— 原生 Windows 滚动条不认自定义配色，深色主题会露白
        self.vstyle = ttk.Style(self.root)
        try:
            self.vstyle.theme_use("clam")
        except tk.TclError:
            pass
        self.vbar = ttk.Scrollbar(self.card, orient="vertical", command=self._scroll_text, style="Area.Vertical.TScrollbar")
        self.vbar.grid(row=0, column=1, sticky="ns")
        self.text.configure(yscrollcommand=self.vbar.set)

        # 链接悬停手型（所有链接共用 "link" 标签；具体点击在 lnk* 标签上）
        self.text.tag_bind("link", "<Enter>", lambda e: self.text.config(cursor="hand2"))
        self.text.tag_bind("link", "<Leave>", lambda e: self.text.config(cursor="arrow"))
        # 文本区右键：复制选中文字 / 复制本页 Markdown 原文 / 复制路径
        self.text.bind("<Button-3>", self._text_ctx_menu)

        # 滚轮 / 快捷键
        self.root.bind_all("<MouseWheel>", self._on_wheel)
        self.root.bind("<F5>", lambda e: self.manual_refresh())
        self.root.bind("<Control-r>", lambda e: self.manual_refresh())
        self.root.bind("<Control-R>", lambda e: self.manual_refresh())
        self.root.bind("<Control-f>", lambda e: self.open_find())
        self.root.bind("<Control-F>", lambda e: self.open_find())
        self.root.bind("<Control-Shift-F>", self.open_search)
        self.root.bind("<Control-Shift-f>", self.open_search)
        for _seq in ("<Control-equal>", "<Control-plus>", "<Control-KP_Add>"):
            self.root.bind(_seq, lambda e: self._zoom_step(0.1))
        for _seq in ("<Control-minus>", "<Control-KP_Subtract>"):
            self.root.bind(_seq, lambda e: self._zoom_step(-0.1))
        self.root.bind("<Control-0>", self._zoom_reset)
        self.root.bind("<Control-KP_0>", self._zoom_reset)

    def _scroll_text(self, *args):
        self.text.yview(*args)
        self._repaint_soon()

    def _repaint_soon(self):
        """16ms 后强迫整窗重画一次（合并同一次滚动的多次调用）。"""
        if self._repaint_job is not None:
            return
        try:
            self._repaint_job = self.root.after(16, self._repaint_text)
        except tk.TclError:
            self._repaint_job = None

    def _repaint_text(self):
        self._repaint_job = None
        try:
            self.root.update_idletasks()
        except tk.TclError:
            return
        if sys.platform != "win32":
            return
        # Tk 的 Text 在 Windows 高 DPI + 深色下，快速滚动/换页偶尔会留一条没重绘的黑条；
        # 用 DWM/GDI 把整个窗口连同子控件作废并立刻重画，清掉残影。
        try:
            import ctypes

            user32 = ctypes.windll.user32
            user32.GetParent.restype = ctypes.c_void_p
            user32.GetParent.argtypes = [ctypes.c_void_p]
            user32.RedrawWindow.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
            user32.RedrawWindow.restype = ctypes.c_int
            hwnd = self.root.winfo_id()
            target = user32.GetParent(hwnd) or hwnd
            user32.RedrawWindow(
                target,
                None,
                None,
                0x0001 | 0x0080 | 0x0100 | 0x0400,  # INVALIDATE | ALLCHILDREN | UPDATENOW | FRAME
            )
        except Exception:
            pass

    def _on_wheel(self, e):
        if getattr(e, "state", 0) & 0x0004:   # Ctrl + 滚轮：字号缩放
            d = getattr(e, "delta", 0)
            if d:
                self._zoom_step(0.1 if d > 0 else -0.1)
            return
        if self.settings_open:
            self._scroll_settings_wheel(e)
            return
        if self._in_sidebar(getattr(e, "widget", None)):
            self._scroll_nav_wheel(e)
            return
        if self._graph_active():
            return
        try:
            self.text.yview_scroll(int(-e.delta / 120), "units")
            self._repaint_soon()
        except tk.TclError:
            pass

    def _scroll_settings_wheel(self, e):
        """设置页滚轮：内容放得下时完全不滚（避免 Tk 把内容往上滚出空白），放得下时也夹住上下边界。"""
        cv = getattr(self, "_settings_canvas", None)
        if cv is None:
            return
        try:
            if not cv.winfo_exists():
                return
            bbox = cv.bbox("all")
            content_h = (bbox[3] - bbox[1]) if bbox else 0
            view_h = cv.winfo_height()
            if content_h <= view_h:
                self._settings_clamp_scroll(cv)
                return
            delta = getattr(e, "delta", 0)
            if delta == 0:
                return
            steps = -int(delta / 120)
            if steps == 0:
                steps = -1 if delta > 0 else 1
            cv.yview_scroll(steps, "units")
            self._settings_clamp_scroll(cv)
        except tk.TclError:
            pass

    def _settings_clamp_scroll(self, cv=None):
        """把设置页滚动位置夹回 [0, 底部]；内容不够高时回到顶部。"""
        cv = cv if cv is not None else getattr(self, "_settings_canvas", None)
        if cv is None:
            return
        try:
            bbox = cv.bbox("all")
            content_h = (bbox[3] - bbox[1]) if bbox else 0
            view_h = max(1, cv.winfo_height())
            if content_h <= view_h:
                cv.yview_moveto(0.0)
                return
            top, _bot = cv.yview()
            max_top = max(0.0, 1.0 - view_h / float(content_h))
            if top < 0.0:
                cv.yview_moveto(0.0)
            elif top > max_top + 1e-6:
                cv.yview_moveto(max_top)
        except tk.TclError:
            pass

    # ---------------- 样式 ----------------

    def _style(self):
        pal = self.pal
        self.root.configure(bg=pal["bg"])

        self.side.configure(bg=pal["sidebar"])
        self.brand.configure(bg=pal["sidebar"])
        self.mark.configure(bg=pal["accent"], fg=pal["accent_fg"])
        btxt = self.brand_title.master
        btxt.configure(bg=pal["sidebar"])
        self.brand_eyebrow.configure(bg=pal["sidebar"], fg=pal["muted"])
        self.brand_title.configure(bg=pal["sidebar"], fg=pal["ink"])
        self.nav_canvas.configure(bg=pal["sidebar"])
        self._nav_draw_all()

        self.bottom.configure(bg=pal["sidebar"])
        self.status_dot.master.configure(bg=pal["sidebar"])
        self.status_dot.configure(bg=pal["sidebar"], fg=pal["ok"])
        self.status_lbl.configure(bg=pal["sidebar"], fg=pal["muted"])

        self.main.configure(bg=pal["bg"])
        self.holder.configure(bg=pal["bg"])
        self.top.configure(bg=pal["bg"])
        self.sync_lbl.master.configure(bg=pal["bg"])
        self.sync_lbl.configure(bg=pal["bg"])
        self.title_lbl.master.configure(bg=pal["bg"])
        self.title_lbl.configure(bg=pal["bg"], fg=pal["ink"])
        self.sub_lbl.configure(bg=pal["bg"], fg=pal["muted"])
        self.btn_refresh.style(pal["panel"], pal["ink2"], pal["panel_hover"], pal["line"])
        self.btn_search.style(pal["panel"], pal["ink2"], pal["panel_hover"], pal["line"])

        self.card.configure(bg=pal["panel"], highlightbackground=pal["line"], highlightcolor=pal["line"])
        self.text.configure(
            bg=pal["panel"],
            fg=pal["ink2"],
            selectbackground=pal["sel"],
            selectforeground=pal["ink"],
            inactiveselectbackground=pal["sel"],
            selectborderwidth=0,
            insertwidth=0,
        )
        self.vstyle.configure(
            "Area.Vertical.TScrollbar",
            troughcolor=pal["panel"],
            background=pal["line_strong"],
            bordercolor=pal["panel"],
            darkcolor=pal["line_strong"],
            lightcolor=pal["line_strong"],
            arrowcolor=pal["muted"],
            relief="flat",
            borderwidth=0,
            arrowsize=self.S(11),
            gripcount=0,
            width=self.S(9),
        )
        self.vstyle.map(
            "Area.Vertical.TScrollbar",
            background=[("pressed", pal["accent"]), ("active", pal["muted"])],
            darkcolor=[("pressed", pal["accent"]), ("active", pal["muted"])],
            lightcolor=[("pressed", pal["accent"]), ("active", pal["muted"])],
        )

        if self._home_mode is not None:
            self._build_home()
        self._style_find_bar()
        self._style_search_bar()
        if self.graph_frame is not None:
            self.graph_frame.configure(bg=pal["panel"])
        if self.graph_canvas is not None:
            self.graph_canvas.configure(bg=pal["panel"])

        self._apply_tags()
        self._apply_titlebar(theme.resolve(self.theme_mode) == "dark")
        self._paint_sync()
        self._paint_settings_btn()
        if self._graph_active():
            self._draw_graph()

    def _paint_settings_btn(self):
        pal = self.pal
        if self.settings_open:
            self.btn_settings.style(pal["accent_soft"], pal["accent"], pal["accent_soft"], pal["accent"])
        else:
            self.btn_settings.style(pal["sidebar"], pal["ink2"], pal["panel_hover"], pal["line"])

    def _apply_titlebar(self, dark: bool):
        """Windows 11：让系统标题栏跟着深/浅色走（失败就算了）。"""
        if sys.platform != "win32":
            return
        try:
            import ctypes

            self.root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            val = ctypes.c_int(1 if dark else 0)
            for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), ctypes.sizeof(val))
        except Exception:
            pass

    def _apply_tags(self):
        pal, f, S = self.pal, self.fonts, self.S
        T = self.text.tag_configure

        for suff, ind in (("", 0), ("_in", S(30))):
            T(f"para{suff}", font=f["body"], foreground=pal["ink2"], spacing1=S(3), spacing3=S(6), lmargin1=ind, lmargin2=ind)
            for lvl, fk in ((1, "h1"), (2, "h2"), (3, "h3")):
                T(
                    f"h{lvl}{suff}",
                    font=f[fk],
                    foreground=pal["ink"],
                    spacing1=S(8 if lvl == 1 else (22 if lvl == 2 else 15)),
                    spacing3=S(6),
                    lmargin1=ind,
                    lmargin2=ind,
                )
            T(f"bullet{suff}", font=f["body"], foreground=pal["ink2"], lmargin1=ind + S(16), lmargin2=ind + S(30), spacing1=S(2), spacing3=S(4))
            T(f"bullet_mark{suff}", font=f["bold"], foreground=pal["accent"], lmargin1=ind + S(16), lmargin2=ind + S(30), spacing1=S(2), spacing3=S(4))
            T(f"quote{suff}", font=f["body"], foreground=pal["ink2"], lmargin1=ind + S(16), lmargin2=ind + S(16), spacing1=S(4), spacing3=S(8))
            T(f"quote_mark{suff}", font=f["body"], foreground=pal["line_strong"], lmargin1=ind + S(16), lmargin2=ind + S(16), spacing1=S(4), spacing3=S(8))
            T(f"codeblock{suff}", font=f["mono"], foreground=pal["ink"], background=pal["code_bg"], lmargin1=ind + S(16), lmargin2=ind + S(16))

        # 行内覆盖（后设的优先级更高）
        T("bold", font=f["bold"], foreground=pal["ink"])
        T("bold_h1", font=f["bold_h1"], foreground=pal["ink"])
        T("bold_h2", font=f["bold_h2"], foreground=pal["ink"])
        T("bold_h3", font=f["bold_h3"], foreground=pal["ink"])
        T("code", font=f["mono"], background=pal["code_bg"], foreground=pal["code_fg"])
        T("link", foreground=pal["accent"], underline=True)
        T("doclink", foreground=pal["accent"], underline=True)

        T("meta", font=f["small"], foreground=pal["muted"])
        T("arrow", font=f["body"], foreground=pal["accent"])
        T("letter_subj", font=f["bold"], foreground=pal["ink"], spacing1=S(10), spacing3=S(4))
        T("letter_subj_b", font=f["bold"], foreground=pal["ink"])
        T("field_label", font=f["small_bold"], foreground=pal["muted"], spacing1=S(10), spacing3=0)
        T("field_val", font=f["body"], foreground=pal["ink2"], spacing1=S(1), spacing3=S(2))
        T("log_time", font=f["mono_small"], foreground=pal["muted"], spacing1=S(8), spacing3=S(3))
        T("log_text", font=f["body"], foreground=pal["ink2"], spacing1=S(8), spacing3=S(3))

        # Agent 配色：按 agents 配置动态生成标签（badge_ag0 / dot_ag0 …），
        # 徽标底色是把 agent 颜色混进当前主题面板色得到的，深浅主题都协调。
        dark = theme.resolve(self.theme_mode) == "dark"
        for i, ag in enumerate(self.agents):
            c = ag.get("color", "#475569")
            fg = agents_mod.text_on(c, dark)
            T(f"badge_ag{i}", font=f["small_bold"], foreground=fg, background=agents_mod.soft_bg(c, pal, dark))
            T(f"dot_ag{i}", font=f["body"], foreground=fg)
            # 公告板小节标题：名字本身也用 agent 的颜色，字号最大
            T(f"bh_ag{i}", font=f["board_sec"], foreground=fg, spacing1=S(26), spacing3=S(2))
            # 日志里的发言人：只给名字上色（不加底色块，免得在紧凑日志行里像黑框）
            T(f"who_ag{i}", font=f["small_bold"], foreground=fg)
            # 信箱分组的收件人标题（比正文大一号、用该 agent 的颜色）
            T(f"mb_ag{i}", font=f["sub_bold"], foreground=fg, spacing1=S(16), spacing3=S(4))
        T("who_other", font=f["small_bold"], foreground=pal["other"])
        T("mb_other", font=f["sub_bold"], foreground=pal["ink"], spacing1=S(16), spacing3=S(4))
        T("mail_lane", font=f["small_bold"], foreground=pal["ink2"], spacing1=S(8), spacing3=S(2))
        T("bh_warn", font=f["board_sec"], foreground=pal["warn"], spacing1=S(26), spacing3=S(2))
        T("bh_plain", font=f["board_sec"], foreground=pal["ink"], spacing1=S(26), spacing3=S(2))
        T("board_meta", font=f["small"], foreground=pal["muted"], spacing1=S(2), spacing3=S(9), lmargin1=S(19), lmargin2=S(19))
        T("board_div", font=f["small"], foreground=pal["line"], spacing1=S(6), spacing3=S(2), lmargin1=S(19), lmargin2=S(19))
        T("badge_warn", font=f["small_bold"], foreground=pal["warn"], background=pal["warn_soft"])
        T("dot_warn", font=f["body"], foreground=pal["warn"])
        T("badge_other", font=f["small_bold"], foreground=pal["other"], background=pal["other_soft"])
        T("dot_other", font=f["body"], foreground=pal["other"])

        # 文档内查找高亮：全部命中用浅底，当前命中用强调色底
        T("find_all", background=pal["sel"], foreground=pal["ink"])
        T("find_cur", background=pal["accent"], foreground=pal["accent_fg"])
        # 全库搜索结果页：摘要行 + 命中词高亮
        T("search_snip", font=f["sub"], foreground=pal["ink2"], lmargin1=S(18), lmargin2=S(18), spacing1=S(1), spacing3=S(1))
        T("search_hit", font=f["bold"], foreground=pal["ink"], background=pal["accent_soft"])
        try:
            self.text.tag_raise("search_hit")
        except tk.TclError:
            pass
        # 选中底色必须压在所有带底色的标签（code / codeblock / 徽标 / 结果高亮）上面：
        # Tk 的 sel 是内建标签、优先级最低，不抬起来的话选中落在行内代码上就看不见选中色。
        try:
            self.text.tag_raise("sel")
        except tk.TclError:
            pass

    # ---------------- Agent 配色匹配 ----------------

    def _agent_idx(self, text: str) -> int:
        return agents_mod.agent_index_for(text, self.agents)

    def _badge(self, text: str) -> str:
        i = self._agent_idx(text)
        return f"badge_ag{i}" if i >= 0 else "badge_other"

    def _dot(self, text: str) -> str:
        i = self._agent_idx(text)
        return f"dot_ag{i}" if i >= 0 else "dot_other"

    def _board_cls(self, title: str) -> str:
        if "共享" in (title or ""):
            return "warn"
        i = self._agent_idx(title)
        return f"ag{i}" if i >= 0 else "other"

    def _agent_color(self, idx: int) -> str:
        if 0 <= idx < len(self.agents):
            return self.agents[idx].get("color", "#475569")
        return self.pal["other"]

    def _agent_name(self, idx: int) -> str:
        if 0 <= idx < len(self.agents):
            return self.agents[idx].get("name", "")
        return "未匹配 agent"

    def _agent_fg(self, idx: int) -> str:
        """名字文字用的颜色（深色主题下自动提亮）。"""
        if 0 <= idx < len(self.agents):
            c = self.agents[idx].get("color", "#475569")
            return agents_mod.text_on(c, theme.resolve(self.theme_mode) == "dark")
        return self.pal["other"]

    def _save_agents(self):
        self.agents = agents_mod.normalize_agents(self.agents)
        layout.set_agents_for(self.cfg, self.data_dir, self.agents)
        config.save_config(self.cfg)

    def _agents_changed(self, refresh_settings: bool = False):
        """agent 名单/颜色变了：存配置、重配标签、刷新设置页或当前页面。"""
        self._save_agents()
        self._apply_tags()
        if self.settings_open:
            if refresh_settings:
                self._refresh_settings()
            elif self._graph_active():
                self._draw_graph()
        else:
            self.render(keep_scroll=True)

    def _pick_agent_color(self, i: int):
        if not (0 <= i < len(self.agents)):
            return
        cur = self.agents[i].get("color", "#1d4ed8")
        try:
            _rgb, chosen = colorchooser.askcolor(color=cur, title="选择 Agent 颜色", parent=self.root)
        except tk.TclError:
            return
        if not chosen:
            return
        self.agents[i]["color"] = agents_mod.normalize_color(chosen, cur)
        self._agents_changed(refresh_settings=True)

    def _rename_agent(self, i: int, text: str):
        if not (0 <= i < len(self.agents)):
            return
        new = (text or "").strip()
        old = self.agents[i].get("name", "")
        if not new or new == old:
            return
        if any(j != i and a.get("name", "").lower() == new.lower() for j, a in enumerate(self.agents)):
            return
        ag = self.agents[i]
        # 旧名字保留为匹配词，这样数据里还写着旧名字的地方照样认得出它
        aliases = list(ag.get("aliases") or [])
        if old and old.lower() not in {x.lower() for x in aliases}:
            aliases.append(old)
        ag["name"] = new
        ag["aliases"] = aliases
        self._agents_changed()

    def _set_agent_aliases(self, i: int, text: str):
        if not (0 <= i < len(self.agents)):
            return
        parts = [x.strip() for x in re.split(r"[,，、;；\s]+", text or "") if x.strip()]
        name = self.agents[i].get("name", "")
        if name and name.lower() not in {p.lower() for p in parts}:
            parts.insert(0, name)
        if parts == list(self.agents[i].get("aliases") or []):
            return
        self.agents[i]["aliases"] = parts
        self._agents_changed()

    def _add_agent(self):
        self.agents.append({
            "name": agents_mod.next_agent_name(self.agents),
            "aliases": [],
            "color": agents_mod.next_color(self.agents),
        })
        self._agents_changed(refresh_settings=True)

    def _remove_agent(self, i: int):
        if not (0 <= i < len(self.agents)) or len(self.agents) <= 1:
            return
        self.agents.pop(i)
        self._agents_changed(refresh_settings=True)

    def _paint_sync(self):
        pal = self.pal
        if self.sync_kind == "ok":
            self.sync_lbl.config(fg=pal["ok"])
        elif self.sync_kind in ("err", "missing"):
            self.sync_lbl.config(fg=pal["err"])
        else:
            self.sync_lbl.config(fg=pal["muted"], text="● 未连接")

    # ---------------- 左侧目录树 ----------------

    def _ensure_current(self):
        """当前选中项：还在树里就保留；否则回落到 公告板.md / 第一个节点 / 空。"""
        if self.current == "@graph" and self.graph_enabled:
            return
        keys = [n.rel for n in tree.flatten(self.tree)]
        if self.current in keys:
            return
        if data.BOARD_FILE in keys:
            self.current = data.BOARD_FILE
        elif keys:
            self.current = keys[0]
        else:
            self.current = ""

    def _node_by_rel(self, rel: str):
        if not rel or rel == "@graph":
            return None
        return tree.find_node(self.tree, rel)

    def _find_letter(self, rel: str):
        if self.data is None:
            return None
        for l in (*self.data.pending, *self.data.read):
            if l.key == rel:
                return l
        return None

    def _pending_under(self, rel: str):
        prefix = rel + "/"
        return [l for l in self.data.pending if l.key.startswith(prefix)] if self.data else []

    def _read_under(self, rel: str):
        prefix = rel + "/"
        return [l for l in self.data.read if l.key.startswith(prefix)] if self.data else []

    # ---------------- 侧栏目录树（画在 Canvas 上，重画很快、不闪） ----------------

    def _nav_row_h(self) -> int:
        """一行的高度（观感与旧控件版一致：字高 + 上下留白 + 行间距）。"""
        if not self._nrow_h_cache:
            ls = max(
                self.fonts["sub"].metrics("linespace"),
                self.fonts["sub_bold"].metrics("linespace"),
            )
            self._nrow_h_cache = ls + 14 + 2 * self.S(1)
        return self._nrow_h_cache

    def _nav_colors(self, r: NavRow):
        """(行底, 文字, 竖条, 计数, 箭头) 五色：选中 > 悬停 > 常态。"""
        pal = self.pal
        if r.active:
            return pal["accent_soft"], pal["accent"], pal["accent"], pal["accent"], pal["accent"]
        if r.hover:
            return pal["panel_hover"], pal["ink"], pal["sidebar"], pal["muted"], pal["ink2"]
        return pal["sidebar"], pal["ink2"], pal["sidebar"], pal["muted"], pal["muted"]

    def _nav_row_text(self, r: NavRow, fnt, avail: int) -> str:
        """行标题：信件去掉日期-时间前缀只显主题；太长截断加 …（先按字数，再按像素宽度收）。"""
        label = r.node.label
        if r.node.kind == "letter":
            m = re.match(r"^\d{4}-\d{2}-\d{2}-\d{4}-(.+)$", label)
            if m:
                label = m.group(1)
            maxlen = max(7, 16 - r.depth * 2)
        else:
            maxlen = max(8, 18 - r.depth * 2)
        if len(label) > maxlen:
            label = label[: maxlen - 1] + "…"
        core = label[:-1] if label.endswith("…") else label
        probe = core + ("…" if label.endswith("…") else "")
        if avail > 0 and fnt.measure(probe) > avail:
            lo, hi = 1, len(core)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if fnt.measure(core[:mid] + "…") <= avail:
                    lo = mid
                else:
                    hi = mid - 1
            label = core[:lo] + "…"
        return label

    def _nav_draw_all(self):
        """按 self._rows 重画整个侧栏（删掉旧的图形项再画新的，一次回调内完成）。"""
        cv = self.nav_canvas
        try:
            cv.delete("row")
        except tk.TclError:
            return
        rows = self._rows
        if not rows:
            self._nav_total_h = 0
            self._update_nav_scroll()
            return
        W = cv.winfo_width()
        if W <= 1:
            W = max(120, cv.winfo_reqwidth())
        RH = self._nav_row_h()
        f_small = self.fonts["small"]
        f_file = self.fonts["sub"]
        f_dir = self.fonts["sub_bold"]
        S = self.S
        one = S(1)
        arrow_w = max(int(f_small.measure("0")) * 2, S(14))
        y = 0
        for r in rows:
            if r.rel == "@graph":  # 图谱入口与上面的树留一点空
                y += S(5)
            r.y0 = y
            r.y1 = y + RH
            r.items = {}
            bg, fg, ind, cnt, arr = self._nav_colors(r)
            cy = y + RH // 2
            pad = S(4) + r.depth * S(13)
            arrow = ("▾" if r.expanded else "▸") if r.node.is_dir else " "
            it = {}
            it["bg"] = cv.create_rectangle(0, y + one, W, y + RH - one, fill=bg, outline="", tags="row")
            it["ind"] = cv.create_rectangle(0, y + one, S(3), y + RH - one, fill=ind, outline="", tags="row")
            it["arrow"] = cv.create_text(pad, cy, text=arrow, anchor="w", font=f_small, fill=arr, tags="row")
            fnt = f_dir if r.node.is_dir else f_file
            cnt_w = int(f_small.measure(r.count)) if r.count else 0
            avail = W - (pad + arrow_w + S(4)) - cnt_w - S(10)
            it["lbl"] = cv.create_text(
                pad + arrow_w, cy, text=self._nav_row_text(r, fnt, avail), anchor="w", font=fnt, fill=fg, tags="row"
            )
            it["cnt"] = cv.create_text(W - S(6), cy, text=r.count, anchor="e", font=f_small, fill=cnt, tags="row")
            r.items = it
            r.arrow_x0 = pad
            r.arrow_x1 = pad + arrow_w + S(2)
            y += RH
        self._nav_total_h = y
        try:
            cv.configure(scrollregion=(0, 0, max(1, W), y))
        except tk.TclError:
            pass
        self._update_nav_scroll()

    def _nav_paint_row(self, r: NavRow):
        """只改一行的颜色（悬停 / 选中切换用，不重画整栏）。"""
        it = r.items
        if not it:
            return
        bg, fg, ind, cnt, arr = self._nav_colors(r)
        cv = self.nav_canvas
        try:
            cv.itemconfigure(it["bg"], fill=bg)
            cv.itemconfigure(it["ind"], fill=ind)
            cv.itemconfigure(it["arrow"], fill=arr)
            cv.itemconfigure(it["lbl"], fill=fg)
            cv.itemconfigure(it["cnt"], fill=cnt)
        except (tk.TclError, KeyError):
            pass

    def _update_nav_scroll(self):
        """按内容总高与可视高度决定滚动条显不显示，并更新滚动区域。"""
        cv = self.nav_canvas
        try:
            total_h = max(1, self._nav_total_h)
            view_h = max(1, cv.winfo_height())
            need = self._nav_total_h > view_h
            if need != getattr(self, "_nav_bar_visible", True):
                self._nav_bar_visible = need
                if need:
                    self.nav_vbar.pack(side="right", fill="y", before=self.nav_canvas)
                else:
                    self.nav_vbar.pack_forget()
            cv.configure(scrollregion=(0, 0, max(1, cv.winfo_width()), total_h if need else view_h))
            self._nav_clamp_scroll()
        except tk.TclError:
            pass

    def _nav_scroll_cmd(self, *args):
        try:
            self.nav_canvas.yview(*args)
            self._nav_clamp_scroll()
        except tk.TclError:
            pass

    def _nav_clamp_scroll(self):
        cv = self.nav_canvas
        try:
            content_h = max(0, self._nav_total_h)
            view_h = max(1, cv.winfo_height())
            if content_h <= view_h:
                cv.yview_moveto(0.0)
                return
            top, _bot = cv.yview()
            max_top = max(0.0, 1.0 - view_h / float(content_h))
            if top < 0.0:
                cv.yview_moveto(0.0)
            elif top > max_top + 1e-6:
                cv.yview_moveto(max_top)
        except tk.TclError:
            pass

    def _on_nav_canvas_configure(self, e=None):
        try:
            w = e.width if (e is not None and getattr(e, "width", 0) > 1) else self.nav_canvas.winfo_width()
            if w > 1 and w != self._nav_width:
                self._nav_width = w
                self._nav_draw_all()
            else:
                self._update_nav_scroll()
        except tk.TclError:
            pass

    def _in_sidebar(self, w) -> bool:
        try:
            cur = w
            while cur is not None:
                if cur is self.side:
                    return True
                cur = cur.master
        except Exception:
            pass
        return False

    def _scroll_nav_wheel(self, e):
        try:
            cv = self.nav_canvas
            content_h = max(0, self._nav_total_h)
            view_h = max(1, cv.winfo_height())
            if content_h <= view_h:
                return
            delta = getattr(e, "delta", 0)
            if not delta:
                return
            steps = -int(delta / 120) or (-1 if delta > 0 else 1)
            top, _bot = cv.yview()
            max_top = max(0.0, 1.0 - view_h / float(content_h))
            new_top = min(max_top, max(0.0, top + steps * 48.0 / float(content_h)))
            cv.yview_moveto(new_top)
        except tk.TclError:
            pass

    def _nav_row_at(self, y):
        """侧栏画布坐标 y → 所在行（行按 y 连续排，二分找；空隙返回 None）。"""
        try:
            y = self.nav_canvas.canvasy(y)
        except tk.TclError:
            return None
        rows = self._rows
        lo, hi = 0, len(rows) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            r = rows[mid]
            if y < r.y0:
                hi = mid - 1
            elif y >= r.y1:
                lo = mid + 1
            else:
                return r
        return None

    def _nav_click(self, e):
        r = self._nav_row_at(e.y)
        if r is None:
            return
        if r.node.is_dir and r.arrow_x0 <= e.x <= r.arrow_x1:
            self._tree_toggle(r.rel)          # 点箭头：展开 / 收起
        else:
            self._tree_select(r.rel)          # 点名字（或文件）：看内容

    def _nav_ctx_menu(self, e):
        r = self._nav_row_at(e.y)
        if r is None:
            self._nav_bg_menu(e)
        else:
            self._tree_menu(r.rel, e)

    def _nav_motion(self, e):
        r = self._nav_row_at(e.y)
        rel = r.rel if r is not None else None
        if rel == self._nav_hover:
            return
        old = self.navs.get(self._nav_hover) if self._nav_hover else None
        if old is not None and old.hover:
            old.hover = False
            self._nav_paint_row(old)
        self._nav_hover = rel
        if r is not None and not r.hover:
            r.hover = True
            self._nav_paint_row(r)
        try:
            self.nav_canvas.configure(cursor="hand2" if r is not None else "")
        except tk.TclError:
            pass

    def _nav_leave(self, _e=None):
        old = self.navs.get(self._nav_hover) if self._nav_hover else None
        self._nav_hover = None
        if old is not None and old.hover:
            old.hover = False
            self._nav_paint_row(old)
        try:
            self.nav_canvas.configure(cursor="")
        except tk.TclError:
            pass

    def _rebuild_nav(self):
        """按当前目录树 + 展开状态重画左侧栏（保留滚动位置）。"""
        try:
            old_top = self.nav_canvas.yview()[0]
        except tk.TclError:
            old_top = 0.0
        rows: list[NavRow] = []

        def add(nodes, depth):
            for n in nodes:
                expanded = n.is_dir and n.rel in self.expanded
                r = NavRow(n, depth, expanded)
                r.count = self._count_for(n)
                rows.append(r)
                if expanded and n.children:
                    add(n.children, depth + 1)

        add(self.tree, 0)
        if self.graph_enabled:
            g = tree.TreeNode(rel="@graph", name="关系图谱", is_dir=False, kind="graph")
            r = NavRow(g, 0, False)
            r.count = self._count_for(g)
            rows.append(r)
        self._rows = rows
        self.navs = {r.rel: r for r in rows}
        self._nav_hover = None
        for r in rows:
            r.active = (not self.settings_open) and (r.rel == self.current)
        self._nav_draw_all()
        try:
            self.nav_canvas.yview_moveto(old_top)
            self._nav_clamp_scroll()
        except tk.TclError:
            pass

    def _tree_select(self, rel: str):
        if rel in self.navs:
            self.show_view(rel)

    def _tree_toggle(self, rel: str):
        if rel not in self.navs:
            return
        if rel in self.expanded:
            self.expanded.discard(rel)
        else:
            self.expanded.add(rel)
        self._save_expanded()
        self._rebuild_nav()

    def _save_expanded(self):
        if self.data_dir is not None:
            layout.set_expanded(self.cfg, self.data_dir, self.expanded)
            config.save_config(self.cfg)

    def _expand_to(self, rel: str):
        dirs = {n.rel for n in tree.flatten(self.tree) if n.is_dir}
        for a in tree.ancestors(rel):
            if a in dirs:
                self.expanded.add(a)

    def _expand_all(self):
        self.expanded = {n.rel for n in tree.flatten(self.tree) if n.is_dir}
        self._save_expanded()
        self._rebuild_nav()

    def _collapse_all(self):
        self.expanded = set()
        self._save_expanded()
        self._rebuild_nav()

    def _popup_menu(self, e, items):
        pal = self.pal
        menu = tk.Menu(
            self.root, tearoff=0, bg=pal["panel"], fg=pal["ink"],
            activebackground=pal["accent_soft"], activeforeground=pal["accent"],
            bd=1, relief="solid",
        )
        for it in items:
            if it is None:
                menu.add_separator()
            else:
                label, cmd = it
                menu.add_command(label=label, command=cmd)
        try:
            menu.tk_popup(e.x_root, e.y_root)
        except tk.TclError:
            pass
        finally:
            try:
                menu.grab_release()
            except tk.TclError:
                pass

    def _open_in_explorer(self, rel: str = "", select: bool = False):
        if self.data_dir is None:
            return
        p = self.data_dir if not rel else self.data_dir.joinpath(*rel.split("/"))
        try:
            if sys.platform == "win32":
                if select and p.is_file():
                    subprocess.Popen(["explorer", "/select,", str(p)])
                else:
                    target = p if p.is_dir() else p.parent
                    os.startfile(str(target))  # type: ignore[attr-defined]
            else:
                webbrowser.open((p.parent if p.is_file() else p).as_uri())
        except Exception as exc:
            messagebox.showwarning("打不开", f"{type(exc).__name__}: {exc}", parent=self.root)

    def _nav_bg_menu(self, e):
        self._popup_menu(e, [
            ("新建文档…", lambda: self._begin_new_doc("")),
            None,
            ("展开全部", self._expand_all),
            ("全部折叠", self._collapse_all),
            None,
            ("复制数据目录路径", self._copy_data_dir_path),
            ("在资源管理器中打开", lambda: self._open_in_explorer("")),
            ("刷新", self.manual_refresh),
        ])

    def _tree_menu(self, rel: str, e):
        node = self._node_by_rel(rel)
        if rel == "@graph":
            self._popup_menu(e, [("在设置里可开关关系图谱", lambda: None)])
            return
        if node is None:
            self._popup_menu(e, [("刷新", self.manual_refresh)])
            return
        if node.is_dir:
            self._popup_menu(e, [
                ("新建文档…", lambda r=rel: self._begin_new_doc(r)),
                None,
                ("复制路径", lambda r=rel: self._copy_text(self._abs_of(r), "已复制路径")),
                ("在资源管理器中打开", lambda r=rel: self._open_in_explorer(r)),
                None,
                ("展开全部", self._expand_all),
                ("全部折叠", self._collapse_all),
                None,
                ("刷新", self.manual_refresh),
            ])
        else:
            self._popup_menu(e, [
                ("复制 Markdown 原文", lambda r=rel: self._copy_raw(r)),
                ("复制路径", lambda r=rel: self._copy_text(self._abs_of(r), "已复制路径")),
                None,
                ("在资源管理器中显示", lambda r=rel: self._open_in_explorer(r, select=True)),
                ("刷新", self.manual_refresh),
            ])

    # ---------------- 复制（只放剪贴板，不碰文件） ----------------

    def _abs_of(self, rel: str) -> str:
        if self.data_dir is None:
            return ""
        if not rel:
            return str(self.data_dir)
        return str(self.data_dir.joinpath(*rel.split("/")))

    def _copy_text(self, s: str, what: str = "已复制"):
        if not s:
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(s)
            self.root.update_idletasks()
        except tk.TclError:
            return
        self._flash_status(what)

    def _copy_data_dir_path(self):
        if self.data_dir is not None:
            self._copy_text(str(self.data_dir), "已复制数据目录路径")

    def _copy_raw(self, rel: str):
        """把某个 .md 的原始内容（含信头 / YAML 头，原样）复制到剪贴板。"""
        if self.data_dir is None:
            return
        p = self.data_dir.joinpath(*rel.split("/"))
        try:
            s = p.read_text(encoding="utf-8", errors="ignore")
        except OSError as exc:
            messagebox.showerror("没复制到", f"读不了这个文件：\n{p}\n\n{type(exc).__name__}: {exc}", parent=self.root)
            return
        self._copy_text(s, "已复制 Markdown 原文")

    def _current_file_rel(self):
        """当前页面若对应单独一个 .md 文件就返回相对路径；聚合页 / 设置 / 搜索 / 图谱返回 None。"""
        if self.settings_open or self._search_open or self._graph_active():
            return None
        node = self._node_by_rel(self.current)
        if node is None or node.is_dir:
            return None
        if node.kind in ("board", "registry", "doc", "letter", "logmonth"):
            return node.rel
        return None

    def _copy_selection(self):
        try:
            s = self.text.get("sel.first", "sel.last")
        except tk.TclError:
            return
        self._copy_text(s, "已复制选中文字")

    def _text_ctx_menu(self, e):
        """文档区右键：复制选中文字 / 复制本页 Markdown 原文 / 复制路径 / 刷新。"""
        items = []
        try:
            has_sel = bool(self.text.tag_ranges("sel"))
        except tk.TclError:
            has_sel = False
        if has_sel:
            items.append(("复制选中文字", self._copy_selection))
            items.append(None)
        rel = self._current_file_rel()
        if rel is not None:
            items.append(("复制本页 Markdown 原文", lambda r=rel: self._copy_raw(r)))
            items.append(("复制路径", lambda r=rel: self._copy_text(self._abs_of(r), "已复制路径")))
            items.append(None)
        items.append(("刷新", self.manual_refresh))
        self._popup_menu(e, items)

    def _begin_new_doc(self, parent_rel: str = ""):
        """在指定文件夹（空 = 数据目录根）下新建一个空 .md 文档。只建空骨架，不覆盖已有文件。"""
        if self.data_dir is None or not self.data_dir.is_dir():
            return
        where = parent_rel.replace("/", "\\") if parent_rel else "数据目录"
        raw = simpledialog.askstring(
            "新建文档",
            f"在「{where}」下新建 Markdown 文档\n填文件名（可省略 .md），例如：备忘.md",
            parent=self.root,
        )
        if raw is None:
            return
        name = raw.strip()
        if not name:
            return
        if any(ch in name for ch in '/\\:*?"<>|') or ".." in name:
            messagebox.showwarning("文件名不对", '只填文件名，不要带路径或符号 \\ / : * ? " < > |。', parent=self.root)
            return
        if not name.lower().endswith(".md"):
            name += ".md"
        rel = (parent_rel + "/" if parent_rel else "") + name
        p = self.data_dir.joinpath(*rel.split("/"))
        if p.exists():
            if p.is_file():
                self._expand_to(rel)
                self._save_expanded()
                self._rebuild_nav()
                self.show_view(rel)
            else:
                messagebox.showwarning("同名文件夹", f"这里已经有一个叫「{name}」的文件夹了，换个文件名吧。", parent=self.root)
            return
        try:
            p.write_text(f"# {name[:-3]}\n\n", encoding="utf-8", newline="\n")
        except OSError as exc:
            messagebox.showerror(
                "没建成", f"没能在下面这个位置新建文档：\n{p}\n\n{type(exc).__name__}: {exc}", parent=self.root
            )
            return
        self._expand_to(rel)
        self._save_expanded()
        self.current = rel
        self.reload(keep_scroll=False)

    def _node_title_sub(self) -> tuple[str, str]:
        """当前选中节点 → 顶部大标题 + 小副标题。"""
        if self._search_open:
            res = self._search_last or {}
            sub = "全库搜索 · 文件名 + 正文"
            if self._search_needle and res:
                sub += f" · {res.get('file_count', 0)} 个文件 / {res.get('hit_count', 0)} 处"
            return "搜索", sub
        rel = self.current
        if rel == "@graph":
            return VIEW_INFO["graph"]
        node = self._node_by_rel(rel)
        if node is None:
            return "", ""
        kind = node.kind
        if kind in ("board", "registry", "mail", "read", "logs"):
            return VIEW_INFO[kind]
        disp_rel = rel.replace("/", "\\")
        if kind == "doc":
            return node.label, f"文档 · {disp_rel} · Markdown"
        if kind == "folder":
            return node.label, f"文件夹 · {disp_rel} · {len(node.children)} 项"
        if kind in ("mailbox", "lane", "readbox", "readlane"):
            parts = rel.split("/")
            top, box = parts[0], parts[1]
            lane = parts[2] if len(parts) > 2 else ""
            disp, _idx = self._resolve_box(box)
            if top == data.MAIL_DIR:
                n = len(self._pending_under(rel))
                sub = f"信箱 · {disp} · {lane} · {n} 封待读" if lane else f"信箱 · {disp} · {n} 封待读"
            else:
                n = len(self._read_under(rel))
                sub = f"已读存档 · {disp} · {lane} · {n} 封" if lane else f"已读存档 · {disp} · {n} 封"
            return (lane or disp or node.label), sub
        if kind == "letter":
            l = self._find_letter(rel)
            if l is not None:
                direction = (l.sender or "?") + (" → " + l.receiver if l.receiver else "")
                return (l.subject or l.file), (direction + " · " + l.time).strip(" ·")
            return node.label, f"信件 · {disp_rel}"
        if kind == "logmonth":
            m = next((x for x in (self.data.logs if self.data else []) if x.month == node.label), None)
            return node.label, f"日志 · {len(m.entries) if m else 0} 条 · 新的在上"
        return node.label, disp_rel

    def _show_view_meta(self):
        if self.settings_open:
            self.title_lbl.config(text="设置")
            self.sub_lbl.config(text="数据目录 · Agent 配色 · 功能 · 主题色 · 外观")
        else:
            title, sub = self._node_title_sub()
            self.title_lbl.config(text=title)
            self.sub_lbl.config(text=sub)
        for k, r in self.navs.items():
            want = (not self.settings_open) and (not self._search_open) and k == self.current
            if r.active != want:
                r.active = want
                self._nav_paint_row(r)
        self._paint_settings_btn()

    def _count_for(self, node) -> str:
        """侧栏一行右侧的小计数（节 / 项 / 待读 / 封 / 条 / 点）。"""
        d = self.data
        if d is None or node is None:
            return ""
        rel = node.rel
        if rel == "@graph":
            try:
                return f"{len(graph_mod.build_graph(d, self.agents).nodes)} 点"
            except Exception:
                return ""
        k = node.kind
        if k == "board":
            return f"{len(d.sections)} 节"
        if k == "registry":
            return f"{len(d.topics)} 项"
        if k in ("mail", "mailbox", "lane"):
            return f"{len(self._pending_under(rel))} 待读"
        if k in ("read", "readbox", "readlane"):
            return f"{len(self._read_under(rel))} 封"
        if k == "logs":
            return f"{d.log_count} 条"
        if k == "logmonth":
            m = next((x for x in d.logs if x.month == node.label), None)
            return f"{len(m.entries) if m else 0} 条"
        return ""

    def _update_nav_counts(self):
        """刷新侧栏每行的计数；有变化才整栏重画（重画很快）。"""
        if not self.navs:
            return
        changed = False
        for r in self.navs.values():
            text = self._count_for(r.node)
            if text != r.count:
                r.count = text
                changed = True
        if changed:
            self._nav_draw_all()

    # ---------------- 设置页 ----------------

    def _leave_settings(self):
        if self.settings_frame is not None and (self.settings_open or self.settings_frame.winfo_ismapped()):
            self.settings_frame.pack_forget()
            self.card.pack(fill="both", expand=True)
        self.settings_open = False

    def open_settings(self):
        if self.settings_open:
            return
        self.settings_open = True
        if self._search_open:
            self._search_open = False
            self._search_prev = None
        self._hide_search_visual()
        self._hide_find_visual()
        if self.settings_frame is None:
            self.settings_frame = tk.Frame(self.holder, highlightthickness=1, bd=0)
        self.card.pack_forget()
        self.settings_frame.pack(fill="both", expand=True)
        self._settings_canvas = None
        self._refresh_settings()
        self._show_view_meta()

    def close_settings(self):
        self._leave_settings()
        self._show_view_meta()
        self.render(keep_scroll=False)

    def _mk_btn(self, parent, text, command, primary=False, padx=12, pady=5) -> FlatButton:
        b = FlatButton(parent, text, command, self.fonts, padx=self.S(padx), pady=self.S(pady))
        if primary:
            b.style(self.pal["accent"], self.pal["accent_fg"], self.pal["accent"], self.pal["accent"])
        else:
            b.style(self.pal["panel"], self.pal["ink2"], self.pal["panel_hover"], self.pal["line"])
        return b

    def _refresh_settings(self):
        sf = self.settings_frame
        if sf is None:
            return
        pal, f, S = self.pal, self.fonts, self.S
        # 记住滚动位置（改 agent 颜色/新增后重建内容时不跳回顶部）
        frac = 0.0
        old_cv = getattr(self, "_settings_canvas", None)
        try:
            if old_cv is not None and old_cv.winfo_exists():
                frac = old_cv.yview()[0]
        except tk.TclError:
            frac = 0.0
        sf.configure(bg=pal["panel"], highlightbackground=pal["line"], highlightcolor=pal["line"])
        for ch in sf.winfo_children():
            ch.destroy()

        # 底栏固定在最下面（不随内容滚走）
        foot = tk.Frame(sf, bg=pal["panel"])
        foot.pack(side="bottom", fill="x", padx=S(30), pady=(S(8), S(14)))
        tk.Label(
            foot,
            text=f"v{__version__} · 资料留在本地数据目录，不进代码仓库；除「新建」「新建文档」外不改动文件",
            font=f["small"],
            fg=pal["muted"],
            bg=pal["panel"],
            anchor="w",
        ).pack(side="left")
        self._mk_btn(foot, "完成", self.close_settings, primary=True, padx=18, pady=5).pack(side="right")
        tk.Frame(sf, bg=pal["line"], height=1).pack(side="bottom", fill="x")

        # 中间可滚动区域
        holder = tk.Frame(sf, bg=pal["panel"])
        holder.pack(side="top", fill="both", expand=True, padx=(S(30), S(10)), pady=(S(16), 0))
        cv = tk.Canvas(holder, bg=pal["panel"], highlightthickness=0, bd=0, takefocus=0)

        def _scroll_cmd(*args):
            # 滚动条拖/点也夹住边界；内容比视口矮时不滚（保持贴顶）
            try:
                bbox = cv.bbox("all")
                content_h = (bbox[3] - bbox[1]) if bbox else 0
                if content_h <= max(1, cv.winfo_height()):
                    cv.yview_moveto(0.0)
                    return
                cv.yview(*args)
                self._settings_clamp_scroll(cv)
            except tk.TclError:
                pass

        sb = ttk.Scrollbar(holder, orient="vertical", command=_scroll_cmd, style="Area.Vertical.TScrollbar")
        cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        cv.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(cv, bg=pal["panel"])
        win = cv.create_window((0, 0), window=inner, anchor="nw")

        def _fit_region(_e=None):
            try:
                bbox = cv.bbox("all")
                content_h = (bbox[3] - bbox[1]) if bbox else 0
                view_h = max(1, cv.winfo_height())
                width = max(1, cv.winfo_width())
                # 内容放得下时把滚动区域撑满视口：避免 Tk 在内容比视口矮时仍能把内容往上滚出空白
                if content_h <= view_h:
                    cv.configure(scrollregion=(0, 0, width, view_h))
                    cv.yview_moveto(0.0)
                else:
                    cv.configure(scrollregion=(0, 0, width, content_h))
                    self._settings_clamp_scroll(cv)
            except tk.TclError:
                pass

        def _on_inner(_e=None):
            _fit_region()

        def _on_cv(e=None):
            try:
                cv.itemconfigure(win, width=e.width if e is not None else cv.winfo_width())
            except tk.TclError:
                pass
            _fit_region()

        inner.bind("<Configure>", _on_inner)
        cv.bind("<Configure>", _on_cv)
        self._settings_canvas = cv

        wrap = tk.Frame(inner, bg=pal["panel"])
        wrap.pack(fill="x", padx=(0, S(20)), pady=(S(6), S(16)))

        def section(title, first=False):
            row = tk.Frame(wrap, bg=pal["panel"])
            row.pack(fill="x", pady=(S(0) if first else S(20), S(6)))
            tk.Label(row, text=title, font=f["sub_bold"], fg=pal["muted"], bg=pal["panel"], anchor="w").pack(side="left")
            return row

        # ---- 数据目录 ----
        row = section("数据目录", first=True)
        self._mk_btn(row, "新建…", self.new_area, padx=10, pady=3).pack(side="right")
        self._mk_btn(row, "打开…", self.choose_dir, padx=10, pady=3).pack(side="right", padx=(0, S(8)))
        if self.data_dir is not None:
            path_text = str(self.data_dir)
            hint = "「新建…」选空文件夹自动生成骨架；「打开…」换别的目录（选到空文件夹也会自动新建）。"
        else:
            path_text = "还没有选择数据目录"
            hint = "点「新建…」选一个空文件夹自动生成整套文档骨架，或点「打开…」选已有目录。"
        tk.Label(wrap, text=path_text, font=f["bold"], fg=pal["ink"], bg=pal["panel"], anchor="w", justify="left", wraplength=S(760)).pack(fill="x")
        tk.Label(wrap, text=hint, font=f["small"], fg=pal["muted"], bg=pal["panel"], anchor="w", justify="left", wraplength=S(760)).pack(fill="x", pady=(S(2), 0))

        # ---- Agent 配色 ----
        row = section("Agent 配色")
        self._mk_btn(row, "＋ 新增 Agent", self._add_agent, padx=10, pady=3).pack(side="right")
        tk.Label(
            wrap,
            text="每行：色块 · 正式大名 · 匹配词（逗号分隔）· 移除。名称写正式大名（DeepSeek Harness / WorkBuddy）；DSH、Kai、阿深是自称或简称，放匹配词里就行。公告板 / 登记表 / 信箱 / 日志按「开头的身份词」认人，名字和关系图谱节点都跟着用这个颜色；点色块改颜色，改完立即生效。",
            font=f["small"], fg=pal["muted"], bg=pal["panel"], anchor="w", justify="left", wraplength=S(760),
        ).pack(fill="x", pady=(0, S(6)))
        agents_box = tk.Frame(wrap, bg=pal["panel"])
        agents_box.pack(fill="x")
        for i, ag in enumerate(self.agents):
            self._agent_row(agents_box, i, ag)

        # ---- 功能 ----
        row = section("功能")
        g_on = self.graph_enabled
        gb = FlatButton(
            row,
            "关系图谱：已开启" if g_on else "关系图谱：已关闭",
            lambda: self.set_graph_enabled(not self.graph_enabled),
            self.fonts, padx=S(12), pady=S(3),
        )
        if g_on:
            gb.style(pal["accent_soft"], pal["accent"], pal["accent_soft"], pal["accent"])
        else:
            gb.style(pal["panel"], pal["ink2"], pal["panel_hover"], pal["line"])
        gb.pack(side="left")
        tk.Label(
            wrap,
            text="关系图谱默认关闭，按需打开。打开后左侧出现「关系图谱」入口（点 = 对话线，线 = 联系）；关着时不显示、也不在后台推导。",
            font=f["small"], fg=pal["muted"], bg=pal["panel"], anchor="w", justify="left", wraplength=S(760),
        ).pack(fill="x", pady=(S(6), 0))

        # ---- 外观 ----
        row = section("外观")
        for mode, label in (("auto", "自动"), ("light", "浅色"), ("dark", "深色")):
            b = FlatButton(row, label, lambda m=mode: self.set_theme(m), self.fonts, padx=S(12), pady=S(3))
            if self.theme_mode == mode:
                b.style(pal["accent_soft"], pal["accent"], pal["accent_soft"], pal["accent"])
            else:
                b.style(pal["panel"], pal["ink2"], pal["panel_hover"], pal["line"])
            b.pack(side="left", padx=(S(8), 0))
        tk.Label(wrap, text="主题「自动」= 跟随 Windows 应用深浅色。", font=f["small"], fg=pal["muted"], bg=pal["panel"], anchor="w").pack(fill="x", pady=(S(6), 0))
        tk.Label(
            wrap,
            text="字号：Ctrl + 放大、Ctrl - 缩小、Ctrl 0 还原（Ctrl + 滚轮也行）；改完会记住。",
            font=f["small"], fg=pal["muted"], bg=pal["panel"], anchor="w", justify="left", wraplength=S(760),
        ).pack(fill="x", pady=(S(6), 0))

        # ---- 主题色 ----
        row = section("主题色")
        swatch = FlatButton(row, "■  选择主题色", self._pick_accent, self.fonts, padx=S(12), pady=S(3))
        swatch.style(pal["accent_soft"], pal["accent"], pal["sel"], pal["accent"])
        swatch.pack(side="left")
        tk.Label(
            row,
            text=f"当前 {pal.get('accent', '')}" + ("（默认橙色）" if not self.accent else "（自定义）"),
            font=f["small"], fg=pal["muted"], bg=pal["panel"], anchor="w",
        ).pack(side="left", padx=(S(8), 0))
        if self.accent:
            self._mk_btn(row, "恢复默认橙色", lambda: self.set_accent(""), padx=10, pady=3).pack(side="right")
        tk.Label(
            wrap,
            text="选中项、链接、主按钮、「●」圆点等强调色会一起换；浅色 / 深色主题会自动调好对比度，太浅或太暗时自动压深 / 提亮。",
            font=f["small"], fg=pal["muted"], bg=pal["panel"], anchor="w", justify="left", wraplength=S(760),
        ).pack(fill="x", pady=(S(6), 0))

        # 内容重建完后再恢复滚动位置（内容不够高时 _fit_region 会归零）
        try:
            self.root.update_idletasks()
            _fit_region()
            if frac:
                cv.yview_moveto(frac)
                self._settings_clamp_scroll(cv)
        except tk.TclError:
            pass

    def _agent_row(self, parent, i: int, ag: dict):
        pal, f, S = self.pal, self.fonts, self.S
        row = tk.Frame(parent, bg=pal["panel"])
        row.pack(fill="x", pady=S(3))

        sw = FlatButton(row, "■", lambda idx=i: self._pick_agent_color(idx), self.fonts, padx=S(8), pady=S(2))
        sw.style(pal["panel"], ag.get("color", "#475569"), pal["panel_hover"], pal["line"])
        sw.pack(side="left")

        name_var = tk.StringVar(value=ag.get("name", ""))
        name_ent = tk.Entry(
            row, textvariable=name_var, font=f["sub_bold"], width=18,
            bg=pal["panel_hover"], fg=agents_mod.text_on(ag.get("color", "#475569"), theme.resolve(self.theme_mode) == "dark"), insertbackground=pal["ink"],
            relief="flat", highlightthickness=1, highlightbackground=pal["line"], highlightcolor=pal["accent"],
        )
        name_ent.pack(side="left", padx=(S(8), S(6)), ipady=S(3))

        alias_var = tk.StringVar(value=", ".join(ag.get("aliases") or []))
        alias_ent = tk.Entry(
            row, textvariable=alias_var, font=f["sub"], width=34,
            bg=pal["panel_hover"], fg=pal["ink2"], insertbackground=pal["ink"],
            relief="flat", highlightthickness=1, highlightbackground=pal["line"], highlightcolor=pal["accent"],
        )
        alias_ent.pack(side="left", padx=(0, S(6)), ipady=S(3))

        def commit_name(_e=None, idx=i, v=name_var):
            self._rename_agent(idx, v.get())

        def commit_alias(_e=None, idx=i, v=alias_var):
            self._set_agent_aliases(idx, v.get())

        name_ent.bind("<Return>", commit_name)
        name_ent.bind("<FocusOut>", commit_name)
        alias_ent.bind("<Return>", commit_alias)
        alias_ent.bind("<FocusOut>", commit_alias)

        if len(self.agents) > 1:
            self._mk_btn(row, "移除", lambda idx=i: self._remove_agent(idx), padx=10, pady=2).pack(side="right")

    # ---------------- 开始页 / 数据目录不见了 / 示例模板 ----------------

    def _build_home(self):
        pal, f, S = self.pal, self.fonts, self.S
        if self._home_frame is None:
            self._home_frame = tk.Frame(self.card, bg=pal["panel"])
        fr = self._home_frame
        for ch in fr.winfo_children():
            ch.destroy()
        fr.configure(bg=pal["panel"])
        wrap = tk.Frame(fr, bg=pal["panel"])
        wrap.pack(expand=True, fill="x", padx=S(56), pady=S(28))
        if self._home_mode == "missing":
            heading = "找不到之前的数据目录"
            msg = (
                f"{self._home_missing or ''}\n"
                "可能被移动、重命名、删除了，或者 U 盘 / 网盘还没连上。\n"
                "资料不会丢：找到那个文件夹后，用下面的「打开已有资料…」选它就行。"
            )
        else:
            heading = "交接台"
            msg = (
                "一个本地文件夹的总状态窗口：公告板、登记表、协议、信箱、已读、日志都在里面。\n"
                "资料只放在你选的本地文件夹，不进代码仓库、不上传；平时只读，只有新建时才会生成骨架。"
            )
        tk.Label(wrap, text=heading, font=f["h1"], fg=pal["ink"], bg=pal["panel"], anchor="w").pack(fill="x")
        tk.Label(
            wrap, text=msg, font=f["body"], fg=pal["muted"], bg=pal["panel"],
            anchor="w", justify="left", wraplength=S(600), pady=S(10),
        ).pack(fill="x")

        def action(btn_text, desc, cmd, primary=False):
            row = tk.Frame(wrap, bg=pal["panel"])
            row.pack(fill="x", pady=S(4))
            self._mk_btn(row, btn_text, cmd, primary=primary, padx=16, pady=7).pack(side="left")
            tk.Label(
                row, text=desc, font=f["small"], fg=pal["muted"], bg=pal["panel"], anchor="w", justify="left",
            ).pack(side="left", padx=(S(14), 0))

        action("打开已有资料…", "选一个里面有 公告板.md / 登记表.md 的文件夹", self.choose_dir, primary=True)
        action("新建一套资料…", "选一个空文件夹，自动生成整套文档骨架", self.new_area)
        action("用示例看看", "用示例模板生成到本机，先看配色和结构（之后可以换掉）", self.open_demo)
        tk.Label(
            wrap,
            text="选一次就会记住，以后打开直接进入。左下角「设置」里可以随时更换数据目录、改 Agent 配色、外观和主题色。",
            font=f["small"], fg=pal["muted"], bg=pal["panel"], anchor="w", justify="left", wraplength=S(600),
        ).pack(fill="x", pady=(S(12), 0))

    def _show_home(self, mode: str, missing: Path | None = None):
        if self._search_open:
            self._search_open = False
            self._search_prev = None
        self._hide_search_visual()
        if self._find_open:
            self.close_find()
        else:
            self._hide_find_visual()
        if self.graph_frame is not None:
            try:
                self.graph_frame.grid_remove()
            except tk.TclError:
                pass
        self._home_mode = mode
        self._home_missing = missing
        self._build_home()
        try:
            self.text.grid_remove()
            self.vbar.grid_remove()
            self._home_frame.grid(row=0, column=0, sticky="nsew")
            self._home_frame.lift()
        except tk.TclError:
            pass
        if mode == "missing":
            self.title_lbl.config(text="数据目录不见了")
            self.sub_lbl.config(text=f"找不到：{missing}" if missing else "找不到之前的数据目录")
        else:
            self.title_lbl.config(text="开始")
            self.sub_lbl.config(text="先选一个数据目录；第一次用可以先「用示例看看」")
        for r in self.navs.values():
            if r.active:
                r.active = False
                self._nav_paint_row(r)
        self._paint_settings_btn()

    def _hide_home(self):
        if self._home_mode is None and self._home_frame is None:
            return
        self._home_mode = None
        self._home_missing = None
        if self._home_frame is not None:
            try:
                self._home_frame.grid_remove()
            except tk.TclError:
                pass
        try:
            self.text.grid()
            self.vbar.grid()
        except tk.TclError:
            pass

    def open_demo(self):
        """开始页的「用示例看看」：在 %APPDATA%\\PublicArea\\示例资料 用示例模板建一套并打开（不记住为默认目录）。"""
        demo = config.config_path().parent / "示例资料"
        try:
            if not data.looks_like_public_area(demo):
                demo.mkdir(parents=True, exist_ok=True)
                scaffold.create_area(demo, members=scaffold.DEFAULT_MEMBERS, template=True)
        except Exception as exc:
            messagebox.showerror(
                "示例建不了",
                f"没能在下面这个位置生成示例：\n{demo}\n\n{type(exc).__name__}: {exc}",
                parent=self.root,
            )
            return
        try:
            if not (self.cfg.get("agents_by_dir") or {}).get(layout.dir_key(demo)):
                new_agents = agents_mod.ensure_agents_for(
                    agents_mod.normalize_agents(None), scaffold.DEFAULT_MEMBERS, fresh_defaults=True
                )
                layout.set_agents_for(self.cfg, demo, new_agents)
                config.save_config(self.cfg)
        except Exception:
            pass
        self._set_data_dir(demo, save=False)

    # ---------------- 数据与刷新 ----------------

    def show_view(self, key: str):
        if key not in self.navs:
            return
        if self._search_open:
            self._search_open = False
            self._search_prev = None
            self._hide_search_visual()
        if not self.settings_open and key == self.current:
            return
        self.current = key
        self._leave_settings()
        self._show_view_meta()
        self.render(keep_scroll=False)

    def _suggest_dir(self) -> Path:
        """选文件夹对话框的起始目录：当前数据目录附近，否则「文档 / 桌面 / 主目录」。"""
        if self.data_dir is not None:
            if self.data_dir.is_dir():
                return self.data_dir
            if self.data_dir.parent.is_dir():
                return self.data_dir.parent
        for cand in (config.DEFAULT_SUGGEST, Path.home() / "Desktop", Path.home()):
            if cand.is_dir():
                return cand
        return Path.home()

    def choose_dir(self, initial=None) -> bool:
        """选一个文件夹：已有资料直接打开；空文件夹自动新建一套。"""
        init = Path(initial) if initial is not None else self._suggest_dir()
        chosen = filedialog.askdirectory(
            parent=self.root,
            initialdir=str(init),
            mustexist=True,
            title="打开数据目录（已有资料直接打开；空文件夹会自动新建）",
        )
        if not chosen:
            return False
        self._adopt_dir(Path(chosen))
        return True

    def new_area(self, initial=None) -> None:
        """新建：选一个空文件夹，自动生成整套文档骨架。"""
        init = Path(initial) if initial is not None else self._suggest_dir()
        chosen = filedialog.askdirectory(
            parent=self.root,
            initialdir=str(init),
            mustexist=True,
            title="新建：选一个空文件夹（会自动生成 公告板 / 登记表 / 协议 / 信箱 / 日志）",
        )
        if not chosen:
            return
        p = Path(chosen)
        if data.looks_like_public_area(p):
            if messagebox.askyesno(
                "已经是数据目录",
                f"{p}\n\n里面已经是一套现成的资料了，没有改动任何文件。\n直接打开它吗？",
                parent=self.root,
            ):
                self._set_data_dir(p, save=True)
            return
        self._adopt_dir(p)

    def _ask_members(self, folder: str) -> tuple[str, str, bool] | None:
        """新建骨架前问两位协作者的名字与起步方式（空白 / 示例模板）；取消返回 None。"""
        pal, f, S = self.pal, self.fonts, self.S
        dlg = tk.Toplevel(self.root)
        dlg.title("新建 · 协作者与起步方式")
        dlg.configure(bg=pal["panel"])
        dlg.transient(self.root)
        dlg.resizable(False, False)
        out: dict[str, tuple[str, str, bool] | None] = {"v": None}

        tk.Label(
            dlg, text=f"在「{folder}」新建一套资料", font=f["h2"],
            fg=pal["ink"], bg=pal["panel"], anchor="w",
        ).pack(fill="x", padx=S(20), pady=(S(16), S(4)))
        tk.Label(
            dlg,
            text="填两位协作者的名字：写进公告板小节、登记表和信箱文件夹，并按名字自动配色"
                 "（名字会立刻有颜色；以后可在设置页改颜色/改名）。",
            font=f["small"], fg=pal["muted"], bg=pal["panel"],
            anchor="w", justify="left", wraplength=S(460),
        ).pack(fill="x", padx=S(20))

        form = tk.Frame(dlg, bg=pal["panel"])
        form.pack(fill="x", padx=S(20), pady=(S(12), S(4)))
        entries: list[tk.Entry] = []
        for label, default in (("协作者 1", scaffold.DEFAULT_MEMBERS[0]), ("协作者 2", scaffold.DEFAULT_MEMBERS[1])):
            row = tk.Frame(form, bg=pal["panel"])
            row.pack(fill="x", pady=S(4))
            tk.Label(
                row, text=label, font=f["small_bold"], fg=pal["muted"], bg=pal["panel"],
                width=9, anchor="w",
            ).pack(side="left")
            ent = tk.Entry(
                row, font=f["body"], bg=pal["bg"], fg=pal["ink"], insertbackground=pal["ink"],
                relief="flat", highlightthickness=1, highlightbackground=pal["line"],
                highlightcolor=pal["accent"], width=26,
            )
            ent.insert(0, default)
            ent.pack(side="left", fill="x", expand=True, ipady=S(4))
            entries.append(ent)

        # 起步方式：空白骨架（自己搭） / 示例模板（带示例话题、示例信，打开就能看到效果）
        tk.Label(
            form, text="起步方式", font=f["small_bold"], fg=pal["muted"], bg=pal["panel"], anchor="w",
        ).pack(fill="x", pady=(S(10), S(2)))
        tpl_var = tk.StringVar(value="blank")
        for val, txt in (
            ("blank", "空白：自己搭 —— 只生成骨架（公告板 / 登记表 / 协议 / 信箱 / 日志）"),
            ("tpl", "示例模板 —— 另带 2 条示例话题、1 封示例信、示例日志，方便先看效果，之后可删"),
        ):
            rb = tk.Radiobutton(
                form, text=txt, variable=tpl_var, value=val, font=f["small"], fg=pal["ink"],
                bg=pal["panel"], activebackground=pal["panel"], activeforeground=pal["ink"],
                selectcolor=pal["panel_hover"], highlightthickness=0, bd=0,
                anchor="w", justify="left", wraplength=S(470),
            )
            rb.pack(fill="x", pady=S(1))

        err = tk.Label(dlg, text="", font=f["small"], fg=pal["warn"], bg=pal["panel"], anchor="w")
        err.pack(fill="x", padx=S(20), pady=(S(4), 0))

        def ok(_=None):
            m1 = entries[0].get().strip()
            m2 = entries[1].get().strip()
            if not m1 or not m2:
                err.config(text="两个名字都要填")
                return
            if m1 == m2:
                err.config(text="两位协作者的名字不能相同")
                return
            if any(ch in m for m in (m1, m2) for ch in '\\/:*?"<>|'):
                err.config(text='名字里不能有 \\ / : * ? " < > |')
                return
            out["v"] = (m1, m2, tpl_var.get() == "tpl")
            dlg.destroy()

        def cancel(_=None):
            dlg.destroy()

        btns = tk.Frame(dlg, bg=pal["panel"])
        btns.pack(fill="x", padx=S(20), pady=(S(8), S(16)))
        self._mk_btn(btns, "取消", cancel, padx=14, pady=4).pack(side="right")
        self._mk_btn(btns, "新建", ok, primary=True, padx=14, pady=4).pack(side="right", padx=(0, S(8)))

        dlg.bind("<Return>", ok)
        dlg.bind("<Escape>", cancel)
        dlg.protocol("WM_DELETE_WINDOW", cancel)
        dlg.update_idletasks()
        w, h = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
        x = self.root.winfo_rootx() + max(0, (self.root.winfo_width() - w) // 2)
        y = self.root.winfo_rooty() + max(0, (self.root.winfo_height() - h) // 3)
        dlg.geometry(f"+{x}+{y}")
        try:
            dlg.grab_set()
            entries[0].focus_set()
            entries[0].select_range(0, "end")
        except tk.TclError:
            pass
        self.root.wait_window(dlg)
        return out["v"]

    def _adopt_dir(self, p: Path) -> None:
        """采用一个目录：已有资料就打开，空文件夹就新建骨架，否则提示、不写入。"""
        if not p.is_dir():
            messagebox.showwarning("目录不存在", f"找不到这个文件夹：\n{p}", parent=self.root)
            return
        if data.looks_like_public_area(p):
            self._set_data_dir(p, save=True)
            return
        if scaffold.is_empty_dir(p):
            ans = self._ask_members(p.name or str(p))
            if ans is None:
                return
            m1, m2, use_template = ans
            members = (m1, m2)
            try:
                scaffold.create_area(p, members=members, template=use_template)
            except (OSError, ValueError) as exc:
                messagebox.showerror(
                    "新建失败",
                    f"没能在下面这个文件夹里创建文档骨架：\n{p}\n\n{type(exc).__name__}: {exc}",
                    parent=self.root,
                )
                return
            # 新建骨架的成员名单只存给这个新目录并自动配色，不污染其它数据目录的 agent 名单
            new_agents = agents_mod.ensure_agents_for(
                agents_mod.normalize_agents(None), members, fresh_defaults=True
            )
            layout.set_agents_for(self.cfg, p, new_agents)
            self._set_data_dir(p, save=True)
            return
        messagebox.showwarning(
            "这个文件夹不行",
            "这个文件夹既不是空的，里面也没有找到 公告板.md / 登记表.md。\n"
            "为了不动到已有文件，软件不会往这里写任何东西。\n\n"
            "· 想新建：选一个空文件夹（可在选择框里点「新建文件夹」）\n"
            "· 想打开已有目录：选里面有 公告板.md 的目录",
            parent=self.root,
        )

    def _set_data_dir(self, p: Path, save: bool = False):
        self.data_dir = Path(p)
        self.missing_dir = None
        if save:
            self.cfg["data_dir"] = str(self.data_dir)
            config.save_config(self.cfg)
        self.expanded = layout.get_expanded(self.cfg, self.data_dir)
        self.current = ""
        self.tree = []
        self._reset_graph_state()
        self._leave_settings()
        # 换目录 = 换该目录自己的 agent 名单/配色
        self.agents = layout.get_agents_for(self.cfg, self.data_dir)
        self._apply_tags()
        self.known_letters = set()
        self.open_letters = set()
        self.sig = None
        self._ensure_current()
        self._rebuild_nav()
        self._show_view_meta()
        self.reload(keep_scroll=False)

    def set_theme(self, mode: str):
        if mode not in theme.THEME_MODES:
            return
        changed = mode != self.theme_mode
        self.theme_mode = mode
        self.cfg["theme"] = mode
        config.save_config(self.cfg)
        if changed:
            self.pal = theme.palette(mode, self.accent)
            self._style()
        if self.settings_open:
            self._refresh_settings()
        elif changed:
            self.render(keep_scroll=True)

    def set_accent(self, color):
        """改主题色；传空 / 非法值 = 恢复默认橙色。"""
        new = theme.normalize_accent(color)
        if new == self.accent:
            return
        self.accent = new
        self.cfg["accent"] = new
        config.save_config(self.cfg)
        self.pal = theme.palette(self.theme_mode, self.accent)
        self._style()
        if self.settings_open:
            self._refresh_settings()
        else:
            self.render(keep_scroll=True)

    def _pick_accent(self):
        cur = self.pal.get("accent", "#c2410c")
        try:
            _rgb, chosen = colorchooser.askcolor(color=cur, title="选择主题色", parent=self.root)
        except tk.TclError:
            return
        if not chosen:
            return
        self.set_accent(chosen)

    def set_graph_enabled(self, on: bool):
        """设置里的「关系图谱」开关：关着时左侧不出现图谱入口，打开后在树末尾显示。"""
        on = bool(on)
        if on == self.graph_enabled:
            return
        self.graph_enabled = on
        self.cfg["graph_enabled"] = on
        config.save_config(self.cfg)
        if not on:
            if self.current == "@graph":
                self.current = ""
            self._reset_graph_state()
        self._ensure_current()
        self._rebuild_nav()
        self._update_chrome()
        self._show_view_meta()
        if self.settings_open:
            self._refresh_settings()
        else:
            self.render(keep_scroll=False)

    def manual_refresh(self):
        if self.data_dir is None:
            return
        self.reload(keep_scroll=True)

    def reload(self, keep_scroll: bool = True):
        if self.data_dir is None:
            self.data = None
            self.error = None
            self.sig = ()
            self.sync_kind = "idle"
            self.tree = []
            self._rebuild_nav()
            self._update_chrome()
            self.render(keep_scroll=False)
            return
        if not self.data_dir.is_dir():
            # 数据目录被移走 / 删除 / 盘没连上：显示提示页，目录回来会自动恢复
            self.data = None
            self.error = None
            self.sig = ()
            self.sync_kind = "missing"
            self.tree = []
            self._rebuild_nav()
            self._update_chrome()
            self.render(keep_scroll=False)
            return

        try:
            d = data.load(self.data_dir)
        except Exception as exc:  # 文件正被写入等，下一轮监听或手动刷新会重试
            self.error = f"{type(exc).__name__}: {exc}"
            self.data = None
            try:
                self.sig = data.signature(self.data_dir)
            except Exception:
                self.sig = None
            self.sync_kind = "err"
            self._update_chrome()
            self.render(keep_scroll=False)
            return

        self.error = None
        self.data = d
        self.sig = data.signature(self.data_dir)

        # 同步目录树（文件夹/文件增删改名都会反映）
        self.tree = tree.build_tree(self.data_dir)
        valid_dirs = {n.rel for n in tree.flatten(self.tree) if n.is_dir}
        if not self.expanded <= valid_dirs:
            self.expanded &= valid_dirs
            self._save_expanded()
        self._ensure_current()
        self._rebuild_nav()

        # 新来的待读信默认展开
        for l in d.pending:
            if l.key not in self.known_letters:
                self.known_letters.add(l.key)
                self.open_letters.add(l.key)
        for l in d.read:
            self.known_letters.add(l.key)

        self.sync_kind = "ok"
        self._update_chrome()
        self._show_view_meta()
        self.render(keep_scroll=keep_scroll)

    def _apply_brand(self):
        """左上角显示当前数据文件夹的名字（取不到就叫交接台）。"""
        name = ""
        if self.data_dir is not None:
            name = self.data_dir.name or str(self.data_dir)
        disp = name or "交接台"
        self.mark.config(text=(name[0] if name else "交"))
        shown = disp if len(disp) <= 9 else disp[:8] + "…"
        self.brand_title.config(text=shown)
        self.root.title(f"{name} · 交接台" if name else "交接台")

    def _update_chrome(self):
        self._update_nav_counts()
        self._apply_brand()
        if self.sync_kind == "ok":
            self.sync_lbl.config(text="● 已同步 " + time.strftime("%H:%M:%S"))
        elif self.sync_kind == "err":
            self.sync_lbl.config(text="● 读取失败，等待恢复")
        elif self.sync_kind == "missing":
            self.sync_lbl.config(text="● 数据目录不见了")
        else:
            self.sync_lbl.config(text="● 未连接")
        self._paint_sync()

    def _poll(self):
        try:
            if self.data_dir is not None:
                if self.data_dir.is_dir():
                    sig = data.signature(self.data_dir)
                    if sig != self.sig:
                        self.reload(keep_scroll=True)
                elif self.sync_kind != "missing":
                    self.reload(keep_scroll=False)
        except Exception:
            traceback.print_exc()
        self.root.after(POLL_MS, self._poll)

    # ---------------- 关系图谱 ----------------

    def _graph_active(self) -> bool:
        if getattr(self, "settings_open", False) or getattr(self, "_search_open", False):
            return False
        return bool(getattr(self, "graph_enabled", False) and getattr(self, "current", "") == "@graph")

    def _ensure_graph_ui(self):
        if self.graph_frame is not None:
            return
        pal = self.pal
        self.graph_frame = tk.Frame(self.card, bg=pal["panel"])
        self.graph_canvas = tk.Canvas(self.graph_frame, bg=pal["panel"], highlightthickness=0, bd=0)
        self.graph_canvas.pack(side="left", fill="both", expand=True)
        self.graph_canvas.bind("<ButtonPress-1>", self._graph_press)
        self.graph_canvas.bind("<B1-Motion>", self._graph_drag_motion)
        self.graph_canvas.bind("<ButtonRelease-1>", self._graph_release)
        self.graph_canvas.bind("<Motion>", self._graph_motion)
        self.graph_canvas.bind("<Double-Button-1>", self._graph_double)
        self.graph_canvas.bind("<MouseWheel>", self._graph_wheel)
        self.graph_canvas.bind("<Configure>", self._on_graph_configure)
        self.graph_canvas.bind("<Leave>", lambda e: self.graph_canvas and self.graph_canvas.config(cursor="arrow"))

    def _reset_graph_state(self):
        self._graph_pos = layout.get_graph_pos(self.cfg, self.data_dir) if self.data_dir is not None else {}
        self._graph_world = {}
        self._graph_key_of = {}
        self._gv_zoom = 1.0
        self._gv_pan = [0.0, 0.0]
        self._g_drag = None
        self._graph_sel = None
        self._detail_key = None
        self._cancel_graph_fit_anim()
        self._graph_fit_t = 0.0
        self._graph_fit_target = 0.0
        self._graph_fit_running = False
        self._graph_fit_on = False
        self._graph_detail_w = 0
        self._clear_graph_detail()

    # ---- 图谱视图动画：打开详情时整体等比缩小让位（不拉伸变形） ----

    def _cancel_graph_fit_anim(self):
        if self._graph_fit_job is not None:
            try:
                self.root.after_cancel(self._graph_fit_job)
            except tk.TclError:
                pass
            self._graph_fit_job = None

    def _set_graph_fit(self, on: bool):
        self._graph_fit_on = bool(on)
        target = 1.0 if on else 0.0
        if self._graph_fit_target == target and (
            abs(self._graph_fit_t - target) < 0.002
            or self._graph_fit_job is not None
            or self._graph_fit_running
        ):
            self._graph_fit_target = target
            return
        self._graph_fit_target = target
        if abs(self._graph_fit_t - target) < 0.002:
            self._cancel_graph_fit_anim()
            self._graph_fit_t = target
            return
        if self._graph_fit_job is None:
            self._graph_fit_job = self.root.after(15, self._graph_fit_tick)

    def _graph_fit_tick(self):
        self._graph_fit_job = None
        self._graph_fit_running = True
        try:
            d = self._graph_fit_target - self._graph_fit_t
            if abs(d) < 0.008:
                self._graph_fit_t = self._graph_fit_target
            else:
                self._graph_fit_t += d * 0.34
            if self._graph_active():
                self._draw_graph()
            if abs(self._graph_fit_target - self._graph_fit_t) >= 0.002:
                self._graph_fit_job = self.root.after(15, self._graph_fit_tick)
            else:
                self._graph_fit_t = self._graph_fit_target
                if self._graph_active():
                    self._draw_graph()
        finally:
            self._graph_fit_running = False

    def _on_graph_configure(self, _e):
        if self._graph_active():
            self._draw_graph()

    def _show_graph_ui(self, show: bool):
        if show:
            self._ensure_graph_ui()
            self.text.grid_remove()
            self.vbar.grid_remove()
            self.graph_frame.grid(row=0, column=0, sticky="nsew")
        else:
            if self.graph_frame is not None:
                self.graph_frame.grid_remove()
            self.text.grid()
            self.vbar.grid()

    def _clear_graph_detail(self):
        if self.graph_detail is not None:
            try:
                self.graph_detail.destroy()
            except tk.TclError:
                pass
        self.graph_detail = None
        self.graph_detail_text = None

    def _close_graph_detail(self):
        self._graph_sel = None
        self._detail_key = None
        self._clear_graph_detail()
        self._set_graph_fit(False)
        if self._graph_active():
            self._draw_graph()

    def _draw_graph(self):
        if not self._graph_active() or self.graph_canvas is None:
            return
        pal, f, S = self.pal, self.fonts, self.S
        cv = self.graph_canvas
        cv.delete("all")
        self._graph_nodes = []
        self._graph_edges = []
        d = self.data
        if d is None or self.error:
            self._graph = None
            self._gframe = None
            self._graph_reset_bb = None
            self._cancel_graph_fit_anim()
            self._graph_fit_t = 0.0
            self._graph_fit_target = 0.0
            self._graph_fit_on = False
            self._graph_detail_w = 0
            self._clear_graph_detail()
            w = cv.winfo_width() or S(500)
            h = cv.winfo_height() or S(360)
            cv.create_text(
                w / 2, h / 2,
                text="读取失败，暂时画不出图谱" if self.error else "还没有可显示的关系图谱",
                font=f["body"], fill=pal["muted"], justify="center",
            )
            return

        g = graph_mod.build_graph(d, self.agents)
        self._graph = g
        # 选中项若已不存在就清掉
        if self._graph_sel:
            kind, val = self._graph_sel
            if kind == "node" and not (0 <= val < len(g.nodes)):
                self._graph_sel = None
            elif kind == "edge" and g.edge(val[0], val[1]) is None:
                self._graph_sel = None

        W = cv.winfo_width()
        H = cv.winfo_height()
        if W < 40:
            W = S(520)
        if H < 40:
            H = S(380)

        # 左上角图例（只列出现在图里的 agent；名字用正式大名并上色）
        lx, ly = S(16), S(14)
        used = sorted({n.agent for n in g.nodes if n.agent >= 0})
        for ai in used:
            c = self._agent_color(ai)
            cv.create_oval(lx, ly, lx + S(9), ly + S(9), fill=c, outline=c)
            t = cv.create_text(
                lx + S(13), ly + S(4), anchor="w", text=self._agent_name(ai),
                font=f["small_bold"], fill=self._agent_fg(ai),
            )
            bb = cv.bbox(t)
            lx = (bb[2] if bb else lx + S(50)) + S(18)

        if not g.nodes:
            cv.create_text(
                W / 2, H / 2,
                text="登记表里还没有话题线\n在 登记表.md 里加一行话题（谁在管），这里会自动长出节点；\n信箱里的往来信会自动连成线",
                font=f["body"], fill=pal["muted"], justify="center",
            )
            self._gframe = None
            self._graph_reset_bb = None
            self._cancel_graph_fit_anim()
            self._graph_fit_t = 0.0
            self._graph_fit_target = 0.0
            self._graph_fit_on = False
            self._graph_detail_w = 0
            self._clear_graph_detail()
            return

        # ---- 世界坐标（0..1）→ 屏幕：基础铺满画布 + 缩放 / 平移；手动拖过的节点用记住的位置 ----
        base = graph_mod.layout_positions(g)
        self._graph_key_of = {}
        world: dict[str, tuple[float, float]] = {}
        for n in g.nodes:
            key = n.key or f"n{n.id}"
            self._graph_key_of[n.id] = key
            world[key] = self._graph_pos.get(key, base.get(n.id, (0.5, 0.5)))
        self._graph_world = world

        padx = S(74)
        top = S(56)
        bottom = S(70)
        x0, x1 = padx, max(padx + 10, W - padx)
        y0, y1 = top, max(top + 10, H - bottom)
        Cx, Cy = W / 2.0, H / 2.0
        z = self._gv_zoom
        panx, pany = self._gv_pan
        # 详情面板是浮层（不改画布宽度）。打开时整张图用同一个缩放系数等比缩小
        # 并向左让位（不横向压扁），用进度 0..1 平滑过渡。
        dw = self._graph_detail_w if (self._graph_fit_on or self._graph_fit_t > 0) else 0
        ft = max(0.0, min(1.0, self._graph_fit_t))
        fit_s = 1.0
        if dw > 0:
            avail_w = max(120.0, W - dw)
            # 基础布局里节点中心横向大约占 0.72 的宽度，再留出节点圆与文字的边距
            content_w = 0.72 * max(1.0, x1 - x0) + 2 * S(46)
            fit_s = max(0.42, min(1.0, (avail_w - 2 * S(22)) / max(1.0, content_w)))
        fs = 1.0 + (fit_s - 1.0) * ft
        tx = Cx + ((W - dw) / 2.0 - Cx) * ft
        self._gframe = {
            "x0": x0, "x1": x1, "y0": y0, "y1": y1, "W": W, "H": H,
            "Cx": Cx, "Cy": Cy, "z": z, "panx": panx, "pany": pany,
            "fs": fs, "tx": tx, "dw": dw,
        }

        def to_screen(wx: float, wy: float) -> tuple[float, float]:
            px = x0 + wx * (x1 - x0)
            py = y0 + wy * (y1 - y0)
            ux = Cx + panx + (px - Cx) * z
            uy = Cy + pany + (py - Cy) * z
            return tx + (ux - Cx) * fs, Cy + (uy - Cy) * fs

        screen: dict[int, tuple[float, float]] = {
            n.id: to_screen(*world[self._graph_key_of[n.id]]) for n in g.nodes
        }

        dark = theme.resolve(self.theme_mode) == "dark"
        rscale = min(1.45, max(0.72, 0.7 + 0.3 * z)) * (0.74 + 0.26 * fs)
        wscale = min(1.6, max(0.8, z)) * (0.80 + 0.20 * fs)

        def chip(txt: str, fill: str, font) -> int:
            """带面板底色的小标签：压在线上也不花。"""
            bb = cv.bbox(txt)
            if bb:
                bg = cv.create_rectangle(bb[0] - S(5), bb[1] - S(1), bb[2] + S(5), bb[3] + S(1), fill=pal["panel"], outline="")
                cv.tag_lower(bg, txt)
            return txt

        # 先画线
        weights: list[tuple[int, str, bool]] = []
        for e in g.edges:
            ax, ay = screen[e.a]
            bx, by = screen[e.b]
            sel = bool(self._graph_sel and self._graph_sel[0] == "edge" and tuple(self._graph_sel[1]) == (e.a, e.b))
            color = pal["accent"] if sel else pal["line_strong"]
            w = max(1, int(round((1.2 + min(e.weight, 8) * 0.45) * wscale)))
            cv.create_line(ax, ay, bx, by, fill=color, width=(w + 2 if sel else w), capstyle="round")
            if e.weight >= 2:
                wt = cv.create_text(
                    (ax + bx) / 2, (ay + by) / 2, text=str(e.weight),
                    font=f["small_bold"], fill=(pal["accent"] if sel else pal["muted"]),
                )
                weights.append((wt, "", sel))
            self._graph_edges.append((e, ax, ay, bx, by))
        for wt, _x, _sel in weights:
            chip(wt, pal["panel"], f["small_bold"])
        # 再画点
        for n in g.nodes:
            cx, cy = screen[n.id]
            rad = int(round((S(19) + min(g.degree(n.id), 8) * S(2.2)) * rscale))
            if n.agent >= 0:
                c = self._agent_color(n.agent)
                fill = agents_mod.node_bg(c, pal, dark)
                outline = agents_mod.text_on(c, dark)
                label_fg = self._agent_fg(n.agent)
            else:
                fill = pal["other_soft"]
                outline = pal["other"]
                label_fg = pal["other"]
            sel = bool(self._graph_sel and self._graph_sel[0] == "node" and self._graph_sel[1] == n.id)
            if sel:
                cv.create_oval(cx - rad - S(4), cy - rad - S(4), cx + rad + S(4), cy + rad + S(4), outline=pal["accent"], width=2)
            cv.create_oval(cx - rad, cy - rad, cx + rad, cy + rad, fill=fill, outline=outline, width=(3 if sel else 2))
            shown = n.title if len(n.title) <= 15 else n.title[:14] + "…"
            txt = cv.create_text(cx, cy + rad + S(13), text=shown, font=f["sub_bold"], fill=label_fg, anchor="n")
            chip(txt, pal["panel"], f["sub_bold"])
            self._graph_nodes.append((n.id, cx, cy, rad))

        # 底部操作提示 + 「重置布局」（详情面板打开时让到可见区域右下角）
        hint = "拖动节点调整位置 · 拖空白平移 · 滚轮缩放 · 双击空白复位"
        if dw > 0 and (W - dw) < S(640):
            hint = "拖动节点 · 拖空白平移 · 滚轮缩放 · 双击复位"
        right_edge = W - (dw if dw > 0 else 0) - S(16)
        ht = cv.create_text(right_edge, H - S(12), anchor="se", text=hint, font=f["small"], fill=pal["muted"])
        hb = cv.bbox(ht)
        rt = cv.create_text(
            (hb[0] if hb else right_edge - S(210)) - S(14), H - S(12), anchor="se",
            text="重置布局", font=f["small_bold"], fill=pal["accent"],
        )
        rb = cv.bbox(rt)
        self._graph_reset_bb = (rb[0] - S(4), rb[1] - S(2), rb[2] + S(4), rb[3] + S(2)) if rb else None
        self._graph_hint_bb = hb

        self._sync_graph_detail()

    def _sync_graph_detail(self):
        key = (self._graph_sel, id(self.pal), self.sig)
        if getattr(self, "_detail_key", None) == key and (self.graph_detail is not None or self._graph_sel is None):
            return
        if self._graph_sel is None:
            self._detail_key = key
            self._clear_graph_detail()
            self._set_graph_fit(False)
            return
        self._detail_key = key
        self._show_graph_detail()

    def _show_graph_detail(self):
        self._clear_graph_detail()
        g = self._graph
        sel = self._graph_sel
        if g is None or not sel or self.graph_frame is None:
            return
        pal, f, S = self.pal, self.fonts, self.S
        cw = self.graph_canvas.winfo_width() if self.graph_canvas is not None else 0
        dw = S(310)
        if cw > 160:
            dw = max(S(230), min(dw, int(cw * 0.48)))
        self._graph_detail_w = dw
        # 浮层覆盖在右侧，不改画布宽度；图谱整体平滑等比缩小让位，不会被压扁变形
        fr = tk.Frame(
            self.graph_frame, bg=pal["panel"], width=dw,
            highlightthickness=1, highlightbackground=pal["line"],
        )
        fr.place(relx=1.0, x=0, y=0, anchor="ne", relheight=1.0, width=dw)
        fr.pack_propagate(False)
        fr.lift()
        self.graph_detail = fr

        kind, val = sel
        counts: dict[str, int] = {}
        if kind == "node":
            n = g.nodes[val]
            head_title = graph_mod.plain_inline(n.title)
            agent_txt = self._agent_name(n.agent) if n.agent >= 0 else "未匹配 agent"
            head_sub = f"{agent_txt} · 对话线 · 联系 {g.degree(n.id)} 条"
        else:
            e = g.edge(val[0], val[1])
            if e is None:
                return
            head_title = f"{g.nodes[e.a].title}  ↔  {g.nodes[e.b].title}"
            for it in e.items:
                counts[it["kind"]] = counts.get(it["kind"], 0) + 1
            detail = " · ".join(f"{k} {v}" for k, v in sorted(counts.items()))
            head_sub = f"两段对话之间聊了什么 · {e.weight} 条依据（{detail}）"

        head = tk.Frame(fr, bg=pal["panel"])
        head.pack(fill="x", padx=S(14), pady=(S(14), S(4)))
        tl = tk.Label(head, text=head_title, font=f["sub_bold"], fg=pal["ink"], bg=pal["panel"], anchor="w", justify="left", wraplength=S(232))
        tl.pack(side="left", fill="x", expand=True)
        close = tk.Label(head, text="✕", font=f["small_bold"], fg=pal["muted"], bg=pal["panel"], cursor="hand2", padx=S(4))
        close.pack(side="right", anchor="n")
        close.bind("<Button-1>", lambda e: self._close_graph_detail())
        close.bind("<Enter>", lambda e: close.config(fg=pal["ink"]))
        close.bind("<Leave>", lambda e: close.config(fg=pal["muted"]))

        sub_fg = pal["muted"]
        if kind == "node":
            n0 = g.nodes[val]
            if n0.agent >= 0:
                sub_fg = self._agent_fg(n0.agent)
        sub = tk.Label(fr, text=head_sub, font=f["small_bold"], fg=sub_fg, bg=pal["panel"], anchor="w", justify="left", wraplength=S(280))
        sub.pack(fill="x", padx=S(14), pady=(0, S(8)))

        body = tk.Frame(fr, bg=pal["panel"])
        body.pack(fill="both", expand=True, padx=(S(12), S(4)), pady=(0, S(12)))
        dtext = tk.Text(
            body, wrap="word", relief="flat", bd=0, highlightthickness=0,
            bg=pal["panel"], fg=pal["ink2"], font=f["body"], cursor="arrow",
            padx=S(4), pady=S(2), spacing1=S(2), spacing3=S(3),
            selectbackground=pal["sel"], selectforeground=pal["ink"],
        )
        sb = ttk.Scrollbar(body, orient="vertical", command=dtext.yview, style="Area.Vertical.TScrollbar")
        dtext.configure(yscrollcommand=sb.set)
        dtext.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.graph_detail_text = dtext

        dtext.tag_configure("sec", font=f["small_bold"], foreground=pal["muted"], spacing1=S(10), spacing3=S(2))
        dtext.tag_configure("val", font=f["body"], foreground=pal["ink"])
        dtext.tag_configure("body", font=f["body"], foreground=pal["ink2"], lmargin1=S(4), lmargin2=S(4))
        dtext.tag_configure("kind", font=f["small_bold"], foreground=pal["accent"])
        dtext.tag_configure("item_t", font=f["bold"], foreground=pal["ink"])
        dtext.tag_configure("meta", font=f["small"], foreground=pal["muted"])
        dtext.tag_configure("div", font=f["small"], foreground=pal["line_strong"])

        if kind == "node":
            n = g.nodes[val]
            clean = graph_mod.plain_inline
            dtext.insert("end", "这条线在做什么\n", "sec")
            dtext.insert("end", (clean(n.topic) or "—") + "\n", "val")
            dtext.insert("end", "谁在管\n", "sec")
            dtext.insert("end", (clean(n.owner) or "—") + "\n", "body")
            dtext.insert("end", "目前状态\n", "sec")
            dtext.insert("end", (clean(n.status) or "—") + "\n", "body")
            dtext.insert("end", "下一步\n", "sec")
            dtext.insert("end", (clean(n.next) or "—") + "\n", "body")
            dtext.insert("end", "记录在哪\n", "sec")
            dtext.insert("end", (clean(n.where) or "—") + "\n", "body")
            dtext.insert("end", f"与其他线的联系（{g.degree(n.id)}）\n", "sec")
            nbrs = g.neighbors(n.id)
            if not nbrs:
                dtext.insert("end", "暂时没有自动连到的线。\n", "meta")
            for oid, e in nbrs:
                last = next((it for it in e.items if it.get("kind") == "信"), None)
                line = f"• {g.nodes[oid].title} —— {e.weight} 条依据"
                if last:
                    line += f"；最近一封信：{last.get('title', '')}"
                dtext.insert("end", line + "\n", "body")
        else:
            e = g.edge(val[0], val[1])
            if e is None:
                return
            first = True
            for it in e.items:
                if not first:
                    dtext.insert("end", "─" * 24 + "\n", "div")
                first = False
                dtext.insert("end", f"【{it.get('kind', '')}】", "kind")
                dtext.insert("end", graph_mod.plain_inline(it.get("title") or "（无标题）") + "\n", "item_t")
                meta_parts = [x for x in (it.get("time"), it.get("meta")) if x]
                if meta_parts:
                    dtext.insert("end", "  ".join(meta_parts) + "\n", "meta")
                dtext.insert("end", (it.get("body") or "").strip() + "\n", "body")
        dtext.config(state="disabled")
        dtext.bind("<MouseWheel>", self._on_detail_wheel)
        self._set_graph_fit(True)

    def _on_detail_wheel(self, e):
        if self.graph_detail_text is not None:
            try:
                self.graph_detail_text.yview_scroll(int(-e.delta / 120), "units")
            except tk.TclError:
                pass
        return "break"

    @staticmethod
    def _dist_seg(px, py, x1, y1, x2, y2) -> float:
        dx, dy = x2 - x1, y2 - y1
        if dx == 0 and dy == 0:
            return ((px - x1) ** 2 + (py - y1) ** 2) ** 0.5
        t = ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)
        t = max(0.0, min(1.0, t))
        qx, qy = x1 + t * dx, y1 + t * dy
        return ((px - qx) ** 2 + (py - qy) ** 2) ** 0.5

    def _graph_hit_node(self, x: float, y: float) -> int | None:
        for nid, cx, cy, rad in self._graph_nodes:
            if (x - cx) ** 2 + (y - cy) ** 2 <= (rad + self.S(5)) ** 2:
                return nid
        return None

    def _graph_hit_edge(self, x: float, y: float):
        best, bd = None, 1e9
        for ed, x1, y1, x2, y2 in self._graph_edges:
            dd = self._dist_seg(x, y, x1, y1, x2, y2)
            if dd < bd:
                bd, best = dd, ed
        if best is not None and bd <= max(self.S(8), 6):
            return best
        return None

    def _graph_to_world(self, sx: float, sy: float) -> tuple[float, float]:
        fr = self._gframe
        if not isinstance(fr, dict):
            return 0.5, 0.5
        x0, x1, y0, y1 = fr["x0"], fr["x1"], fr["y0"], fr["y1"]
        Cx, Cy = fr["Cx"], fr["Cy"]
        z, panx, pany = fr["z"], fr["panx"], fr["pany"]
        fs, tx = max(1e-6, fr["fs"]), fr["tx"]
        ux = Cx + (sx - tx) / fs
        uy = Cy + (sy - Cy) / fs
        px = Cx + (ux - panx - Cx) / z
        py = Cy + (uy - pany - Cy) / z
        return (px - x0) / max(1e-6, x1 - x0), (py - y0) / max(1e-6, y1 - y0)

    def _graph_press(self, e):
        if not self._graph_active() or self._graph is None or self._gframe is None:
            return
        x, y = e.x, e.y
        d: dict = {"moved": False, "start": (x, y), "pan0": list(self._gv_pan), "mode": "bg"}
        bb = self._graph_reset_bb
        if bb and bb[0] <= x <= bb[2] and bb[1] <= y <= bb[3]:
            d["mode"] = "reset"
            self._g_drag = d
            return
        nid = self._graph_hit_node(x, y)
        if nid is not None:
            cx, cy = next((cx, cy) for i, cx, cy, _r in self._graph_nodes if i == nid)
            key = self._graph_key_of.get(nid)
            d.update({
                "mode": "node", "nid": nid, "key": key,
                "offset": (x - cx, y - cy),
                "last": self._graph_world.get(key, self._graph_to_world(cx, cy)),
            })
            self._g_drag = d
            return
        ed = self._graph_hit_edge(x, y)
        if ed is not None:
            d.update({"mode": "edge", "edge": ed})
        self._g_drag = d

    def _graph_drag_motion(self, e):
        if not self._graph_active() or self.graph_canvas is None or self._g_drag is None:
            return
        d = self._g_drag
        if not d["moved"]:
            if abs(e.x - d["start"][0]) < self.S(4) and abs(e.y - d["start"][1]) < self.S(4):
                return
            d["moved"] = True
            if d["mode"] != "reset":
                self.graph_canvas.config(cursor="fleur")
        mode = d["mode"]
        if mode == "node":
            ox, oy = d["offset"]
            wx, wy = self._graph_to_world(e.x - ox, e.y - oy)
            wx = min(0.98, max(0.02, wx))
            wy = min(0.98, max(0.02, wy))
            key = d.get("key")
            if key:
                lx, ly = d.get("last", (wx, wy))
                dx, dy = wx - lx, wy - ly
                self._graph_world[key] = (wx, wy)
                self._graph_pos[key] = (wx, wy)
                # 像 Obsidian 那样：拖一个节点时，和它相连的节点被牵着一起动，
                # 其它节点轻微跟随，靠太近的会主动让开
                if dx or dy:
                    self._graph_follow_drag(d["nid"], key, dx, dy)
                d["last"] = (wx, wy)
            self._draw_graph()
        elif mode in ("bg", "edge"):
            self._gv_pan = [d["pan0"][0] + e.x - d["start"][0], d["pan0"][1] + e.y - d["start"][1]]
            self._draw_graph()

    def _graph_follow_drag(self, pin_nid: int, pin_key: str, dx: float, dy: float):
        """拖动某节点 (dx,dy) 时让其它节点跟着动：邻居拉得紧，其它轻微跟随，太近则推开。"""
        g = self._graph
        if g is None or not self._graph_world:
            return
        fr = self._gframe if isinstance(self._gframe, dict) else {}
        ax = max(1.0, float(fr.get("x1", 1.0)) - float(fr.get("x0", 0.0)))
        ay = max(1.0, float(fr.get("y1", 1.0)) - float(fr.get("y0", 0.0)))
        aspect = ax / ay
        pin_xy = self._graph_world.get(pin_key)
        if pin_xy is None:
            return
        direct: dict[str, object] = {}
        for e in g.edges:
            ka = self._graph_key_of.get(e.a)
            kb = self._graph_key_of.get(e.b)
            if not ka or not kb:
                continue
            if ka == pin_key:
                direct[kb] = e
            elif kb == pin_key:
                direct[ka] = e
        for n in g.nodes:
            k = self._graph_key_of.get(n.id)
            if not k or k == pin_key or k not in self._graph_world:
                continue
            px, py = self._graph_world[k]
            e = direct.get(k)
            if e is not None:
                follow = 0.26 + min(0.16, 0.035 * math.log1p(e.weight))
            else:
                follow = 0.06
            px += dx * follow
            py += dy * follow
            # 挤压让位（按画布长宽比换算，保证各方向手感一致）
            vx = (px - pin_xy[0]) * aspect
            vy = py - pin_xy[1]
            dist = math.hypot(vx, vy)
            min_d = 0.30
            if dist > 1e-6 and dist < min_d:
                push = (min_d - dist) * 0.55
                px += (vx / dist) * push / aspect
                py += (vy / dist) * push
            px = min(0.98, max(0.02, px))
            py = min(0.98, max(0.02, py))
            self._graph_world[k] = (px, py)
            self._graph_pos[k] = (px, py)

    def _graph_release(self, e):
        d = self._g_drag
        self._g_drag = None
        if self.graph_canvas is not None:
            try:
                self.graph_canvas.config(cursor="arrow")
            except tk.TclError:
                pass
        if d is None or not self._graph_active():
            return
        if d["mode"] == "reset":
            if not d["moved"]:
                self._graph_reset_layout()
            return
        if d["moved"]:
            if d["mode"] == "node":
                self._save_graph_pos()
            return
        # 没拖动 → 当作点击
        if d["mode"] == "node":
            self._graph_sel = ("node", d["nid"])
        elif d["mode"] == "edge":
            ed = d["edge"]
            self._graph_sel = ("edge", (ed.a, ed.b))
        else:
            if self._graph_sel is None:
                return
            self._graph_sel = None
        self._detail_key = None
        self._draw_graph()

    def _graph_double(self, e):
        if not self._graph_active() or self._gframe is None:
            return
        if self._graph_hit_node(e.x, e.y) is not None or self._graph_hit_edge(e.x, e.y) is not None:
            return
        self._g_drag = None
        self._gv_zoom = 1.0
        self._gv_pan = [0.0, 0.0]
        self._draw_graph()

    def _graph_wheel(self, e):
        if not self._graph_active() or self._gframe is None:
            return "break"
        delta = getattr(e, "delta", 0)
        if not delta:
            return "break"
        fr = self._gframe
        if not isinstance(fr, dict):
            return "break"
        Cx, Cy = fr["Cx"], fr["Cy"]
        z, panx, pany = fr["z"], fr["panx"], fr["pany"]
        fs, tx = max(1e-6, fr["fs"]), fr["tx"]
        ux = Cx + (e.x - tx) / fs
        uy = Cy + (e.y - Cy) / fs
        f = 1.1 if delta > 0 else 1 / 1.1
        nz = min(2.6, max(0.45, z * f))
        f = nz / z
        self._gv_zoom = nz
        self._gv_pan = [ux - Cx - ((ux - Cx - panx) * f), uy - Cy - ((uy - Cy - pany) * f)]
        self._draw_graph()
        return "break"

    def _save_graph_pos(self):
        if self.data_dir is None:
            return
        layout.set_graph_pos(self.cfg, self.data_dir, self._graph_pos)
        config.save_config(self.cfg)

    def _graph_reset_layout(self):
        self._graph_pos = {}
        self._save_graph_pos()
        self._gv_zoom = 1.0
        self._gv_pan = [0.0, 0.0]
        self._g_drag = None
        self._draw_graph()

    def _graph_motion(self, e):
        if not self._graph_active() or self.graph_canvas is None or self._g_drag is not None:
            return
        x, y = e.x, e.y
        hit = self._graph_hit_node(x, y) is not None or self._graph_hit_edge(x, y) is not None
        bb = self._graph_reset_bb
        if not hit and bb and bb[0] <= x <= bb[2] and bb[1] <= y <= bb[3]:
            hit = True
        self.graph_canvas.config(cursor="hand2" if hit else "arrow")

    # ---------------- 文档内查找（Ctrl+F） ----------------

    def _ensure_find_bar(self):
        if self._find_bar is not None:
            return
        pal, f, S = self.pal, self.fonts, self.S
        bar = tk.Frame(
            self.card, bg=pal["panel_hover"],
            highlightthickness=1, highlightbackground=pal["line"], highlightcolor=pal["line"],
        )
        title = tk.Label(bar, text="查找", font=f["small"], bg=pal["panel_hover"], fg=pal["muted"])
        title.pack(side="left", padx=(S(10), S(6)), pady=S(5))
        self._find_var = tk.StringVar(value="")
        ent = tk.Entry(
            bar, textvariable=self._find_var, font=f["sub"], width=22,
            bg=pal["panel"], fg=pal["ink"], insertbackground=pal["ink"],
            relief="flat", bd=0, highlightthickness=1,
            highlightbackground=pal["line"], highlightcolor=pal["accent"],
            selectbackground=pal["sel"], selectforeground=pal["ink"],
        )
        ent.pack(side="left", ipady=S(3), padx=(0, S(6)))
        info = tk.Label(bar, text="", font=f["small"], bg=pal["panel_hover"], fg=pal["muted"], width=7, anchor="e")
        info.pack(side="left", padx=(0, S(4)))
        up = FlatButton(bar, "↑", lambda: self.find_step(-1), self.fonts, padx=S(6), pady=S(2))
        dn = FlatButton(bar, "↓", lambda: self.find_step(1), self.fonts, padx=S(6), pady=S(2))
        cl = FlatButton(bar, "×", self.close_find, self.fonts, padx=S(6), pady=S(2))
        up.pack(side="left", padx=(0, S(2)), pady=S(4))
        dn.pack(side="left", padx=(0, S(2)), pady=S(4))
        cl.pack(side="left", padx=(0, S(6)), pady=S(4))
        ent.bind("<Return>", lambda e: self.find_step(1))
        ent.bind("<Shift-Return>", lambda e: self.find_step(-1))
        ent.bind("<Escape>", lambda e: self.close_find())
        ent.bind("<KeyRelease>", self._on_find_key)
        self._find_bar = bar
        self._find_title = title
        self._find_entry = ent
        self._find_info = info
        self._find_btns = (up, dn, cl)
        self._style_find_bar()

    def _style_find_bar(self):
        bar = self._find_bar
        if bar is None:
            return
        pal = self.pal
        try:
            bar.configure(bg=pal["panel_hover"], highlightbackground=pal["line"], highlightcolor=pal["line"])
            self._find_title.configure(bg=pal["panel_hover"], fg=pal["muted"])
            self._find_info.configure(bg=pal["panel_hover"], fg=pal["muted"])
            self._find_entry.configure(
                bg=pal["panel"], fg=pal["ink"], insertbackground=pal["ink"],
                selectbackground=pal["sel"], selectforeground=pal["ink"],
                highlightbackground=pal["line"], highlightcolor=pal["accent"],
            )
            for b in self._find_btns:
                b.style(pal["panel_hover"], pal["ink2"], pal["panel"], pal["line"])
        except tk.TclError:
            pass

    def _position_find_bar(self):
        if self._find_bar is None:
            return
        try:
            self._find_bar.place(relx=1.0, x=-self.S(18), y=self.S(10), anchor="ne")
            self._find_bar.lift()
        except tk.TclError:
            pass

    def _hide_find_visual(self):
        if self._find_bar is not None:
            try:
                self._find_bar.place_forget()
            except tk.TclError:
                pass

    def _recompute_find(self) -> bool:
        """关键词变了就重算命中并重新打「全部命中」标签；没变返回 False。"""
        if self._find_var is None:
            return False
        needle = self._find_var.get()
        if needle == self._find_needle:
            return False
        self._find_needle = needle
        self._find_idx = -1
        content = self.text.get("1.0", "end-1c")
        self._find_hits = find_matches(content, needle)
        self.text.tag_remove("find_all", "1.0", "end")
        self.text.tag_remove("find_cur", "1.0", "end")
        for s, e in self._find_hits:
            self.text.tag_add("find_all", f"1.0+{s}c", f"1.0+{e}c")
        return True

    def _paint_find(self, scroll: bool = True):
        """按当前命中序号高亮「当前命中」并更新计数；scroll=True 时滚到眼前。"""
        if self._find_info is None:
            return
        total = len(self._find_hits)
        if total == 0:
            self._find_idx = -1
            self._find_info.config(text="无结果" if self._find_needle else "")
            return
        if self._find_idx < 0:
            self._find_idx = 0
        self._find_idx %= total
        self.text.tag_remove("find_cur", "1.0", "end")
        s, e = self._find_hits[self._find_idx]
        self.text.tag_add("find_cur", f"1.0+{s}c", f"1.0+{e}c")
        try:
            self.text.tag_raise("find_cur")
        except tk.TclError:
            pass
        self._find_info.config(text=f"{self._find_idx + 1}/{total}")
        if scroll:
            self.text.see(f"1.0+{e}c")
            self.text.see(f"1.0+{s}c")
            self._repaint_soon()

    def open_find(self):
        if self.settings_open or self._graph_active() or self._home_mode is not None:
            return "break"
        if self._search_open:
            self._focus_search_entry()
            return "break"
        if self.data_dir is None or not self.data_dir.is_dir():
            return "break"
        self._ensure_find_bar()
        self._find_open = True
        self._position_find_bar()
        try:
            self._find_entry.focus_set()
            self._find_entry.select_range(0, "end")
            if self._find_var is not None and self._find_var.get():
                self._recompute_find()
                self._paint_find(True)
        except tk.TclError:
            pass
        return "break"

    def close_find(self):
        self._find_open = False
        self._hide_find_visual()
        if self._find_entry is not None:
            try:
                self._find_entry.selection_clear()
            except tk.TclError:
                pass
        try:
            self.text.tag_remove("find_all", "1.0", "end")
            self.text.tag_remove("find_cur", "1.0", "end")
        except tk.TclError:
            pass
        self._find_hits = []
        self._find_idx = -1
        self._find_needle = None  # 下次打开时重算

    def _on_find_key(self, _e=None):
        if not self._find_open or self._find_var is None:
            return
        if self._find_var.get() == self._find_needle:
            return
        try:
            self._recompute_find()
            self._paint_find(True)
        except tk.TclError:
            pass

    def find_step(self, step: int = 1):
        if not self._find_open:
            return self.open_find()
        if self._find_var is None or not self._find_var.get():
            return "break"
        try:
            self._recompute_find()
            total = len(self._find_hits)
            if total == 0:
                self._paint_find(False)
                return "break"
            if self._find_idx < 0:
                self._find_idx = 0 if step >= 0 else total - 1
            else:
                self._find_idx = (self._find_idx + step) % total
            self._paint_find(True)
        except tk.TclError:
            pass
        return "break"

    def _find_after_render(self):
        """文档重画后：查找条还开着就重新计算高亮（不强行滚动，保留原阅读位置）。"""
        if not self._find_open:
            return
        self._ensure_find_bar()
        self._position_find_bar()
        try:
            self._find_needle = None
            self._find_hits = []
            self._find_idx = -1
            if self._find_var is not None and self._find_var.get():
                self._recompute_find()
                self._paint_find(False)
            else:
                if self._find_info is not None:
                    self._find_info.config(text="")
        except tk.TclError:
            pass

    # ---------------- 全库搜索（Ctrl+Shift+F） ----------------

    def _ensure_search_bar(self):
        if self._search_bar is not None:
            return
        pal, f, S = self.pal, self.fonts, self.S
        bar = tk.Frame(
            self.card, bg=pal["panel_hover"],
            highlightthickness=1, highlightbackground=pal["line"], highlightcolor=pal["line"],
        )
        title = tk.Label(bar, text="全库搜索", font=f["small"], bg=pal["panel_hover"], fg=pal["muted"])
        title.pack(side="left", padx=(S(10), S(6)), pady=S(5))
        self._search_var = tk.StringVar(value=self._search_needle)
        ent = tk.Entry(
            bar, textvariable=self._search_var, font=f["sub"], width=28,
            bg=pal["panel"], fg=pal["ink"], insertbackground=pal["ink"],
            relief="flat", bd=0, highlightthickness=1,
            highlightbackground=pal["line"], highlightcolor=pal["accent"],
            selectbackground=pal["sel"], selectforeground=pal["ink"],
        )
        ent.pack(side="left", ipady=S(3), padx=(0, S(6)))
        info = tk.Label(bar, text="", font=f["small"], bg=pal["panel_hover"], fg=pal["muted"], anchor="w")
        info.pack(side="left", padx=(0, S(4)))
        cl = FlatButton(bar, "×", self._search_close_btn, self.fonts, padx=S(6), pady=S(2))
        cl.pack(side="left", padx=(0, S(6)), pady=S(4))
        ent.bind("<Return>", self._search_enter)
        ent.bind("<Escape>", self._search_esc)
        self._search_var.trace_add("write", self._on_search_var_changed)
        self._search_bar = bar
        self._search_title = title
        self._search_entry = ent
        self._search_info = info
        self._search_close = cl
        self._style_search_bar()

    def _style_search_bar(self):
        bar = self._search_bar
        if bar is None:
            return
        pal = self.pal
        try:
            bar.configure(bg=pal["panel_hover"], highlightbackground=pal["line"], highlightcolor=pal["line"])
            self._search_title.configure(bg=pal["panel_hover"], fg=pal["muted"])
            self._search_info.configure(bg=pal["panel_hover"], fg=pal["muted"])
            self._search_entry.configure(
                bg=pal["panel"], fg=pal["ink"], insertbackground=pal["ink"],
                selectbackground=pal["sel"], selectforeground=pal["ink"],
                highlightbackground=pal["line"], highlightcolor=pal["accent"],
            )
            self._search_close.style(pal["panel_hover"], pal["ink2"], pal["panel"], pal["line"])
        except tk.TclError:
            pass

    def _position_search_bar(self):
        if self._search_bar is None:
            return
        try:
            self._search_bar.place(relx=1.0, x=-self.S(18), y=self.S(10), anchor="ne")
            self._search_bar.lift()
        except tk.TclError:
            pass

    def _hide_search_visual(self):
        if self._search_bar is not None:
            try:
                self._search_bar.place_forget()
            except tk.TclError:
                pass

    def _set_search_info(self, text: str):
        if self._search_info is not None:
            try:
                self._search_info.config(text=text)
            except tk.TclError:
                pass

    def _focus_search_entry(self):
        try:
            self._search_entry.focus_set()
            self._search_entry.select_range(0, "end")
            self._search_entry.icursor("end")
        except tk.TclError:
            pass

    def open_search(self, _e=None):
        if self.settings_open or self._home_mode is not None:
            return "break"
        if self.data_dir is None or not self.data_dir.is_dir():
            return "break"
        if self._search_open:
            self._focus_search_entry()
            return "break"
        if self._find_open:
            self.close_find()
        try:
            top = self.text.index("@0,0")
        except tk.TclError:
            top = "1.0"
        self._search_prev = (self.current, top)
        self._search_open = True
        self._ensure_search_bar()
        self._position_search_bar()
        self._set_search_info("")
        self._focus_search_entry()
        self._show_view_meta()
        self.render(keep_scroll=False)
        return "break"

    def close_search(self, restore: bool = True):
        """关掉搜索条；restore=True 时回到打开搜索前那一页和原来的滚动位置。"""
        was_open = self._search_open
        self._search_open = False
        self._hide_search_visual()
        prev, self._search_prev = self._search_prev, None
        if not was_open:
            return
        if restore and prev is not None and not self.settings_open and self.data_dir is not None and self.data_dir.is_dir():
            rel, top = prev
            if self._node_by_rel(rel) is not None:
                self.current = rel
            self._show_view_meta()
            self.render(keep_scroll=False)
            try:  # 回到原来顶部那一行（用行号比 scroll 比例稳，重排后比例会偏）
                self.text.yview(top)
                self._repaint_soon()
            except tk.TclError:
                pass
        else:
            self._show_view_meta()

    def _search_close_btn(self):
        self.close_search(True)

    def _search_esc(self, _e=None):
        self.close_search(True)
        return "break"

    def _on_search_var_changed(self, *_args):
        if not self._search_open or self.settings_open or self._home_mode is not None:
            return
        if self.data_dir is None or not self.data_dir.is_dir():
            return
        self._search_needle = (self._search_var.get() if self._search_var is not None else "").strip()
        self._show_view_meta()
        self.render(keep_scroll=False)

    def _search_enter(self, _e=None):
        if self._search_var is not None:
            self._search_needle = self._search_var.get().strip()
        res = search_mod.search_all(self.data_dir, self._search_needle)
        self._search_last = res
        files = res.get("files") or []
        if files:
            self._search_go(files[0]["rel"])
        return "break"

    def _search_go(self, rel: str):
        """点搜索结果：跳到那一页，并用文档内查找把关键词高亮定位。"""
        needle = self._search_needle
        self._search_open = False
        self._search_prev = None
        self._hide_search_visual()
        if self._goto_rel(rel) and needle:
            self._open_find_with(needle)

    def _goto_rel(self, rel: str) -> bool:
        """去任意节点（即使在折叠的文件夹里）：展开沿途文件夹、选中并显示。"""
        if self.data_dir is None or not self.data_dir.is_dir():
            return False
        if self._node_by_rel(rel) is None:
            return False
        self._expand_to(rel)
        self._save_expanded()
        self._rebuild_nav()
        self.current = rel
        self._show_view_meta()
        self.render(keep_scroll=False)
        self._nav_reveal(rel)
        return True

    def _nav_reveal(self, rel: str):
        """侧栏滚到指定行，尽量居中。"""
        r = self.navs.get(rel)
        try:
            total = float(self._nav_total_h)
            if r is None or total <= 0:
                return
            view_h = max(1, self.nav_canvas.winfo_height())
            if total <= view_h:
                return
            mid = (r.y0 + r.y1) / 2.0
            self.nav_canvas.yview_moveto(max(0.0, min(1.0, (mid - view_h / 2.0) / total)))
            self._nav_clamp_scroll()
        except tk.TclError:
            pass

    def _open_find_with(self, needle: str):
        """用 Ctrl+F 的查找条把关键词高亮并滚到第一处命中（搜索跳转后定位用）。"""
        if self.settings_open or self._home_mode is not None:
            return
        self._ensure_find_bar()
        self._find_open = True
        self._position_find_bar()
        try:
            self._find_var.set(needle)
            self._find_needle = None
            self._recompute_find()
            self._find_idx = -1
            self._paint_find(True)
        except tk.TclError:
            pass

    def bind_search_go(self, rel: str) -> str:
        name = f"sg{self.search_n}"
        self.search_n += 1
        self.text.tag_bind(name, "<Button-1>", lambda e, r=rel: self._search_go(r))
        self.text.tag_bind(name, "<Enter>", lambda e: self.text.config(cursor="hand2"))
        self.text.tag_bind(name, "<Leave>", lambda e: self.text.config(cursor="arrow"))
        return name

    def _render_search(self, w: Doc):
        """全库搜索结果页（画在主文档区；搜索条里输关键词时实时刷新）。"""
        needle = self._search_needle
        if not needle:
            self._search_last = None
            self._set_search_info("")
            w.ins("全库搜索", "h2")
            w.nl()
            w.ins("输入关键词，搜数据目录里所有 .md 的文件名和正文（不分大小写）。", "para")
            w.nl()
            w.ins("Enter 打开第一条；点结果打开那一页并高亮关键词；Esc 回到原来那页（不丢滚动位置）。", "para")
            w.nl()
            w.nl()
            w.ins("范围：公告板、登记表、协议、信件、已读、日志，以及自己建的文件夹和文档。", "meta")
            w.nl()
            return
        res = search_mod.search_all(self.data_dir, needle)
        self._search_last = res
        files = res["files"]
        nfile, nhit = res["file_count"], res["hit_count"]
        self._set_search_info(f"{nfile} 文件 / {nhit} 处" if nfile else "无结果")
        try:  # 副标题带实时计数（_show_view_meta 在 render 之前调，那时计数还是上一次的）
            self.title_lbl.config(text="搜索")
            self.sub_lbl.config(text=f"全库搜索 · 文件名 + 正文 · {nfile} 个文件 / {nhit} 处")
        except tk.TclError:
            pass
        w.ins("搜索", "h2")
        w.ins(f"    「{needle}」· {nfile} 个文件 · {nhit} 处正文命中", "meta")
        w.nl()
        if not files:
            w.nl()
            w.ins("没找到。换个词试试（只搜 .md 的文件名和正文，不分大小写）。", "para")
            w.nl()
            return
        w.nl()
        for f in files:
            lt = self.bind_search_go(f["rel"])
            disp = f["rel"][:-3] if f["rel"].endswith(".md") else f["rel"]
            w.ins(disp.replace("/", "\\"), "doclink", lt)
            bits = []
            if f["name"]:
                bits.append("文件名命中")
            if f["total"]:
                bits.append(f"{f['total']} 处")
                shown = sum(1 + h.get("more", 0) for h in f["hits"])
                if f["total"] > shown:
                    bits.append(f"列前 {len(f['hits'])} 行")
            w.ins("    " + " · ".join(bits), "meta", lt)
            w.nl()
            for h in f["hits"]:
                w.ins(h["before"], "search_snip")
                w.ins(h["match"], "search_snip", "search_hit")
                w.ins(h["after"], "search_snip")
                w.ins(f"    行 {h['line']}", "meta")
                w.nl()
            w.nl()
        if res["truncated"]:
            w.ins(f"…还有 {res['truncated']} 个文件没列出，换个更具体的词。", "meta")
            w.nl()

    # ---------------- 渲染 ----------------

    def bind_link(self, url: str) -> str:
        name = f"lnk{self.link_n}"
        self.link_n += 1
        self.text.tag_bind(name, "<Button-1>", lambda e, u=url: webbrowser.open(u))
        return name

    def bind_letter(self, key: str) -> str:
        name = f"lt{self.letter_n}"
        self.letter_n += 1
        self.text.tag_bind(name, "<Button-1>", lambda e, k=key: self.toggle_letter(k))
        self.text.tag_bind(name, "<Enter>", lambda e: self.text.config(cursor="hand2"))
        self.text.tag_bind(name, "<Leave>", lambda e: self.text.config(cursor="arrow"))
        return name

    def bind_nav(self, rel: str) -> str:
        """文档区里的内部链接：点了跳到侧栏对应的节点（文件夹索引里用）。"""
        name = f"nv{self.nav_n}"
        self.nav_n += 1
        self.text.tag_bind(name, "<Button-1>", lambda e, r=rel: self.show_view(r))
        self.text.tag_bind(name, "<Enter>", lambda e: self.text.config(cursor="hand2"))
        self.text.tag_bind(name, "<Leave>", lambda e: self.text.config(cursor="arrow"))
        return name

    def toggle_letter(self, key: str):
        if key in self.open_letters:
            self.open_letters.discard(key)
        else:
            self.open_letters.add(key)
        self.render(keep_scroll=True)

    def render(self, keep_scroll: bool = True):
        if self.settings_open:
            return
        # 没选目录 / 目录不见了：盖一层开始页或提示页（盖在卡片上，不写文档区）
        if self.data_dir is None:
            if self.missing_dir is not None:
                self._show_home("missing", self.missing_dir)
            else:
                self._show_home("start")
            return
        if not self.data_dir.is_dir():
            self._show_home("missing", self.data_dir)
            return
        self._hide_home()
        if self.current == "@graph" and self.graph_enabled and self.error is None and not self._search_open:
            self._show_graph_ui(True)
            self._hide_find_visual()
            self._draw_graph()
            return
        if self.graph_frame is not None:
            # 不看 winfo_ismapped：从设置页切回来时卡片刚重新 pack，子控件还来不及 mapped，
            # 之前因此漏了隐藏图谱，导致「公告板标题 + 图谱内容」的错位。
            self._show_graph_ui(False)
        t = self.text
        try:
            frac = t.yview()[0] if keep_scroll else 0.0
        except tk.TclError:
            frac = 0.0
        t.config(state="normal")
        t.delete("1.0", "end")
        t.tag_remove("sel", "1.0", "end")
        self.link_n = 0
        self.letter_n = 0
        self.nav_n = 0
        self.search_n = 0
        w = Doc(self, t)

        node = self._node_by_rel(self.current)
        if self._search_open:
            self._render_search(w)
        elif self.error:
            self._render_error(w)
        elif self.data is None:
            self._render_nodata(w)
        elif node is None:
            self._render_gone(w)
        else:
            kind = node.kind
            if kind == "board":
                self._render_board(w)
            elif kind == "registry":
                self._render_registry(w)
            elif kind == "mail":
                self._render_mail(w)
            elif kind == "read":
                self._render_read(w)
            elif kind in ("mailbox", "lane", "readbox", "readlane"):
                self._render_scope(w, node)
            elif kind == "letter":
                self._render_letter_page(w, node)
            elif kind == "logs":
                self._render_logs(w)
            elif kind == "logmonth":
                self._render_logs(w, month=node.label)
            elif kind == "doc":
                self._render_doc(w, node)
            elif kind == "folder":
                self._render_folder(w, node)
            else:
                self._render_nodata(w)

        t.config(state="disabled")
        t.yview_moveto(frac if keep_scroll else 0.0)
        self._find_after_render()
        self._repaint_soon()

    def _render_gone(self, w: Doc):
        w.ins("这里已经不见了", "h2")
        w.nl()
        w.ins(f"数据目录里找不到：{self.current or '（空）'}", "para")
        w.nl()
        w.ins("可能被改名、删除或移动了。左侧列表已刷新，从左边另选一项即可。", "para")
        w.nl()

    def _render_doc(self, w: Doc, node):
        rel = node.rel
        if self.data_dir is None:
            self._render_nodata(w)
            return
        try:
            ok, text = data.load_doc(self.data_dir, rel)
        except OSError as exc:
            w.ins("读取失败", "h2")
            w.nl()
            w.ins(f"{rel}：{type(exc).__name__}: {exc}", "para")
            w.nl()
            return
        if not ok:
            w.ins(node.label, "h2")
            w.nl()
            w.ins(f"数据目录里还没有这个文件：{rel}", "para")
            w.nl()
            w.ins("在数据目录里新建它（Markdown 文本，UTF-8），保存后这里会自动刷新显示。", "para")
            w.nl()
            return
        blocks = parse_blocks(strip_frontmatter(text))
        if not blocks:
            w.ins(node.label, "h2")
            w.nl()
            w.ins("（这个文件还是空的）", "para")
            w.nl()
            return
        w.blocks(blocks)

    def _render_folder(self, w: Doc, node):
        """通用文件夹视图：这一层的子文件夹和文件列成可点的索引，.md 文件内容接在下面。"""
        w.ins(node.label, "h2")
        w.ins(f"    文件夹 · {len(node.children)} 项", "meta")
        w.nl()
        if not node.children:
            w.ins("（这个文件夹是空的）", "para")
            w.nl()
            return
        for ch in node.children:
            lt = self.bind_nav(ch.rel)
            if ch.is_dir:
                w.ins("▸ ", "arrow", lt)
                w.ins(ch.label + "/", "doclink", lt)
                extra = f"    {len(ch.children)} 项" if ch.children else "    （空）"
                w.ins(extra, "meta", lt)
            else:
                w.ins("· ", "meta", lt)
                w.ins(ch.label, "doclink", lt)
            w.nl()
        docs = [c for c in node.children if not c.is_dir]
        if not docs:
            return
        w.nl()
        for ch in docs:
            w.ins("─" * 64, "board_div")
            w.nl()
            w.ins(ch.label, "h3")
            w.nl()
            try:
                ok, text = data.load_doc(self.data_dir, ch.rel)
                blocks = parse_blocks(strip_frontmatter(text)) if ok else []
            except OSError:
                blocks = []
            if blocks:
                w.blocks(blocks)
            else:
                w.ins("（这个文件还是空的）", "para")
            w.nl()

    def _render_letter_page(self, w: Doc, node):
        """单封信页面：整封展开，不折叠。"""
        l = self._find_letter(node.rel)
        if l is None:
            self._render_doc(w, node)
            return
        direction = (l.sender or "?") + (" → " + l.receiver if l.receiver else "")
        w.ins(direction + "    ", self._badge(l.sender))
        w.inline(l.subject or "（无主题）", ("letter_subj_b",), bold="letter_subj_b")
        w.nl()
        w.ins(l.time + "    " + node.rel.replace("/", "\\"), "meta")
        w.nl()
        w.nl()
        w.blocks(l.blocks)
        w.nl()

    def _scope_letters(self, node):
        parts = node.rel.split("/")
        top, box = parts[0], parts[1]
        lane = parts[2] if len(parts) > 2 else ""
        pool = self.data.pending if top == data.MAIL_DIR else self.data.read
        letters = [l for l in pool if l.box == box and (not lane or l.lane == lane)]
        return top, box, lane, letters

    def _render_scope(self, w: Doc, node):
        """某个收件人 / 某条对话线的信箱或已读（按实际目录筛）。"""
        top, box, lane, letters = self._scope_letters(node)
        archived = top == data.READ_DIR
        disp, _idx = self._resolve_box(box)
        w.ins("已读存档" if archived else "待读", "h2")
        where = disp + ((" / " + lane) if lane else "")
        w.ins(f"    {where} · {len(letters)} 封", "meta")
        w.nl()
        if not letters:
            w.ins("（还没有已读的信）" if archived else "（没有待读的信）", "para")
            w.nl()
        elif lane:
            for l in letters:
                self._render_letter(w, l)
        else:
            lane_dirs = [c.name for c in node.children if c.is_dir]
            lane_names = sorted(set(lane_dirs) | {l.lane for l in letters if l.lane})
            for l in [x for x in letters if not x.lane]:
                self._render_letter(w, l)
            for ln in lane_names:
                ls = [x for x in letters if x.lane == ln]
                if not ls:
                    continue
                w.ins("    " + ln + f"  ·  {len(ls)} 封", "mail_lane")
                w.nl()
                for l in ls:
                    self._render_letter(w, l)
        if archived:
            w.ins("已读存档保留原文件名、不删。", "meta")
        else:
            w.ins("读过的信按原收件人和对话线移到 已读\\ 存档，保留原文件名、不删。", "meta")
        w.nl()

    def _render_nodata(self, w: Doc):
        w.ins("还没有选择数据目录", "h2")
        w.nl()
        w.ins("点左下角「设置」，在「数据目录」里选一个存放位置：", "para")
        w.nl()
        w.ins("•  ", "bullet_mark")
        w.ins("新建…", "bullet", "bold")
        w.ins("  —— 选一个空文件夹，自动生成 公告板.md、登记表.md、协议.md、信箱\\（两个成员信箱）、已读\\、日志\\", "bullet")
        w.nl()
        w.ins("•  ", "bullet_mark")
        w.ins("打开…", "bullet", "bold")
        w.ins("  —— 选已有资料目录；如果选到空文件夹，也会自动新建一套。", "bullet")
        w.nl()
        w.ins("选一次就会记住，以后打开直接进入。平时软件只读：只有「新建」会往空文件夹里写骨架，其余时候不改任何文件；资料留在本机，不进代码仓库。", "para")
        w.nl()

    def _render_error(self, w: Doc):
        w.ins("读取失败", "h2")
        w.nl()
        w.ins(str(self.error or "未知错误"), "para")
        w.nl()
        w.ins("文件可能正在被写入。恢复后会自动重试，也可以点右上角「刷新」。", "para")
        w.nl()

    def _render_board(self, w: Doc):
        d = self.data
        if d.board_intro:
            w.blocks(d.board_intro)
            w.nl()
        if not d.sections:
            w.ins("公告板还是空的。", "para")
            w.nl()
            return
        for si, sec in enumerate(d.sections):
            if si:
                w.ins("─" * 64, "board_div")
                w.nl()
            if "共享" in (sec.title or ""):
                w.ins("●  ", "dot_warn")
                w.ins(sec.title, "bh_warn")
            else:
                idx = self._agent_idx(sec.title)
                if idx >= 0:
                    w.ins("●  ", f"dot_ag{idx}")
                    w.ins(sec.title, f"bh_ag{idx}")
                else:
                    w.ins("●  ", "dot_other")
                    w.ins(sec.title, "bh_plain")
            w.nl()
            blocks = sec.blocks
            if sec.updated:
                # 「最后更新」已在标题下方显示一次，正文第一条里的同项不再重复
                w.ins("最后更新 · " + sec.updated, "board_meta")
                w.nl()
                if blocks and blocks[0].get("type") == "ul":
                    its = list(blocks[0].get("items") or [])
                    if its and re.match(r"^最后更新\s*[:：]", its[0]):
                        blocks = [dict(blocks[0], items=its[1:])] + list(blocks[1:])
            w.blocks(blocks)
            if si < len(d.sections) - 1:
                w.nl()

    def _render_registry(self, w: Doc):
        d = self.data
        if d.registry_intro:
            w.blocks(d.registry_intro)
            w.nl()
        cols = d.registry_columns

        def col(i, default):
            return cols[i] if i < len(cols) and cols[i] else default

        labels = (col(2, "状态"), col(3, "下一步"), col(4, "记录在哪"))
        if not d.topics:
            w.ins("登记表还没有话题。", "para")
            w.nl()
        for i, t in enumerate(d.topics):
            if i:
                w.nl()
            idx = self._agent_idx(t.owner or "")
            if idx >= 0:
                w.ins("●  ", f"dot_ag{idx}")
                w.inline(t.topic, (f"bh_ag{idx}",), bold=f"bh_ag{idx}")
            else:
                w.ins("●  ", "dot_other")
                w.inline(t.topic, ("bh_plain",), bold="bh_plain")
            w.nl()
            w.ins(" " + (t.owner or "—") + " ", self._badge(t.owner))
            w.nl()
            for label, raw in zip(labels, (t.status, t.next, t.where)):
                w.ins(label, "field_label")
                w.nl()
                w.inline(raw or "—", ("field_val",))
                w.nl()
        if d.registry_more:
            w.nl()
            w.blocks(d.registry_more)

    def _render_letter(self, w: Doc, l):
        key = l.key
        opened = key in self.open_letters
        lt = self.bind_letter(key)
        w.ins("▾ " if opened else "▸ ", "arrow", lt)
        direction = (l.sender or "?") + (" → " + l.receiver if l.receiver else "")
        w.ins(" " + direction + " ", self._badge(l.sender), lt)
        w.ins(" ", lt)
        w.inline(l.subject or "（无主题）", ("letter_subj", lt), bold="letter_subj_b")
        w.ins("    " + l.time, "meta", lt)
        if l.pending or l.box or l.lane:
            w.ins("    " + l.rel_folder, "meta", lt)
        w.nl()
        if opened:
            w.blocks(l.blocks, indent=True)
            w.nl()

    def _resolve_box(self, name: str) -> tuple[str, int]:
        """把信箱文件夹名 / 收件人文本解析成 (显示名, agent 下标)。

        匹配到 agent 就用正式大名（旧文件夹 DSH / Kai 也归到 DeepSeek Harness / WorkBuddy）；
        匹配不到就原样显示。
        """
        raw = str(name or "").strip()
        if not raw:
            return "", -1
        i = self._agent_idx(raw)
        if i >= 0:
            return self._agent_name(i), i
        i = agents_mod.free_text_agent_index(raw, self.agents)
        if i >= 0:
            return self._agent_name(i), i
        return raw, -1

    def _mail_groups(self, letters, archived: bool = False, boxes=()):
        """按 收件人（Agent）→ 对话线 分组。

        返回 [(显示名, agent下标, [(对话线, [信…]), …]), …]；
        有 agent 的按名单顺序排，未匹配的按名字排，未分收件人的垫底。
        """
        order: list[str] = []
        info: dict[str, dict] = {}

        def ensure(label: str, idx: int) -> dict:
            if label not in info:
                info[label] = {"idx": idx, "lanes": {}}
                order.append(label)
            elif info[label]["idx"] < 0 and idx >= 0:
                info[label]["idx"] = idx
            return info[label]

        if not archived:
            for box, lanes in boxes or ():
                label, idx = self._resolve_box(box)
                if not label:
                    continue
                g = ensure(label, idx)
                for lane in lanes or ():
                    g["lanes"].setdefault(lane, [])
        for l in letters:
            raw = (l.box or l.receiver) if archived else (l.box or "")
            label, idx = self._resolve_box(raw)
            if not label:
                label, idx = "（未分收件人）", -1
            g = ensure(label, idx)
            g["lanes"].setdefault(l.lane or "", []).append(l)

        def box_key(label: str):
            idx = info[label]["idx"]
            if idx >= 0:
                return (0, idx, "")
            if label == "（未分收件人）":
                return (2, 0, "")
            return (1, 0, label)

        out = []
        for label in sorted(order, key=box_key):
            lanes = info[label]["lanes"]
            lane_items = [(lane, lanes[lane]) for lane in sorted(lanes)]
            out.append((label, info[label]["idx"], lane_items))
        return out

    def _render_mail_groups(self, w: Doc, groups):
        for label, idx, lanes in groups:
            n_box = sum(len(ls) for _lane, ls in lanes)
            w.ins("● ", f"dot_ag{idx}" if idx >= 0 else "dot_other")
            w.ins(label, f"mb_ag{idx}" if idx >= 0 else "mb_other")
            w.ins(f"  ·  {n_box} 封", "meta")
            w.nl()
            if not n_box:
                w.ins("    （没有待读的信）", "meta")
                w.nl()
                continue
            for lane, ls in lanes:
                if not ls:
                    continue
                if lane:
                    w.ins("    " + lane + f"  ·  {len(ls)} 封", "mail_lane")
                    w.nl()
                for l in ls:
                    self._render_letter(w, l)
        return

    def _render_mail(self, w: Doc):
        """信箱页 = 待读：按 收件人（Agent）→ 对话线 分组。"""
        d = self.data
        letters = d.pending
        w.ins("待读", "h2")
        w.ins(f"    信箱里还没被读走的信 · {len(letters)} 封", "meta")
        w.nl()
        groups = self._mail_groups(letters, archived=False, boxes=getattr(d, "mail_boxes", ()))
        if not groups:
            w.ins("没有待读的信。", "para")
            w.nl()
        else:
            self._render_mail_groups(w, groups)
        w.ins("读过的信在左侧「已读」文件夹里（读完按原收件人和对话线移到 已读\\ 存档，保留原文件名、不删）。", "meta")
        w.nl()

    def _render_read(self, w: Doc):
        """已读页 = 读过的信存档，按收件人 → 对话线 分组，默认折叠，点信头展开看原文。"""
        d = self.data
        letters = d.read
        w.ins("已读存档", "h2")
        w.ins(f"    读完移到 已读\\ 存档 · {len(letters)} 封", "meta")
        w.nl()
        if not letters:
            w.ins("（还没有已读的信）", "para")
            w.nl()
            return
        groups = self._mail_groups(letters, archived=True)
        self._render_mail_groups(w, groups)

    def _render_logs(self, w: Doc, month: str = ""):
        d = self.data
        months = [m for m in d.logs if not month or m.month == month]
        if not months:
            w.ins("还没有日志。" if not month else "（这个月还没有日志）", "para")
            w.nl()
            return
        for mi, m in enumerate(months):
            if mi:
                w.nl()
            w.ins(m.heading or m.month, "h2")
            w.ins(f"    {len(m.entries)} 条 · 新的在上", "meta")
            w.nl()
            if not m.entries:
                w.ins("（本月还没有记录）", "para")
                w.nl()
                continue
            for e in m.entries:
                w.ins(e.time, "log_time")
                if e.who:
                    w.ins("  ")
                    wi = self._agent_idx(e.who)
                    w.ins(" " + e.who + " ", f"who_ag{wi}" if wi >= 0 else "who_other")
                w.ins("  ")
                w.inline(e.text, ("log_text",))
                w.nl()


# --------------------------------------------------------------------------
# 入口
# --------------------------------------------------------------------------

def main(argv=None):
    import argparse

    ap = argparse.ArgumentParser(prog="public-area", description="本地文档交接台（只读查看器）")
    ap.add_argument("--data-dir", help="直接指定数据目录（不覆盖已保存的配置）")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = ap.parse_args(argv)

    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

    root = tk.Tk()
    App(root, args)
    root.mainloop()
