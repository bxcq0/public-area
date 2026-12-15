"""配色与系统主题探测。"""
from __future__ import annotations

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


def palette(mode: str) -> dict:
    return PALETTES[resolve(mode)]
