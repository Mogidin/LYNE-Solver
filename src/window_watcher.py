"""Locate and track the LYNE game window."""

from __future__ import annotations

import ctypes
import queue
import threading
import time
import traceback
from ctypes import wintypes
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

import win32gui

import config


ClientRect = Tuple[int, int, int, int]


@dataclass(frozen=True)
class WindowState:
    hwnd: Optional[int]
    rect: Optional[ClientRect]
    minimized: bool
    foreground: bool


EVENT_CHANGED = "changed"
EVENT_APPEARED = "appeared"
EVENT_DISAPPEARED = "disappeared"
EVENT_MOVED = "moved"
EVENT_MINIMIZED = "minimized"
EVENT_FOREGROUND = "foreground"
DEBOUNCE_SECONDS = 0.1
EVENTS = (
    EVENT_CHANGED,
    EVENT_APPEARED,
    EVENT_DISAPPEARED,
    EVENT_MOVED,
    EVENT_MINIMIZED,
    EVENT_FOREGROUND,
)


user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32


WINEVENT_OUTOFCONTEXT = 0x0000
WINEVENT_SKIPOWNPROCESS = 0x0002
EVENT_SYSTEM_FOREGROUND = 0x0003
EVENT_SYSTEM_MINIMIZESTART = 0x0016
EVENT_SYSTEM_MINIMIZEEND = 0x0017
EVENT_OBJECT_CREATE = 0x8000
EVENT_OBJECT_DESTROY = 0x8001
EVENT_OBJECT_SHOW = 0x8002
EVENT_OBJECT_HIDE = 0x8003
EVENT_OBJECT_LOCATIONCHANGE = 0x800B
EVENT_OBJECT_CLOAKED = 0x8017
EVENT_OBJECT_UNCLOAKED = 0x8018
OBJID_WINDOW = 0
WM_APP_WAKE = 0x8001
WM_APP_STOP = 0x8002
WM_TIMER = 0x0113

_HOOK_RANGES = (
    (EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND),
    (EVENT_SYSTEM_MINIMIZESTART, EVENT_SYSTEM_MINIMIZEEND),
    (EVENT_OBJECT_CREATE, EVENT_OBJECT_UNCLOAKED),
)

WinEventProc = ctypes.WINFUNCTYPE(
    None,
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.HWND,
    wintypes.LONG,
    wintypes.LONG,
    wintypes.DWORD,
    wintypes.DWORD,
)

user32.SetWinEventHook.argtypes = [
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.c_void_p,
    WinEventProc,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
]
user32.SetWinEventHook.restype = wintypes.HANDLE
user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
user32.UnhookWinEvent.restype = wintypes.BOOL
kernel32.GetCurrentThreadId.restype = wintypes.DWORD
kernel32.GetCurrentProcessId.restype = wintypes.DWORD
user32.GetWindowThreadProcessId.argtypes = [
    wintypes.HWND,
    ctypes.POINTER(wintypes.DWORD),
]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG),
    wintypes.HWND,
    wintypes.UINT,
    wintypes.UINT,
]
user32.GetMessageW.restype = ctypes.c_int
user32.PostThreadMessageW.argtypes = [
    wintypes.DWORD,
    wintypes.UINT,
    ctypes.c_size_t,
    ctypes.c_ssize_t,
]
user32.PostThreadMessageW.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.SetTimer.argtypes = [
    wintypes.HWND,
    ctypes.c_size_t,
    wintypes.UINT,
    ctypes.c_void_p,
]
user32.SetTimer.restype = ctypes.c_size_t
user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
user32.KillTimer.restype = wintypes.BOOL


class MainThreadDispatcher:
    def __init__(self) -> None:
        self._queue: queue.Queue = queue.Queue()

    def post(self, callback: Callable[..., None], *args: object) -> None:
        self._queue.put((callback, args))

    def drain(self) -> int:
        count = 0
        while True:
            try:
                callback, args = self._queue.get_nowait()
            except queue.Empty:
                break
            try:
                callback(*args)
            except Exception:
                traceback.print_exc()
            count += 1
        return count


class WindowWatcher:
    def __init__(
        self,
        title: str = config.WINDOW_TITLE,
        poll_interval: float = 1.0,
        debounce_interval: float = DEBOUNCE_SECONDS,
        dispatcher: Optional[MainThreadDispatcher] = None,
    ) -> None:
        self.title = title
        self.poll_interval = max(0.05, float(poll_interval))
        self.debounce_interval = max(0.01, float(debounce_interval))
        self.dispatcher = dispatcher or MainThreadDispatcher()

        self._lock = threading.Lock()
        self._process_id = int(kernel32.GetCurrentProcessId())
        self._state = WindowState(None, None, False, False)
        self._last_emitted_state = WindowState(None, None, False, False)
        self._pending_state: Optional[WindowState] = None
        self._subscribers: Dict[str, List[Callable[[WindowState, WindowState], None]]] = {}
        self._thread: Optional[threading.Thread] = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._running = False
        self._dirty = False
        self._debounce_deadline = 0.0
        self._debounce_timer_id = 0
        self._hook_proc: Optional[Callable[..., None]] = None
        self._hooks: List[int] = []
        self._timer_id = 0

    @property
    def state(self) -> WindowState:
        with self._lock:
            return self._state

    def subscribe(
        self,
        event: str,
        callback: Callable[[WindowState, WindowState], None],
    ) -> Callable[[], None]:
        if event not in EVENTS:
            raise ValueError(f"unknown window event: {event}")
        with self._lock:
            self._subscribers.setdefault(event, []).append(callback)

        def unsubscribe() -> None:
            with self._lock:
                callbacks = self._subscribers.get(event)
                if callbacks is None:
                    return
                try:
                    callbacks.remove(callback)
                except ValueError:
                    return
                if not callbacks:
                    self._subscribers.pop(event, None)

        return unsubscribe

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._running = True
            self._last_emitted_state = self._state
            self._pending_state = None
            self._debounce_deadline = 0.0
            self._ready.clear()
            self._thread = threading.Thread(
                target=self._run,
                name="WindowWatcher",
                daemon=True,
            )
            thread = self._thread
        thread.start()
        self._ready.wait(2.0)

    def stop(self) -> None:
        with self._lock:
            thread = self._thread
            thread_id = self._thread_id
            self._running = False
            self._pending_state = None
            self._debounce_deadline = 0.0
        if thread is None:
            return
        if thread_id:
            user32.PostThreadMessageW(thread_id, WM_APP_STOP, 0, 0)
        thread.join(2.0)
        with self._lock:
            if self._thread is thread:
                self._thread = None
            self._thread_id = 0

    def _run(self) -> None:
        self._thread_id = int(kernel32.GetCurrentThreadId())
        self._timer_id = 0
        self._debounce_timer_id = 0
        self._dirty = False
        try:
            self._install_hooks()
            self._timer_id = int(
                user32.SetTimer(
                    None,
                    0,
                    max(1, int(round(self.poll_interval * 1000))),
                    None,
                )
            )
            self._poll_once()
            self._ready.set()
            self._message_loop()
        except Exception:
            traceback.print_exc()
        finally:
            self._cleanup()
            self._ready.set()

    def _cleanup(self) -> None:
        with self._lock:
            self._running = False
            self._pending_state = None
            self._debounce_deadline = 0.0
            timer_ids = (self._timer_id, self._debounce_timer_id)
            self._timer_id = 0
            self._debounce_timer_id = 0
        for timer_id in timer_ids:
            if timer_id:
                try:
                    user32.KillTimer(None, timer_id)
                except Exception:
                    traceback.print_exc()
        self._uninstall_hooks()
        self._thread_id = 0

    def _message_loop(self) -> None:
        msg = wintypes.MSG()
        while True:
            result = int(user32.GetMessageW(ctypes.byref(msg), None, 0, 0))
            if result <= 0:
                return
            if msg.message == WM_APP_STOP:
                return
            if msg.message == WM_APP_WAKE:
                self._poll_once()
                self._flush_pending_if_due()
                continue
            if msg.message == WM_TIMER:
                timer_id = int(msg.wParam)
                if timer_id and timer_id == self._debounce_timer_id:
                    self._flush_pending_if_due()
                elif timer_id and timer_id == self._timer_id:
                    self._poll_once()
                    self._flush_pending_if_due()
                continue
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _install_hooks(self) -> None:
        try:
            self._hook_proc = WinEventProc(self._on_win_event)
        except Exception:
            traceback.print_exc()
            return
        flags = WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS
        for event_min, event_max in _HOOK_RANGES:
            try:
                hook = user32.SetWinEventHook(
                    event_min,
                    event_max,
                    None,
                    self._hook_proc,
                    0,
                    0,
                    flags,
                )
            except Exception:
                traceback.print_exc()
                continue
            if hook:
                self._hooks.append(hook)

    def _uninstall_hooks(self) -> None:
        for hook in self._hooks:
            try:
                user32.UnhookWinEvent(hook)
            except Exception:
                pass
        self._hooks.clear()
        self._hook_proc = None

    def _on_win_event(
        self,
        _hook: int,
        event: int,
        hwnd: int,
        id_object: int,
        id_child: int,
        _thread: int,
        _time: int,
    ) -> None:
        try:
            if event >= EVENT_OBJECT_CREATE:
                if id_object != OBJID_WINDOW or id_child != 0:
                    return
                current = self._state.hwnd
                if event == EVENT_OBJECT_LOCATIONCHANGE:
                    if hwnd != current:
                        return
                elif event in (
                    EVENT_OBJECT_DESTROY,
                    EVENT_OBJECT_HIDE,
                    EVENT_OBJECT_CLOAKED,
                    EVENT_OBJECT_UNCLOAKED,
                ):
                    if hwnd != current:
                        return
                elif event in (
                    EVENT_OBJECT_CREATE,
                    EVENT_OBJECT_SHOW,
                ):
                    if hwnd != current:
                        try:
                            text = win32gui.GetWindowText(hwnd)
                        except Exception:
                            return
                        if text != self.title:
                            return
                else:
                    return
            self._request_poll()
        except Exception:
            traceback.print_exc()

    def _request_poll(self) -> None:
        if self._dirty:
            return
        self._dirty = True
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_APP_WAKE, 0, 0)

    def _poll_once(self) -> None:
        self._dirty = False
        try:
            new_state = self._query_state()
        except Exception:
            new_state = WindowState(None, None, False, False)

        with self._lock:
            old_state = self._state
            if new_state == old_state:
                return
            self._state = new_state

        self._schedule_delivery(new_state)

    def _schedule_delivery(self, new_state: WindowState) -> None:
        with self._lock:
            if not self._running:
                return
            self._pending_state = new_state
            self._debounce_deadline = time.monotonic() + self.debounce_interval
            timer_id = self._debounce_timer_id
        delay_ms = max(1, int(round(self.debounce_interval * 1000)))
        try:
            result = int(user32.SetTimer(None, timer_id, delay_ms, None))
        except Exception:
            traceback.print_exc()
            result = 0
        if result:
            self._debounce_timer_id = result
            return
        self._debounce_timer_id = 0
        if timer_id:
            try:
                user32.KillTimer(None, timer_id)
            except Exception:
                traceback.print_exc()

    def _flush_pending_if_due(self) -> None:
        with self._lock:
            if not self._running:
                return
            pending = self._pending_state
            if pending is None:
                return
            if time.monotonic() < self._debounce_deadline:
                return
            self._pending_state = None
            timer_id = self._debounce_timer_id
            self._debounce_timer_id = 0
            old_state = self._last_emitted_state
            self._last_emitted_state = pending
            if timer_id:
                try:
                    user32.KillTimer(None, timer_id)
                except Exception:
                    traceback.print_exc()
            self._emit_events(old_state, pending)

    def _emit_events(
        self,
        old_state: WindowState,
        new_state: WindowState,
    ) -> None:
        if old_state == new_state:
            return
        events: List[str] = []
        if old_state.hwnd != new_state.hwnd:
            if old_state.hwnd is None and new_state.hwnd is not None:
                events.append(EVENT_APPEARED)
            elif old_state.hwnd is not None and new_state.hwnd is None:
                events.append(EVENT_DISAPPEARED)
        if old_state.rect != new_state.rect:
            events.append(EVENT_MOVED)
        if old_state.minimized != new_state.minimized:
            events.append(EVENT_MINIMIZED)
        if old_state.foreground != new_state.foreground:
            events.append(EVENT_FOREGROUND)
        events.append(EVENT_CHANGED)

        for event in events:
            self.dispatcher.post(self._notify, event, old_state, new_state)

    def _notify(
        self,
        event: str,
        old_state: WindowState,
        new_state: WindowState,
    ) -> None:
        with self._lock:
            callbacks = list(self._subscribers.get(event, ()))
        for callback in callbacks:
            try:
                callback(old_state, new_state)
            except Exception:
                traceback.print_exc()

    def _query_state(self) -> WindowState:
        hwnd = self._state.hwnd
        if not self._is_valid(hwnd):
            hwnd = self._find_exact()
        if hwnd is None:
            return WindowState(None, None, False, False)

        try:
            minimized = bool(win32gui.IsIconic(hwnd))
            rect = None if minimized else self._client_rect(hwnd)
            foreground = win32gui.GetForegroundWindow() == hwnd
        except Exception:
            return WindowState(None, None, False, False)

        return WindowState(
            hwnd=hwnd,
            rect=rect,
            minimized=minimized,
            foreground=foreground,
        )

    def _is_valid(self, hwnd: Optional[int]) -> bool:
        if hwnd is None:
            return False
        try:
            return (
                bool(win32gui.IsWindow(hwnd))
                and bool(win32gui.IsWindowVisible(hwnd))
                and win32gui.GetWindowText(hwnd) == self.title
            )
        except Exception:
            return False

    def _find_exact(self) -> Optional[int]:
        found: List[int] = []

        def callback(hwnd: int, _: object) -> bool:
            process_id = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id))
            if process_id.value == self._process_id:
                return True
            if not win32gui.IsWindowVisible(hwnd):
                return True
            try:
                text = win32gui.GetWindowText(hwnd)
            except Exception:
                return True
            if text == self.title and not found:
                found.append(hwnd)
            return True

        win32gui.EnumWindows(callback, None)
        return found[0] if found else None

    @staticmethod
    def _client_rect(hwnd: int) -> ClientRect:
        left, top, right, bottom = win32gui.GetClientRect(hwnd)
        x, y = win32gui.ClientToScreen(hwnd, (left, top))
        return int(x), int(y), int(right - left), int(bottom - top)
