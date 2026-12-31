"""Tkinter transparent click-through line overlay plus an embedded panel."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import tkinter as tk
from typing import Callable, Optional, Tuple

import config

import win32gui

from window_watcher import EVENT_CHANGED, WindowState, WindowWatcher


GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
GA_ROOT = 2
HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
LWA_COLORKEY = 0x00000001


def _colorref(color: str) -> int:
    value = color.lstrip("#")
    r = int(value[0:2], 16)
    g = int(value[2:4], 16)
    b = int(value[4:6], 16)
    return r | (g << 8) | (b << 16)


class Overlay:
    def __init__(
        self,
        on_solve: Callable[[], None],
        on_clear: Callable[[], None],
        on_quit: Optional[Callable[[], None]] = None,
    ):
        self.root = tk.Tk()
        self.root.withdraw()

        self._overlay = tk.Toplevel(self.root)
        self._overlay.overrideredirect(True)
        self._overlay.attributes("-topmost", True)
        self._overlay.attributes("-transparentcolor", config.OVERLAY_TRANSPARENT)
        self._overlay.configure(bg=config.OVERLAY_TRANSPARENT)
        self._overlay.withdraw()

        self.canvas = tk.Canvas(
            self._overlay,
            bg=config.OVERLAY_TRANSPARENT,
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack(fill="both", expand=True)

        self._panel = tk.Toplevel(self.root)
        self._panel.overrideredirect(True)
        self._panel.attributes("-topmost", True)
        self._panel.withdraw()

        panel_frame = tk.Frame(self._panel, padx=6, pady=4, bd=1, relief="solid")
        panel_frame.pack(fill="both", expand=True)
        panel_frame.columnconfigure(0, weight=1)
        panel_frame.columnconfigure(1, weight=1)
        tk.Button(panel_frame, text="Solve it", width=10, command=on_solve).grid(
            row=0, column=0, padx=(0, 4), sticky="we"
        )
        tk.Button(panel_frame, text="Clear", width=8, command=on_clear).grid(
            row=0, column=1, padx=(0, 4), sticky="we"
        )
        if on_quit is not None:
            tk.Button(panel_frame, text="\u00d7", width=2, command=on_quit).grid(
                row=0, column=2, sticky="we"
            )
        self._status = tk.Label(
            panel_frame, text="ready", anchor="center", justify="center"
        )
        self._status.grid(row=1, column=0, columnspan=3, sticky="we", pady=(4, 0))

        self._panel.update_idletasks()
        self._panel_size = (
            max(config.PANEL_WIDTH, self._panel.winfo_reqwidth()),
            max(1, self._panel.winfo_reqheight()),
        )

        self._overlay_shown = False
        self._panel_shown = False
        self._geom: Optional[Tuple[int, int, int, int]] = None
        panel_w, panel_h = self._panel_size
        screen_w = self.root.winfo_screenwidth()
        px = max(config.PANEL_MARGIN, (screen_w - panel_w) // 2)
        py = config.PANEL_MARGIN
        self._panel_pos: Optional[Tuple[int, int]] = (px, py)
        self._panel.geometry(f"{panel_w}x{panel_h}+{px}+{py}")
        self._board = None
        self._solution = None
        self._unsubscribe_window: Optional[Callable[[], None]] = None
        self._applied_state = WindowState(None, None, False, False)

        self.root.update_idletasks()
        self.root.update()
        self._apply_click_through()
        self._apply_panel_style()
        self._show_panel()

    # ----------------------------------------------------------- win32 setup
    def _wrapper_hwnd(self, widget=None) -> Optional[int]:
        target = self._overlay if widget is None else widget
        try:
            hwnd = target.winfo_id()
            root = win32gui.GetAncestor(hwnd, GA_ROOT)
            if root:
                return root
            parent = win32gui.GetParent(hwnd)
            return parent or hwnd
        except Exception:
            return None

    def _apply_click_through(self) -> None:
        hwnd = self._wrapper_hwnd(self._overlay)
        if not hwnd:
            return
        try:
            style = win32gui.GetWindowLong(hwnd, GWL_EXSTYLE)
            style |= (
                WS_EX_LAYERED
                | WS_EX_TRANSPARENT
                | WS_EX_TOOLWINDOW
                | WS_EX_NOACTIVATE
            )
            win32gui.SetWindowLong(hwnd, GWL_EXSTYLE, style)
            win32gui.SetWindowPos(
                hwnd,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            )
        except Exception:
            pass
        try:
            user32 = ctypes.windll.user32
            user32.SetLayeredWindowAttributes.argtypes = [
                wintypes.HWND,
                wintypes.DWORD,
                wintypes.BYTE,
                wintypes.DWORD,
            ]
            user32.SetLayeredWindowAttributes.restype = wintypes.BOOL
            user32.SetLayeredWindowAttributes(
                hwnd, _colorref(config.OVERLAY_TRANSPARENT), 0, LWA_COLORKEY
            )
        except Exception:
            pass

    def _apply_panel_style(self) -> None:
        hwnd = self._wrapper_hwnd(self._panel)
        if not hwnd:
            return
        try:
            style = win32gui.GetWindowLong(hwnd, GWL_EXSTYLE)
            style |= WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
            style &= ~(WS_EX_TRANSPARENT | WS_EX_LAYERED)
            win32gui.SetWindowLong(hwnd, GWL_EXSTYLE, style)
            win32gui.SetWindowPos(
                hwnd,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            )
        except Exception:
            pass

    # -------------------------------------------------------- window state
    @property
    def applied_state(self) -> WindowState:
        return self._applied_state

    def bind_window_watcher(self, watcher: WindowWatcher) -> None:
        self.unbind_window_watcher()
        self._unsubscribe_window = watcher.subscribe(
            EVENT_CHANGED, self._on_window_state_changed
        )
        self.apply_window_state(watcher.state)

    def unbind_window_watcher(self) -> None:
        if self._unsubscribe_window is not None:
            self._unsubscribe_window()
            self._unsubscribe_window = None

    def window_active(self, state: WindowState) -> bool:
        return (
            state.hwnd is not None
            and not state.minimized
            and state.rect is not None
            and state.foreground
        )

    def apply_window_state(self, state: WindowState) -> None:
        self._applied_state = state
        if state.hwnd is None:
            self.show_panel_only()
            return

        rect = state.rect
        if rect is None or not self.window_active(state):
            self.hide_overlay()
            return

        self.sync(rect)
        self.show_overlay()

    def _on_window_state_changed(
        self,
        _old_state: WindowState,
        new_state: WindowState,
    ) -> None:
        self.apply_window_state(new_state)

    # ------------------------------------------------------------- panel api
    def set_status(self, text: str) -> None:
        if self._status.cget("text") != text:
            self._status.configure(text=text)

    # ----------------------------------------------------------- overlay api
    def sync(self, rect: Tuple[int, int, int, int]) -> None:
        if rect == self._geom:
            return
        self._geom = rect
        x, y, w, h = rect
        self._overlay.geometry(f"{w}x{h}+{x}+{y}")
        self.canvas.configure(width=w, height=h)

        panel_w, panel_h = self._panel_size
        px = x + max(config.PANEL_MARGIN, (w - panel_w) // 2)
        py = y + config.PANEL_MARGIN
        px = min(px, x + max(0, w - panel_w))
        py = min(py, y + max(0, h - panel_h))
        self._panel_pos = (px, py)
        self._panel.geometry(f"{panel_w}x{panel_h}+{px}+{py}")

    def panel_local_rect(self) -> Optional[Tuple[int, int, int, int]]:
        if self._geom is None or self._panel_pos is None:
            return None
        x, y, _w, _h = self._geom
        px, py = self._panel_pos
        panel_w, panel_h = self._panel_size
        return px - x, py - y, panel_w, panel_h

    def visible_panel_local_rect(self) -> Optional[Tuple[int, int, int, int]]:
        if not self._panel_shown:
            return None
        return self.panel_local_rect()

    def show_solution(self, board, solution) -> None:
        self._board = board
        self._solution = solution
        self._redraw()

    def clear(self) -> None:
        self._board = None
        self._solution = None
        self.canvas.delete("all")

    def _show_lines(self) -> None:
        if self._overlay_shown:
            return
        self._overlay_shown = True
        self._overlay.deiconify()
        self._overlay.attributes("-topmost", True)
        self._overlay.lift()
        self._apply_click_through()
        self._raise_topmost(self._overlay)

    def _hide_lines(self) -> None:
        if not self._overlay_shown:
            return
        self._overlay_shown = False
        self._overlay.withdraw()

    def _show_panel(self) -> None:
        if self._panel_shown:
            return
        self._panel_shown = True
        self._panel.deiconify()
        self._panel.attributes("-topmost", True)
        self._apply_panel_style()
        self._panel.lift()
        self._raise_topmost(self._panel)

    def _hide_panel(self) -> None:
        if not self._panel_shown:
            return
        self._panel_shown = False
        self._panel.withdraw()

    def show_overlay(self) -> None:
        self._show_lines()
        self._show_panel()

    def show_panel_only(self) -> bool:
        if self._panel_pos is None:
            return False
        self._hide_lines()
        self._show_panel()
        return True

    def _raise_topmost(self, widget=None) -> None:
        hwnd = self._wrapper_hwnd(widget)
        if not hwnd:
            return
        try:
            win32gui.SetWindowPos(
                hwnd,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
            )
        except Exception:
            pass

    def hide_overlay(self) -> None:
        self._hide_lines()
        self._hide_panel()

    def _redraw(self) -> None:
        self.canvas.delete("all")
        if self._board is None or self._solution is None:
            return

        width = max(
            config.OVERLAY_MIN_WIDTH,
            int(self._board.pitch * config.OVERLAY_LINE_FRAC),
        )
        for path in self._solution.values():
            fill = "#%02x%02x%02x" % tuple(path[0].color)
            points = [(cell.cx, cell.cy) for cell in path]
            for (x0, y0), (x1, y1) in zip(points, points[1:]):
                self.canvas.create_line(
                    x0, y0, x1, y1,
                    fill=fill,
                    width=width,
                    capstyle=tk.ROUND,
                    joinstyle=tk.ROUND,
                )
        self.canvas.update_idletasks()
