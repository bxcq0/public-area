"""Tkinter 界面：可自定义的侧边栏栏目 + 只读文档卡片 + 设置页 + 自动监听刷新。

平时只读：不改数据目录、不发网络请求；写入只有两处明确的用户动作：
  「新建…」在空文件夹里生成骨架（scaffold.py）；
  「添加栏目」填了不存在的文件名时新建一个空文档页。
配置与栏目布局写在用户目录（config.py / layout.py）。
"""
from __future__ import annotations

import sys
import time
import traceback
import webbrowser
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, ttk

from . import __version__
from . import config, data, layout, scaffold, theme
from .data import PublicData
from .markdown import inline_tokens, parse_blocks

VIEW_INFO = {
    "board": ("公告板", "谁在做什么、在等什么 —— 人类可读的总状态"),
    "registry": ("登记表", "每个话题：谁在管、做到哪、下一步、记录在哪"),
    "mail": ("信箱", "协作者之间的交接信，读完移到 已读\\ 存档"),
    "logs": ("日志", "每天做的事留一行流水，新的在上"),
}
POLL_MS = 1500


def who_class(s: str) -> str:
    s = (s or "").strip()
    if s.startswith("DSH") or s.startswith("阿深"):
        return "dsh"
    if s[:3].lower() == "kai":
        return "kai"
    return "other"


def board_class(title: str) -> str:
    t = (title or "").strip()
    if t.startswith("DSH") or t.startswith("阿深"):
        return "dsh"
    if t[:3].lower() == "kai":
        return "kai"
    if "共享" in t:
        return "warn"
    return "other"


# --------------------------------------------------------------------------
# 小部件
# --------------------------------------------------------------------------

class NavItem(tk.Frame):
    """侧边栏的一个栏目行：点击切换、拖动换位、双击原地改名。"""

    def __init__(self, master, key: str, title: str, fonts: dict):
        super().__init__(master, cursor="hand2")
        self.key = key
        self.title = title
        self.fonts = fonts
        self.active = False
        self.hover = False
        self.entry: tk.Entry | None = None
        self.ent_var: tk.StringVar | None = None
        self.on_edit_done = None
        self._edit_done = False
        self._pal = None

        self.ind = tk.Frame(self, width=3)
        self.ind.pack(side="left", fill="y")
        shown = title if len(title) <= 10 else title[:9] + "…"
        self.lbl = tk.Label(self, text=shown, font=fonts["nav"], anchor="w", padx=12, pady=7)
        self.lbl.pack(side="left", fill="x", expand=True)
        self.cnt = tk.Label(self, text="", font=fonts["small"], anchor="e", padx=12)
        self.cnt.pack(side="right")

        for w in (self, self.lbl, self.cnt, self.ind):
            w.bind("<Enter>", self._enter)
            w.bind("<Leave>", self._leave)

    def bind_nav(self, on_press, on_motion, on_release):
        for w in (self, self.lbl, self.cnt, self.ind):
            w.bind("<ButtonPress-1>", lambda e: on_press(self.key, e))
            w.bind("<B1-Motion>", lambda e: on_motion(self.key, e))
            w.bind("<ButtonRelease-1>", lambda e: on_release(self.key, e))

    def _enter(self, _e):
        self.hover = True
        self._paint()

    def _leave(self, _e):
        self.hover = False
        self._paint()

    def set_count(self, text: str):
        self.cnt.config(text=text)

    def style(self, pal: dict):
        self._pal = pal
        self._paint()

    def set_active(self, active: bool):
        self.active = active
        self._paint()

    def begin_edit(self, on_done):
        """把标题换成输入框，回车 / 失焦确认，Esc 取消；on_done(text 或 None)。"""
        if self.entry is not None:
            self.entry.focus_set()
            return
        pal = self._pal
        if pal is None:
            return
        self._edit_done = False
        self.on_edit_done = on_done
        self.lbl.pack_forget()
        self.ent_var = tk.StringVar(value=self.title)
        e = tk.Entry(
            self,
            textvariable=self.ent_var,
            font=self.fonts["nav"],
            bg=pal["panel_hover"],
            fg=pal["ink"],
            insertbackground=pal["ink"],
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=pal["accent"],
            highlightcolor=pal["accent"],
            selectbackground=pal["sel"],
            selectforeground=pal["ink"],
        )
        e.pack(side="left", fill="x", expand=True, padx=(8, 6), ipady=4)
        e.bind("<Enter>", self._enter)
        e.bind("<Leave>", self._leave)
        e.bind("<Return>", lambda ev: self.finish_edit())
        e.bind("<Escape>", lambda ev: self.finish_edit(cancel=True))
        e.bind("<FocusOut>", lambda ev: self.finish_edit())
        self.entry = e
        e.focus_set()
        e.select_range(0, "end")
        e.icursor("end")

    def finish_edit(self, cancel: bool = False):
        if self.entry is None or self._edit_done:
            return
        self._edit_done = True
        ent, self.entry = self.entry, None
        text = None if cancel else (self.ent_var.get() if self.ent_var is not None else "")
        cb, self.on_edit_done = self.on_edit_done, None
        try:
            ent.destroy()
        except tk.TclError:
            pass
        if self.winfo_exists():
            self.lbl.pack(side="left", fill="x", expand=True)
            self._paint()
        if cb is not None:
            cb(text)

    def _paint(self):
        pal = self._pal
        if pal is None:
            return
        if self.active:
            bg, fg, ind, cnt = pal["accent_soft"], pal["accent"], pal["accent"], pal["accent"]
        elif self.hover:
            bg, fg, ind, cnt = pal["panel_hover"], pal["ink"], pal["sidebar"], pal["muted"]
        else:
            bg, fg, ind, cnt = pal["sidebar"], pal["ink2"], pal["sidebar"], pal["muted"]
        self.config(bg=bg)
        self.lbl.config(bg=bg, fg=fg)
        self.cnt.config(bg=bg, fg=cnt)
        self.ind.config(bg=ind)


class AddNavItem(tk.Frame):
    """侧边栏末尾的「＋ 新增栏目」行。"""

    def __init__(self, master, command, fonts: dict):
        super().__init__(master, cursor="hand2")
        self.command = command
        self.hover = False
        self._pal = None
        self.lbl = tk.Label(self, text="＋  新增栏目", font=fonts["sub"], anchor="w", padx=12, pady=7)
        self.lbl.pack(fill="x")
        for w in (self, self.lbl):
            w.bind("<Button-1>", lambda e: self.command())
            w.bind("<Enter>", self._enter)
            w.bind("<Leave>", self._leave)

    def _enter(self, _e):
        self.hover = True
        self._paint()

    def _leave(self, _e):
        self.hover = False
        self._paint()

    def style(self, pal: dict):
        self._pal = pal
        self._paint()

    def _paint(self):
        pal = self._pal
        if pal is None:
            return
        bg = pal["panel_hover"] if self.hover else pal["sidebar"]
        fg = pal["ink"] if self.hover else pal["muted"]
        self.config(bg=bg)
        self.lbl.config(bg=bg, fg=fg)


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
        self.theme_mode = self.cfg.get("theme", "auto")
        if self.theme_mode not in theme.THEME_MODES:
            self.theme_mode = "auto"
        self.pal = theme.palette(self.theme_mode)

        self.dpi = max(1.0, root.winfo_fpixels("1i") / 96.0)
        self.fonts = self._make_fonts()

        self.data_dir: Path | None = None
        self.data: PublicData | None = None
        self.error: str | None = None
        self.sig: tuple | None = None
        self.sync_kind = "idle"          # ok / err / idle
        self.current = "board"
        self.views: list[dict] = layout.default_views()
        self.settings_open = False
        self.settings_frame: tk.Frame | None = None
        self._add_var: tk.StringVar | None = None
        self.open_letters: set[str] = set()
        self.known_letters: set[str] = set()
        self.link_n = 0
        self.letter_n = 0

        # 侧边栏交互状态：拖动换位 / 双击改名 / 末尾 ＋ 新增
        self.add_item: AddNavItem | None = None
        self._press_key: str | None = None
        self._press_xy = (0, 0)
        self._drag_key: str | None = None
        self._drag_orig = -1
        self._drag_to = -1
        self._drop_ind: tk.Frame | None = None
        self._last_click: tuple[str, float] = ("", 0.0)
        self._rename_item: NavItem | None = None
        self._add_editing = False
        self._add_box: tk.Frame | None = None
        self._add_entry: tk.Entry | None = None
        self._add_msg: tk.Label | None = None

        self._build()
        self._style()

        arg_dir = getattr(args, "data_dir", None)
        if arg_dir:
            self.data_dir = Path(arg_dir)
        elif self.cfg.get("data_dir") and Path(self.cfg["data_dir"]).is_dir():
            self.data_dir = Path(self.cfg["data_dir"])
        else:
            self.data_dir = None

        self.views = self._views_for_dir()
        self._ensure_current()
        self._rebuild_nav()
        self._show_view_meta()
        self.reload(keep_scroll=False)

        if self.data_dir is None and not arg_dir:
            self.root.after(250, self._first_run)

        self.root.after(POLL_MS, self._poll)

    # ---------------- 字体 / 尺寸 ----------------

    def S(self, n: float) -> int:
        return max(1, int(round(n * self.dpi)))

    def _make_fonts(self) -> dict:
        fams = set(tkfont.families(self.root))
        ui = next((f for f in ("Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC") if f in fams), None)
        mono = next((f for f in ("Cascadia Mono", "Cascadia Code", "Consolas", "Menlo", "Courier New") if f in fams), None)

        def F(size, bold=False, family=None):
            kw = {"family": family or ui or self.root.tk.call("font", "actual", "TkDefaultFont", "-family"), "size": size}
            if bold:
                kw["weight"] = "bold"
            return tkfont.Font(self.root, **kw)

        return {
            "body": F(10),
            "bold": F(10, True),
            "small": F(8),
            "small_bold": F(8, True),
            "sub": F(9),
            "sub_bold": F(9, True),
            "h1": F(16, True),
            "h2": F(13, True),
            "h3": F(11, True),
            "bold_h1": F(16, True),
            "bold_h2": F(13, True),
            "bold_h3": F(11, True),
            "nav": F(10, True),
            "brand_mark": F(16, True),
            "mono": F(9, family=mono),
            "mono_small": F(8, family=mono),
        }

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

        self.nav_frame = tk.Frame(self.side)
        self.nav_frame.pack(fill="x", padx=self.S(12))
        self.navs: dict[str, NavItem] = {}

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
        self.vbar = ttk.Scrollbar(self.card, orient="vertical", command=self.text.yview, style="Area.Vertical.TScrollbar")
        self.vbar.grid(row=0, column=1, sticky="ns")
        self.text.configure(yscrollcommand=self.vbar.set)

        # 链接悬停手型（所有链接共用 "link" 标签；具体点击在 lnk* 标签上）
        self.text.tag_bind("link", "<Enter>", lambda e: self.text.config(cursor="hand2"))
        self.text.tag_bind("link", "<Leave>", lambda e: self.text.config(cursor="arrow"))

        # 滚轮 / 快捷键
        self.root.bind_all("<MouseWheel>", self._on_wheel)
        self.root.bind("<F5>", lambda e: self.manual_refresh())
        self.root.bind("<Control-r>", lambda e: self.manual_refresh())
        self.root.bind("<Control-R>", lambda e: self.manual_refresh())

    def _on_wheel(self, e):
        try:
            self.text.yview_scroll(int(-e.delta / 120), "units")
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
        self.nav_frame.configure(bg=pal["sidebar"])
        for item in self.navs.values():
            item.style(pal)
        if self.add_item is not None:
            self.add_item.style(pal)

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

        self.card.configure(bg=pal["panel"], highlightbackground=pal["line"], highlightcolor=pal["line"])
        self.text.configure(
            bg=pal["panel"],
            fg=pal["ink2"],
            selectbackground=pal["sel"],
            selectforeground=pal["ink"],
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

        self._apply_tags()
        self._apply_titlebar(theme.resolve(self.theme_mode) == "dark")
        self._paint_sync()
        self._paint_settings_btn()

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
                    spacing1=S(4 if lvl == 1 else (15 if lvl == 2 else 11)),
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

        T("meta", font=f["small"], foreground=pal["muted"])
        T("arrow", font=f["body"], foreground=pal["accent"])
        T("letter_subj", font=f["bold"], foreground=pal["ink"], spacing1=S(10), spacing3=S(4))
        T("letter_subj_b", font=f["bold"], foreground=pal["ink"])
        T("field_label", font=f["small_bold"], foreground=pal["muted"], spacing1=S(10), spacing3=0)
        T("field_val", font=f["body"], foreground=pal["ink2"], spacing1=S(1), spacing3=S(2))
        T("log_time", font=f["mono_small"], foreground=pal["muted"], spacing1=S(8), spacing3=S(3))
        T("log_text", font=f["body"], foreground=pal["ink2"], spacing1=S(8), spacing3=S(3))

        for cls in ("dsh", "kai", "warn", "other"):
            T(f"badge_{cls}", font=f["small_bold"], foreground=pal[cls], background=pal[f"{cls}_soft"])
            T(f"dot_{cls}", font=f["body"], foreground=pal[cls])

    def _paint_sync(self):
        pal = self.pal
        if self.sync_kind == "ok":
            self.sync_lbl.config(fg=pal["ok"])
        elif self.sync_kind == "err":
            self.sync_lbl.config(fg=pal["err"])
        else:
            self.sync_lbl.config(fg=pal["muted"], text="● 未连接")

    # ---------------- 栏目（视图） ----------------

    def _views_for_dir(self) -> list[dict]:
        if self.data_dir is None:
            return layout.default_views()
        return layout.get_layout(self.cfg, self.data_dir)

    def _ensure_current(self):
        keys = [layout.view_key(v) for v in self.views]
        if self.current not in keys:
            self.current = keys[0] if keys else "board"

    def _view_by_key(self, key: str) -> dict | None:
        for v in self.views:
            if layout.view_key(v) == key:
                return v
        return None

    def _doc_files(self) -> list[str]:
        return [v["file"] for v in self.views if v.get("kind") == "doc" and v.get("file")]

    def _rebuild_nav(self):
        for ch in self.nav_frame.winfo_children():
            ch.destroy()
        self.navs = {}
        self.add_item = None
        self._add_editing = False
        self._add_box = self._add_entry = self._add_msg = None
        self._drop_ind = None
        self._rename_item = None
        for v in self.views:
            key = layout.view_key(v)
            item = NavItem(self.nav_frame, key, v["title"], self.fonts)
            item.pack(fill="x", pady=self.S(1))
            item.bind_nav(self._nav_press, self._nav_motion, self._nav_release)
            item.style(self.pal)
            self.navs[key] = item
        self.add_item = AddNavItem(self.nav_frame, self._begin_add, self.fonts)
        self.add_item.pack(fill="x", pady=(self.S(2), 0))
        self.add_item.style(self.pal)

    # ---------------- 侧边栏：点击 / 拖动换位 / 双击改名 / ＋ 新增 ----------------

    def _finish_active_rename(self):
        item = self._rename_item
        if item is not None and item.entry is not None:
            item.finish_edit()

    def _nav_press(self, key: str, e):
        self._cancel_add()
        if self._rename_item is not None:
            self._finish_active_rename()
        self._press_key = key
        self._press_xy = (e.x_root, e.y_root)
        self._drag_key = None
        self._drag_orig = next((i for i, v in enumerate(self.views) if layout.view_key(v) == key), -1)
        self._drag_to = -1

    def _nav_motion(self, key: str, e):
        if self._press_key != key:
            return
        if self._drag_key is None:
            dx = abs(e.x_root - self._press_xy[0])
            dy = abs(e.y_root - self._press_xy[1])
            if dx < self.S(5) and dy < self.S(5):
                return
            if self._drag_orig < 0:
                return
            self._drag_key = key
            item = self.navs.get(key)
            if item is not None:
                item.config(cursor="fleur")
                item.lbl.config(cursor="fleur")
        self._drag_to = self._drop_index(e.y_root)
        self._paint_drop_indicator(self._drag_to)

    def _nav_release(self, key: str, e):
        if self._press_key != key:
            return
        self._press_key = None
        if self._drag_key == key:
            src, to = self._drag_orig, self._drag_to
            self._clear_drag()
            self._last_click = ("", 0.0)
            self._drop_view(src, to)
            return
        self._clear_drag()
        now = time.monotonic()
        lk, lt = self._last_click
        if lk == key and now - lt < 0.5:
            self._last_click = ("", 0.0)
            self._begin_rename(key)
        else:
            self._last_click = (key, now)
            self.show_view(key)

    def _drop_index(self, y_root: float) -> int:
        items = list(self.navs.values())
        for i, it in enumerate(items):
            try:
                mid = it.winfo_rooty() + it.winfo_height() / 2
            except tk.TclError:
                continue
            if y_root < mid:
                return i
        return len(items)

    def _paint_drop_indicator(self, idx: int):
        items = list(self.navs.values())
        if not items:
            return
        h = self.S(2)
        if self._drop_ind is None or not self._drop_ind.winfo_exists():
            self._drop_ind = tk.Frame(self.nav_frame, bg=self.pal["accent"], height=h, bd=0)
        ind = self._drop_ind
        top = self.nav_frame.winfo_rooty()
        if idx < len(items):
            y = items[idx].winfo_rooty() - top - self.S(2)
        else:
            last = items[-1]
            y = last.winfo_rooty() - top + last.winfo_height() + self.S(1)
        ind.place(x=0, y=max(0, y), relwidth=1, height=h)
        ind.lift()

    def _clear_drag(self):
        k = self._drag_key
        self._drag_key = None
        self._drag_orig = -1
        self._drag_to = -1
        if self._drop_ind is not None:
            try:
                self._drop_ind.place_forget()
            except tk.TclError:
                pass
        if k:
            item = self.navs.get(k)
            if item is not None:
                try:
                    item.config(cursor="hand2")
                    item.lbl.config(cursor="hand2")
                except tk.TclError:
                    pass

    def _drop_view(self, src: int, target: int):
        if not (0 <= src < len(self.views)) or target < 0:
            return
        new = layout.move_view(self.views, src, target)
        if [layout.view_key(v) for v in new] == [layout.view_key(v) for v in self.views]:
            return
        self.views = new
        self._apply_views(refresh=True)

    def _begin_rename(self, key: str):
        self._cancel_add()
        self._finish_active_rename()
        item = self.navs.get(key)
        if item is None:
            return
        self._rename_item = item
        item.begin_edit(lambda text: self._rename_done(key, text))

    def _rename_done(self, key: str, text):
        self._rename_item = None
        if text is None:
            return
        t = text.strip()
        if not t:
            return
        v = self._view_by_key(key)
        if v is None or t == v["title"]:
            return
        v["title"] = t
        self._apply_views(refresh=True)

    def _begin_add(self):
        if self.data_dir is None:
            messagebox.showinfo("新增栏目", "先打开一个数据目录，再新增栏目。", parent=self.root)
            return
        if self._add_editing:
            if self._add_entry is not None:
                self._add_entry.focus_set()
            return
        self._finish_active_rename()
        self._cancel_add()
        add = self.add_item
        if add is None or not add.winfo_exists():
            return
        pal, f, S = self.pal, self.fonts, self.S
        self._add_editing = True
        add.pack_forget()
        box = tk.Frame(self.nav_frame, bg=pal["sidebar"])
        box.pack(fill="x", pady=(S(2), 0))
        ent = tk.Entry(
            box,
            font=f["sub"],
            bg=pal["panel_hover"],
            fg=pal["ink"],
            insertbackground=pal["ink"],
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=pal["accent"],
            highlightcolor=pal["accent"],
            selectbackground=pal["sel"],
            selectforeground=pal["ink"],
        )
        ent.pack(fill="x", ipady=S(4))
        msg = tk.Label(box, text="", font=f["small"], fg=pal["err"], bg=pal["sidebar"], anchor="w", justify="left", wraplength=S(196))
        hint = tk.Label(
            box,
            text="回车确认 · Esc 取消\n新名字会新建 名字.md",
            font=f["small"],
            fg=pal["muted"],
            bg=pal["sidebar"],
            anchor="w",
            justify="left",
            wraplength=S(196),
        )
        hint.pack(fill="x", pady=(S(3), 0))
        self._add_box, self._add_entry, self._add_msg = box, ent, msg
        ent.bind("<Return>", lambda ev: self._commit_add())
        ent.bind("<Escape>", lambda ev: self._cancel_add())
        ent.bind("<FocusOut>", lambda ev: self._on_add_focus_out())
        ent.focus_set()

    def _on_add_focus_out(self):
        if not self._add_editing or self._add_entry is None:
            return
        if not self._add_entry.get().strip():
            self._cancel_add()

    def _show_add_error(self, msg: str):
        if self._add_msg is None or self._add_entry is None:
            return
        self._add_msg.config(text=msg)
        if not self._add_msg.winfo_ismapped():
            self._add_msg.pack(fill="x", pady=(self.S(3), 0), after=self._add_entry)
        self._add_entry.focus_set()

    def _commit_add(self):
        if not self._add_editing or self._add_entry is None:
            return
        raw = self._add_entry.get().strip()
        if not raw:
            self._cancel_add()
            return
        view, err = self._make_doc_view(raw)
        if view is None:
            self._show_add_error(err)
            return
        self._add_editing = False
        key = layout.view_key(view)
        self.views.append(view)
        self.current = key
        self._leave_settings()
        self._apply_views(refresh=False)

    def _cancel_add(self):
        if not self._add_editing:
            return
        self._add_editing = False
        box, self._add_box, self._add_entry, self._add_msg = self._add_box, None, None, None
        if box is not None:
            try:
                box.destroy()
            except tk.TclError:
                pass
        add = self.add_item
        try:
            if add is not None and add.winfo_exists() and not add.winfo_ismapped():
                add.pack(fill="x", pady=(self.S(2), 0))
        except tk.TclError:
            pass

    def _show_view_meta(self):
        if self.settings_open:
            self.title_lbl.config(text="设置")
            self.sub_lbl.config(text="数据目录 · 左侧栏目 · 外观")
        else:
            v = self._view_by_key(self.current) or (self.views[0] if self.views else None)
            if v is None:
                self.title_lbl.config(text="")
                self.sub_lbl.config(text="")
            elif v["kind"] == "doc":
                self.title_lbl.config(text=v["title"])
                self.sub_lbl.config(text=f"文档 · {v['file']} · 数据目录根下的 Markdown")
            else:
                _, sub = VIEW_INFO.get(v["kind"], ("", ""))
                self.title_lbl.config(text=v["title"])
                self.sub_lbl.config(text=sub)
        for k, item in self.navs.items():
            item.set_active((not self.settings_open) and k == self.current)
        self._paint_settings_btn()

    def _apply_views(self, refresh: bool = True):
        self.views = layout.normalize_views(self.views)
        self._ensure_current()
        if self.data_dir is not None:
            layout.set_layout(self.cfg, self.data_dir, self.views)
            config.save_config(self.cfg)
        self._rebuild_nav()
        self._update_chrome()
        self._show_view_meta()
        if self.settings_open:
            if refresh and self.settings_frame is not None:
                self._refresh_settings()
        else:
            self.render(keep_scroll=True)

    # ---------------- 设置页 ----------------

    def _leave_settings(self):
        if self.settings_frame is not None and (self.settings_open or self.settings_frame.winfo_ismapped()):
            self.settings_frame.pack_forget()
            self.card.pack(fill="both", expand=True)
        self.settings_open = False

    def open_settings(self):
        if self.settings_open:
            return
        self._cancel_add()
        self._finish_active_rename()
        self.settings_open = True
        if self.settings_frame is None:
            self.settings_frame = tk.Frame(self.holder, highlightthickness=1, bd=0)
        self.card.pack_forget()
        self.settings_frame.pack(fill="both", expand=True)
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
        sf.configure(bg=pal["panel"], highlightbackground=pal["line"], highlightcolor=pal["line"])
        for ch in sf.winfo_children():
            ch.destroy()
        self._add_var = None

        wrap = tk.Frame(sf, bg=pal["panel"])
        wrap.pack(fill="both", expand=True, padx=S(30), pady=(S(22), S(20)))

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

        # ---- 左侧栏目 ----
        row = section("左侧栏目")
        if self.data_dir is not None:
            self._mk_btn(row, "恢复默认", self._reset_views, padx=10, pady=3).pack(side="right")
        if self.data_dir is None:
            tk.Label(wrap, text="先在上面新建或打开一个数据目录，再设置栏目（改名、换位、新增文档页）。", font=f["body"], fg=pal["ink2"], bg=pal["panel"], anchor="w", justify="left", wraplength=S(760)).pack(fill="x", pady=(S(4), 0))
        else:
            tk.Label(wrap, text="侧边栏里也能直接操作：拖动换位、双击改名、点末尾「＋ 新增栏目」；这里可以 ↑ ↓ 换位、移除文档栏目。", font=f["small"], fg=pal["muted"], bg=pal["panel"], anchor="w").pack(fill="x", pady=(0, S(6)))
            rows_box = tk.Frame(wrap, bg=pal["panel"])
            rows_box.pack(fill="x")
            for i, v in enumerate(self.views):
                self._settings_row(rows_box, i, v)
            self._settings_add_form(wrap)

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

        # ---- 底栏 ----
        foot = tk.Frame(wrap, bg=pal["panel"])
        foot.pack(fill="x", pady=(S(24), 0))
        tk.Label(
            foot,
            text=f"v{__version__} · 资料留在本地数据目录，不进代码仓库；除「新建」「添加新文档」外不改动文件",
            font=f["small"],
            fg=pal["muted"],
            bg=pal["panel"],
            anchor="w",
        ).pack(side="left")
        self._mk_btn(foot, "完成", self.close_settings, primary=True, padx=18, pady=5).pack(side="right")

    def _settings_row(self, parent, i: int, view: dict):
        pal, f, S = self.pal, self.fonts, self.S
        row = tk.Frame(parent, bg=pal["panel"])
        row.pack(fill="x", pady=S(2))
        self._mk_btn(row, "↑", lambda: self._move_view(i, -1), padx=8, pady=2).pack(side="left")
        self._mk_btn(row, "↓", lambda: self._move_view(i, 1), padx=8, pady=2).pack(side="left", padx=(S(4), S(10)))

        default = view["file"][:-3] if view["kind"] == "doc" else layout.DEFAULT_TITLES.get(view["kind"], view["title"])
        var = tk.StringVar(value=view["title"])
        ent = tk.Entry(
            row,
            textvariable=var,
            font=f["sub_bold"],
            bg=pal["panel_hover"],
            fg=pal["ink"],
            insertbackground=pal["ink"],
            relief="flat",
            highlightthickness=1,
            highlightbackground=pal["line"],
            highlightcolor=pal["accent"],
            width=22,
        )
        ent.pack(side="left", ipady=S(3))

        def commit(_e=None, v=view, vv=var, dflt=default):
            t = vv.get().strip() or dflt
            if vv.get() != t:
                vv.set(t)
            if t != v["title"]:
                v["title"] = t
                self._apply_views(refresh=False)

        ent.bind("<Return>", commit)
        ent.bind("<FocusOut>", commit)

        if view["kind"] == "doc":
            self._mk_btn(row, "移除", lambda: self._remove_view(i), padx=10, pady=2).pack(side="right")
            tk.Label(row, text=view["file"], font=f["small"], fg=pal["muted"], bg=pal["panel"]).pack(side="left", padx=(S(10), 0))

    def _settings_add_form(self, parent):
        pal, f, S = self.pal, self.fonts, self.S
        box = tk.Frame(parent, bg=pal["panel"])
        box.pack(fill="x", pady=(S(14), 0))
        tk.Label(box, text="添加栏目", font=f["sub_bold"], fg=pal["muted"], bg=pal["panel"], anchor="w").pack(fill="x")
        line = tk.Frame(box, bg=pal["panel"])
        line.pack(fill="x", pady=(S(6), 0))
        var = tk.StringVar(value="")
        self._add_var = var
        ent = tk.Entry(
            line,
            textvariable=var,
            font=f["sub"],
            bg=pal["panel_hover"],
            fg=pal["ink"],
            insertbackground=pal["ink"],
            relief="flat",
            highlightthickness=1,
            highlightbackground=pal["line"],
            highlightcolor=pal["accent"],
            width=24,
        )
        ent.pack(side="left", ipady=S(4))
        ent.bind("<Return>", lambda e: self._add_doc_view())
        self._mk_btn(line, "添加", self._add_doc_view, primary=True, padx=14, pady=4).pack(side="left", padx=(S(8), 0))

        avail = self._available_docs()
        if avail:
            chips = tk.Frame(box, bg=pal["panel"])
            chips.pack(fill="x", pady=(S(8), 0))
            tk.Label(chips, text="已有文档：", font=f["small"], fg=pal["muted"], bg=pal["panel"]).pack(side="left")
            for name in avail:
                chip = FlatButton(chips, name, lambda n=name: self._fill_add_var(n), self.fonts, padx=S(8), pady=S(2))
                chip.style(pal["panel_hover"], pal["ink2"], pal["line"], pal["line"])
                chip.pack(side="left", padx=(S(6), 0))

        tk.Label(
            box,
            text="填已有文件名直接加为栏目；填新文件名会在数据目录里新建 名字.md（只此一次，其它时候只读）。",
            font=f["small"],
            fg=pal["muted"],
            bg=pal["panel"],
            anchor="w",
        ).pack(fill="x", pady=(S(5), 0))

    def _fill_add_var(self, name: str):
        if self._add_var is not None:
            self._add_var.set(name)

    def _available_docs(self) -> list[str]:
        if self.data_dir is None or not self.data_dir.is_dir():
            return []
        used = {v["file"].lower() for v in self.views if v.get("kind") == "doc" and v.get("file")}
        skip = {x.lower() for x in (data.BOARD_FILE, data.REGISTRY_FILE)}
        try:
            names = sorted(p.name for p in self.data_dir.glob("*.md") if p.is_file())
        except OSError:
            return []
        return [n for n in names if n.lower() not in used and n.lower() not in skip]

    def _make_doc_view(self, raw: str) -> tuple[dict | None, str]:
        """校验并（必要时）新建文档，返回 (栏目 dict, "") 或 (None, 错误提示)。"""
        if self.data_dir is None:
            return None, "还没有打开数据目录。"
        raw = (raw or "").strip()
        if not raw:
            return None, "先填文档文件名，例如：备忘.md"
        name = raw
        if any(ch in name for ch in '/\\:*?"<>|') or ".." in name:
            return None, "只填数据目录下的文件名，不要带路径或符号。例如：备忘.md"
        if not name.lower().endswith(".md"):
            name += ".md"
        if name.lower() in (data.BOARD_FILE.lower(), data.REGISTRY_FILE.lower()):
            return None, f"{name} 已经有专门的栏目了，换一个文件名吧。"
        if any(v.get("kind") == "doc" and v["file"].lower() == name.lower() for v in self.views):
            return None, f"「{name}」已经在左侧栏目里了。"
        stem = name[:-3]
        p = self.data_dir / name
        if p.exists() and not p.is_file():
            return None, f"数据目录里有个同名文件夹「{name}」，换一个文件名吧。"
        if not p.exists():
            try:
                p.write_text(f"# {stem}\n\n", encoding="utf-8", newline="\n")
            except OSError as exc:
                return None, f"没能在数据目录里新建 {name}：\n{type(exc).__name__}: {exc}"
        return {"kind": "doc", "title": stem, "file": name}, ""

    def _add_doc_view(self):
        if self.data_dir is None or self._add_var is None:
            return
        view, err = self._make_doc_view(self._add_var.get())
        if view is None:
            messagebox.showwarning("添加栏目", err, parent=self.root)
            return
        self.views.append(view)
        self._apply_views(refresh=True)

    def _move_view(self, index: int, delta: int):
        j = index + delta
        if not (0 <= index < len(self.views) and 0 <= j < len(self.views)):
            return
        self.views[index], self.views[j] = self.views[j], self.views[index]
        self._apply_views(refresh=True)

    def _remove_view(self, index: int):
        if not (0 <= index < len(self.views)) or self.views[index]["kind"] != "doc":
            return
        del self.views[index]
        self._apply_views(refresh=True)

    def _reset_views(self):
        self.views = layout.default_views()
        self._apply_views(refresh=True)

    # ---------------- 数据与刷新 ----------------

    def show_view(self, key: str):
        if key not in self.navs:
            return
        if not self.settings_open and key == self.current:
            return
        self._cancel_add()
        self.current = key
        self._leave_settings()
        self._show_view_meta()
        self.render(keep_scroll=False)

    def _first_run(self):
        if self.data_dir is None:
            self.choose_dir()

    def _suggest_dir(self) -> Path:
        if self.data_dir is not None and self.data_dir.is_dir():
            return self.data_dir
        if self.data_dir is not None and self.data_dir.parent.is_dir():
            return self.data_dir.parent
        if config.DEFAULT_SUGGEST.is_dir():
            return config.DEFAULT_SUGGEST
        if config.DEFAULT_SUGGEST.parent.is_dir():
            return config.DEFAULT_SUGGEST.parent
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

    def _adopt_dir(self, p: Path) -> None:
        """采用一个目录：已有资料就打开，空文件夹就新建骨架，否则提示、不写入。"""
        if not p.is_dir():
            messagebox.showwarning("目录不存在", f"找不到这个文件夹：\n{p}", parent=self.root)
            return
        if data.looks_like_public_area(p):
            self._set_data_dir(p, save=True)
            return
        if scaffold.is_empty_dir(p):
            try:
                scaffold.create_area(p)
            except (OSError, ValueError) as exc:
                messagebox.showerror(
                    "新建失败",
                    f"没能在下面这个文件夹里创建文档骨架：\n{p}\n\n{type(exc).__name__}: {exc}",
                    parent=self.root,
                )
                return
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
        if save:
            self.cfg["data_dir"] = str(self.data_dir)
            config.save_config(self.cfg)
        self.views = self._views_for_dir()
        self._ensure_current()
        self._leave_settings()
        self.known_letters = set()
        self.open_letters = set()
        self.sig = None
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
            self.pal = theme.palette(mode)
            self._style()
        if self.settings_open:
            self._refresh_settings()
        elif changed:
            self.render(keep_scroll=True)

    def manual_refresh(self):
        if self.data_dir is None:
            return
        self.reload(keep_scroll=True)

    def reload(self, keep_scroll: bool = True):
        if not self.data_dir or not self.data_dir.is_dir():
            self.data = None
            self.error = None
            self.sig = ()
            self.sync_kind = "idle"
            self._update_chrome()
            self.render(keep_scroll=False)
            return

        docs = self._doc_files()
        try:
            d = data.load(self.data_dir)
        except Exception as exc:  # 文件正被写入等，下一轮监听或手动刷新会重试
            self.error = f"{type(exc).__name__}: {exc}"
            self.data = None
            try:
                self.sig = data.signature(self.data_dir, docs)
            except Exception:
                self.sig = None
            self.sync_kind = "err"
            self._update_chrome()
            self.render(keep_scroll=False)
            return

        self.error = None
        self.data = d
        self.sig = data.signature(self.data_dir, docs)

        # 新来的待读信默认展开
        for l in d.pending:
            if l.key not in self.known_letters:
                self.known_letters.add(l.key)
                self.open_letters.add(l.key)
        for l in d.read:
            self.known_letters.add(l.key)

        self.sync_kind = "ok"
        self._update_chrome()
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
        d = self.data
        counts = {}
        if d is not None:
            counts = {
                "board": f"{len(d.sections)} 节",
                "registry": f"{len(d.topics)} 项",
                "mail": f"{len(d.pending)} 待读",
                "logs": f"{d.log_count} 条",
            }
        for v in self.views:
            item = self.navs.get(layout.view_key(v))
            if item is None:
                continue
            item.set_count(counts.get(v["kind"], "") if d is not None and v["kind"] != "doc" else "")
        self._apply_brand()
        if self.sync_kind == "ok":
            self.sync_lbl.config(text="● 已同步 " + time.strftime("%H:%M:%S"))
        elif self.sync_kind == "err":
            self.sync_lbl.config(text="● 读取失败，等待恢复")
        else:
            self.sync_lbl.config(text="● 未连接")
        self._paint_sync()

    def _poll(self):
        try:
            if self.data_dir and self.data_dir.is_dir():
                sig = data.signature(self.data_dir, self._doc_files())
                if sig != self.sig:
                    self.reload(keep_scroll=True)
        except Exception:
            traceback.print_exc()
        self.root.after(POLL_MS, self._poll)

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

    def toggle_letter(self, key: str):
        if key in self.open_letters:
            self.open_letters.discard(key)
        else:
            self.open_letters.add(key)
        self.render(keep_scroll=True)

    def render(self, keep_scroll: bool = True):
        if self.settings_open:
            return
        t = self.text
        try:
            frac = t.yview()[0] if keep_scroll else 0.0
        except tk.TclError:
            frac = 0.0
        t.config(state="normal")
        t.delete("1.0", "end")
        self.link_n = 0
        self.letter_n = 0
        w = Doc(self, t)

        view = self._view_by_key(self.current)
        if self.error:
            self._render_error(w)
        elif self.data is None:
            self._render_nodata(w)
        elif view is None:
            self._render_nodata(w)
        elif view["kind"] == "doc":
            self._render_doc(w, view)
        else:
            {
                "board": self._render_board,
                "registry": self._render_registry,
                "mail": self._render_mail,
                "logs": self._render_logs,
            }[view["kind"]](w)

        t.config(state="disabled")
        t.yview_moveto(frac if keep_scroll else 0.0)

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

    def _render_doc(self, w: Doc, view: dict):
        rel = view.get("file", "")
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
            w.ins(view["title"], "h2")
            w.nl()
            w.ins(f"数据目录里还没有这个文件：{rel}", "para")
            w.nl()
            w.ins("在数据目录里新建它（Markdown 文本，UTF-8），保存后这里会自动刷新显示。", "para")
            w.nl()
            return
        blocks = parse_blocks(text)
        if not blocks:
            w.ins(view["title"], "h2")
            w.nl()
            w.ins("（这个文件还是空的）", "para")
            w.nl()
            return
        w.blocks(blocks)

    def _render_board(self, w: Doc):
        d = self.data
        if d.board_intro:
            w.blocks(d.board_intro)
            w.nl()
        if not d.sections:
            w.ins("公告板还是空的。", "para")
            w.nl()
            return
        for sec in d.sections:
            cls = board_class(sec.title)
            w.ins("●  ", f"dot_{cls}")
            w.ins(sec.title, "h2")
            if sec.updated:
                w.ins("    最后更新 " + sec.updated, "meta")
            w.nl()
            w.blocks(sec.blocks)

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
            w.inline(t.topic, ("h3",), bold="bold_h3")
            w.nl()
            w.ins(" " + (t.owner or "—") + " ", f"badge_{who_class(t.owner)}")
            w.nl()
            for label, raw in zip(labels, (t.status, t.next, t.where)):
                w.ins(label, "field_label")
                w.nl()
                w.inline(raw or "—", ("field_val",))
                w.nl()
        if d.registry_more:
            w.nl()
            w.blocks(d.registry_more)

    def _render_mail(self, w: Doc):
        d = self.data
        groups = (
            ("待读", d.pending, "信箱里还没被读走的信"),
            ("已读", d.read, "读完移到 已读\\ 存档"),
        )
        for gi, (name, letters, desc) in enumerate(groups):
            if gi:
                w.nl()
            w.ins(name, "h2")
            w.ins(f"    {desc} · {len(letters)} 封", "meta")
            w.nl()
            if not letters:
                w.ins("（暂无）", "para")
                w.nl()
                continue
            for l in letters:
                key = l.key
                opened = key in self.open_letters
                lt = self.bind_letter(key)
                w.ins("▾ " if opened else "▸ ", "arrow", lt)
                direction = (l.sender or "?") + (" → " + l.receiver if l.receiver else "")
                w.ins(" " + direction + " ", f"badge_{who_class(l.sender)}", lt)
                w.ins(" ", lt)
                w.inline(l.subject or "（无主题）", ("letter_subj", lt), bold="letter_subj_b")
                w.ins("    " + l.time, "meta", lt)
                if l.pending:
                    w.ins("    信箱\\" + l.folder, "meta", lt)
                w.nl()
                if opened:
                    w.blocks(l.blocks, indent=True)
                    w.nl()

    def _render_logs(self, w: Doc):
        d = self.data
        if not d.logs:
            w.ins("还没有日志。", "para")
            w.nl()
            return
        for mi, m in enumerate(d.logs):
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
                    w.ins(" " + e.who + " ", f"badge_{who_class(e.who)}")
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
