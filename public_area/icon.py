"""窗口图标：内嵌 64x64 PNG（base64），不依赖额外数据文件，单文件 exe 里也能用。"""

from __future__ import annotations

import tkinter as tk

_PNG_B64 = (
    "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"
)


def apply(root: tk.Tk):
    """给窗口加上图标（标题栏 / 任务栏）；失败不影响使用，返回 PhotoImage 供调用方保活。"""
    try:
        img = tk.PhotoImage(data=_PNG_B64)
        root.iconphoto(True, img)
        return img
    except Exception:
        return None
