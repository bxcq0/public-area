"""Tkinter 界面：侧边栏四块导航 + 只读文档卡片 + 自动监听刷新。

平时只读：不改数据目录、不发网络请求；唯一的写入是用户点「新建公共区…」
时在空文件夹里生成骨架（scaffold.py）。配置写在用户目录（config.py）。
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
from . import config, data, scaffold, theme
from .data import PublicData
from .markdown import inline_tokens

ORDER = ("board", "registry", "mail", "logs")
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
    def __init__(self, master, key: str, title: str, command, fonts: dict):
        super().__init__(master, cursor="hand2")
        self.key = key
        self.command = command
        self.active = False
        self.hover = False
        self._pal = None

        self.ind = tk.Frame(self, width=3)
        self.ind.pack(side="left", fill="y")
        self.lbl = tk.Label(self, text=title, font=fonts["nav"], anchor="w", padx=12, pady=7)
        self.lbl.pack(side="left", fill="x", expand=True)
        self.cnt = tk.Label(self, text="", font=fonts["small"], anchor="e", padx=12)
        self.cnt.pack(side="right")

        for w in (self, self.lbl, self.cnt, self.ind):
            w.bind("<Button-1>", self._click)
            w.bind("<Enter>", self._enter)
            w.bind("<Leave>", self._leave)

    def _click(self, _e):
        self.command(self.key)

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
        self.open_letters: set[str] = set()
        self.known_letters: set[str] = set()
        self.link_n = 0
        self.letter_n = 0

        self._build()
        self._style()

        arg_dir = getattr(args, "data_dir", None)
        if arg_dir:
            self.data_dir = Path(arg_dir)
        elif self.cfg.get("data_dir") and Path(self.cfg["data_dir"]).is_dir():
            self.data_dir = Path(self.cfg["data_dir"])
        else:
            self.data_dir = None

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
        root.title("公共区 · 交接台")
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
        self.mark = tk.Label(self.brand, text="公", font=self.fonts["brand_mark"], fg="#ffffff", padx=self.S(10), pady=self.S(6))
        self.mark.pack(side="left")
        btxt = tk.Frame(self.brand)
        btxt.pack(side="left", padx=(self.S(11), 0))
        self.brand_eyebrow = tk.Label(btxt, text="PUBLIC AREA · 交接台", font=self.fonts["small"], anchor="w")
        self.brand_eyebrow.pack(fill="x")
        self.brand_title = tk.Label(btxt, text="公共区", font=self.fonts["h2"], anchor="w")
        self.brand_title.pack(fill="x")

        self.nav_frame = tk.Frame(self.side)
        self.nav_frame.pack(fill="x", padx=self.S(12))
        self.navs: dict[str, NavItem] = {}
        for key in ORDER:
            item = NavItem(self.nav_frame, key, VIEW_INFO[key][0], self.show_view, self.fonts)
            item.pack(fill="x", pady=self.S(1))
            self.navs[key] = item

        self.bottom = tk.Frame(self.side)
        self.bottom.pack(side="bottom", fill="x", padx=self.S(18), pady=(self.S(8), self.S(16)))

        st_row = tk.Frame(self.bottom)
        st_row.pack(fill="x", pady=(0, self.S(12)))
        self.status_dot = tk.Label(st_row, text="●", font=self.fonts["small"])
        self.status_dot.pack(side="left")
        self.status_lbl = tk.Label(st_row, text="自动监听中 · 每 1.5 秒", font=self.fonts["small"], anchor="w")
        self.status_lbl.pack(side="left", padx=(self.S(5), 0))

        self.dir_cap = tk.Label(self.bottom, text="数据目录", font=self.fonts["small_bold"], anchor="w")
        self.dir_cap.pack(fill="x")
        self.path_lbl = tk.Label(
            self.bottom,
            text="未选择",
            font=self.fonts["small"],
            anchor="w",
            justify="left",
            wraplength=self.S(198),
        )
        self.path_lbl.pack(fill="x", pady=(self.S(1), self.S(8)))

        self.btn_new = FlatButton(self.bottom, "新建公共区…", self.new_area, self.fonts, anchor="w", pady=self.S(5))
        self.btn_new.pack(fill="x", pady=(0, self.S(6)))
        self.btn_dir = FlatButton(self.bottom, "打开已有公共区…", self.choose_dir, self.fonts, anchor="w", pady=self.S(5))
        self.btn_dir.pack(fill="x", pady=(0, self.S(6)))
        self.btn_theme = FlatButton(self.bottom, theme.THEME_LABELS[self.theme_mode], self.cycle_theme, self.fonts, anchor="w", pady=self.S(5))
        self.btn_theme.pack(fill="x")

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

        self.bottom.configure(bg=pal["sidebar"])
        self.status_dot.master.configure(bg=pal["sidebar"])
        self.status_dot.configure(bg=pal["sidebar"], fg=pal["ok"])
        self.status_lbl.configure(bg=pal["sidebar"], fg=pal["muted"])
        self.dir_cap.configure(bg=pal["sidebar"], fg=pal["muted"])
        self.path_lbl.configure(bg=pal["sidebar"], fg=pal["ink2"])
        self.btn_new.style(pal["sidebar"], pal["ink2"], pal["panel_hover"], pal["line"])
        self.btn_dir.style(pal["sidebar"], pal["ink2"], pal["panel_hover"], pal["line"])
        self.btn_theme.style(pal["sidebar"], pal["ink2"], pal["panel_hover"], pal["line"])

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
            self.sync_lbl.config(fg=pal["muted"], text="● 未连接数据")

    # ---------------- 数据与刷新 ----------------

    def _show_view_meta(self):
        title, sub = VIEW_INFO[self.current]
        self.title_lbl.config(text=title)
        self.sub_lbl.config(text=sub)
        for k, item in self.navs.items():
            item.set_active(k == self.current)

    def show_view(self, key: str):
        if key not in VIEW_INFO or key == self.current:
            return
        self.current = key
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
        """选一个文件夹：已有公共区直接打开；空文件夹自动新建公共区。"""
        init = Path(initial) if initial is not None else self._suggest_dir()
        chosen = filedialog.askdirectory(
            parent=self.root,
            initialdir=str(init),
            mustexist=True,
            title="选择公共区数据目录（已有公共区直接打开；空文件夹会自动新建）",
        )
        if not chosen:
            return False
        self._adopt_dir(Path(chosen))
        return True

    def new_area(self, initial=None) -> None:
        """新建公共区：选一个空文件夹，自动生成整套骨架。"""
        init = Path(initial) if initial is not None else self._suggest_dir()
        chosen = filedialog.askdirectory(
            parent=self.root,
            initialdir=str(init),
            mustexist=True,
            title="新建公共区：选一个空文件夹（会自动生成 公告板 / 登记表 / 协议 / 信箱 / 日志）",
        )
        if not chosen:
            return
        p = Path(chosen)
        if data.looks_like_public_area(p):
            if messagebox.askyesno(
                "已经是公共区",
                f"{p}\n\n里面已经是一个公共区了，没有改动任何文件。\n直接打开它吗？",
                parent=self.root,
            ):
                self._set_data_dir(p, save=True)
            return
        self._adopt_dir(p)

    def _adopt_dir(self, p: Path) -> None:
        """采用一个目录：是公共区就打开，是空文件夹就新建骨架，否则提示、不写入。"""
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
                    f"没能在下面这个文件夹里创建公共区：\n{p}\n\n{type(exc).__name__}: {exc}",
                    parent=self.root,
                )
                return
            self._set_data_dir(p, save=True)
            return
        messagebox.showwarning(
            "这个文件夹不行",
            "这个文件夹既不是空的，里面也没有公共区（公告板.md / 登记表.md）。\n"
            "为了不动到已有文件，软件不会往这里写任何东西。\n\n"
            "· 想新建公共区：选一个空文件夹（可在选择框里点「新建文件夹」）\n"
            "· 想打开已有公共区：选里面有 公告板.md 的目录",
            parent=self.root,
        )

    def _set_data_dir(self, p: Path, save: bool = False):
        self.data_dir = Path(p)
        if save:
            self.cfg["data_dir"] = str(self.data_dir)
            config.save_config(self.cfg)
        self.known_letters = set()
        self.open_letters = set()
        self.sig = None
        self.reload(keep_scroll=False)

    def cycle_theme(self):
        modes = theme.THEME_MODES
        nxt = modes[(modes.index(self.theme_mode) + 1) % len(modes)]
        self.theme_mode = nxt
        self.cfg["theme"] = nxt
        config.save_config(self.cfg)
        self.btn_theme.config(text=theme.THEME_LABELS[nxt])
        self.pal = theme.palette(nxt)
        self._style()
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

    def _update_chrome(self):
        d = self.data
        if d is not None:
            self.navs["board"].set_count(f"{len(d.sections)} 节")
            self.navs["registry"].set_count(f"{len(d.topics)} 项")
            self.navs["mail"].set_count(f"{len(d.pending)} 待读")
            self.navs["logs"].set_count(f"{d.log_count} 条")
        else:
            for item in self.navs.values():
                item.set_count("")
        self.path_lbl.config(text=str(self.data_dir) if self.data_dir else "未选择（用下面两个按钮）")
        if self.sync_kind == "ok":
            self.sync_lbl.config(text="● 已同步 " + time.strftime("%H:%M:%S"))
        elif self.sync_kind == "err":
            self.sync_lbl.config(text="● 读取失败，等待恢复")
        else:
            self.sync_lbl.config(text="● 未连接数据")
        self._paint_sync()

    def _poll(self):
        try:
            if self.data_dir and self.data_dir.is_dir():
                sig = data.signature(self.data_dir)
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

        if self.error:
            self._render_error(w)
        elif self.data is None:
            self._render_nodata(w)
        else:
            {
                "board": self._render_board,
                "registry": self._render_registry,
                "mail": self._render_mail,
                "logs": self._render_logs,
            }[self.current](w)

        t.config(state="disabled")
        t.yview_moveto(frac if keep_scroll else 0.0)

    def _render_nodata(self, w: Doc):
        w.ins("还没有连接公共区", "h2")
        w.nl()
        w.ins("在左下角选一个数据存放位置：", "para")
        w.nl()
        w.ins("•  ", "bullet_mark")
        w.ins("新建公共区…", "bullet", "bold")
        w.ins("  —— 选一个空文件夹，自动生成 公告板.md、登记表.md、协议.md、信箱\\（两个成员信箱）、已读\\、日志\\", "bullet")
        w.nl()
        w.ins("•  ", "bullet_mark")
        w.ins("打开已有公共区…", "bullet", "bold")
        w.ins("  —— 选已经有 公告板.md 的目录；如果选到空文件夹，也会自动新建一套。", "bullet")
        w.nl()
        w.ins("选一次就会记住，以后打开直接进入。平时软件只读：只有「新建公共区」会往空文件夹里写骨架，其余时候不改任何文件；资料留在本机，不进代码仓库。", "para")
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

    ap = argparse.ArgumentParser(prog="public-area", description="公共区桌面端（只读查看器）")
    ap.add_argument("--data-dir", help="直接指定公共区数据目录（不覆盖已保存的配置）")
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
