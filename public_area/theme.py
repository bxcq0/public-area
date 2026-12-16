"""配色与系统主题探测。"""
from __future__ import annotations

import re

LIGHT = {
    "bg": "#f5f3ed",
    "sidebar": "#efebe1",
    "panel": "#fffdf9",
    "panel_hover": "#f7f2e8",
    "ink": "#1f2328",
    "ink2": "#434b57",
    "muted": "#7c8594",
    "line": "#e6e0d2",
    "line_strong": "#d5ccba",
    "accent": "#c2410c",
    "accent_soft": "#ffedd9",
    "accent_fg": "#ffffff",
    "dsh": "#1d4ed8",
    "dsh_soft": "#e9effd",
    "kai": "#047857",
    "kai_soft": "#e1f4ed",
    "warn": "#a16207",
    "warn_soft": "#fdf3cf",
    "other": "#475569",
    "other_soft": "#eef1f5",
    "code_bg": "#f1ece0",
    "code_fg": "#8a3b12",
    "sel": "#ffdcb8",
    "ok": "#15803d",
    "err": "#b91c1c",
}

DARK = {
    "bg": "#12151a",
    "sidebar": "#0e1116",
    "panel": "#1a1e25",
    "panel_hover": "#20252d",
    "ink": "#e9ebf0",
    "ink2": "#c3c9d3",
    "muted": "#8c94a3",
    "line": "#2a303a",
    "line_strong": "#3b4250",
    "accent": "#fb923c",
    "accent_soft": "#2c1f12",
    "accent_fg": "#1f1305",
    "dsh": "#84aaff",
    "dsh_soft": "#1a2538",
    "kai": "#4fd1a1",
    "kai_soft": "#11291f",
    "warn": "#fbbf24",
    "warn_soft": "#2c2513",
    "other": "#9aa7ba",
    "other_soft": "#222934",
    "code_bg": "#242b34",
    "code_fg": "#fdba74",
    "sel": "#3b2a1a",
    "ok": "#34d399",
    "err": "#f87171",
}

PALETTES = {"light": LIGHT, "dark": DARK}
THEME_MODES = ("auto", "light", "dark")
THEME_LABELS = {"auto": "主题：自动", "light": "主题：浅色", "dark": "主题：深色"}
DEFAULT_ACCENT = {"light": "#c2410c", "dark": "#fb923c"}

_HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def normalize_accent(value) -> str:
    """自定义主题色：空 / 非法 → ""（用默认橙色）；3 位缩写展开成 6 位小写。"""
    s = str(value or "").strip()
    if not _HEX_RE.match(s):
        return ""
    if len(s) == 4:
        s = "#" + "".join(ch * 2 for ch in s[1:])
    return s.lower()


def _rgb(hex_color: str) -> tuple[int, int, int]:
    s = hex_color.lstrip("#")
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def _hex(r: float, g: float, b: float) -> str:
    return f"#{max(0, min(255, int(round(r)))):02x}{max(0, min(255, int(round(g)))):02x}{max(0, min(255, int(round(b)))):02x}"


def blend(fg: str, bg: str, ratio: float) -> str:
    """把 fg 按比例混进 bg。"""
    fr, fg_, fb = _rgb(fg)
    br, bg_, bb = _rgb(bg)
    ratio = max(0.0, min(1.0, ratio))
    return _hex(br + (fr - br) * ratio, bg_ + (fg_ - bg_) * ratio, bb + (fb - bb) * ratio)


def _rel_lum(hex_color: str) -> float:
    """WCAG 相对亮度 0..1。"""
    def lin(v: float) -> float:
        v = v / 255.0
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = _rgb(hex_color)
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast(a: str, b: str) -> float:
    la, lb = _rel_lum(a), _rel_lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _fit_on(c: str, bg: str, toward: str, target: float = 4.0) -> str:
    """颜色落在 bg 上对比度不够时，逐步往 toward 混，直到够读（尽量保留原色）。"""
    if contrast(c, bg) >= target:
        return c
    for i in range(1, 21):
        cand = blend(toward, c, i / 20.0)
        if contrast(cand, bg) >= target:
            return cand
    return toward


def with_accent(pal: dict, accent, mode: str) -> dict:
    """把自定义主题色套到当前主题的色板上，派生浅底/选中色/按钮文字色。

    mode 是解析后的 "light" / "dark"：浅色下太浅的颜色自动压深，深色下太暗的自动提亮，
    保证选中栏目、链接、主按钮文字都看得清。
    """
    c = normalize_accent(accent)
    out = dict(pal)
    if not c:
        return out
    dark = mode == "dark"
    panel = out["panel"]
    c = _fit_on(c, panel, "#ffffff" if dark else "#12151a", 4.0)
    out["accent"] = c
    out["accent_soft"] = blend(c, panel, 0.15 if dark else 0.12)
    out["sel"] = blend(c, panel, 0.30 if dark else 0.24)
    out["accent_fg"] = "#ffffff" if contrast("#ffffff", c) >= contrast("#12151a", c) else "#12151a"
    out["code_fg"] = c
    return out


def system_theme() -> str:
    """Windows：读注册表 AppsUseLightTheme；读不到就当浅色。"""
    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        )
        try:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return "light" if int(val) == 1 else "dark"
        finally:
            winreg.CloseKey(key)
    except OSError:
        return "light"


def resolve(mode: str) -> str:
    if mode in ("light", "dark"):
        return mode
    return system_theme()


def palette(mode: str, accent=None) -> dict:
    """当前主题色板；accent 传合法十六进制色时覆盖默认橙色主题色。"""
    resolved = resolve(mode)
    return with_accent(PALETTES[resolved], accent, resolved)
