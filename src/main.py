"""Entry point: capture -> recognize -> solve -> overlay."""

from __future__ import annotations

import time

import config
import capture
from formatting import format_duration
from overlay import Overlay
from overlay_mask import build_overlay_mask
from recognizer import recognize
from solver import SolveStatus, solve_board
from watcher import SolvedWatcher
from window_watcher import EVENT_CHANGED, MainThreadDispatcher, WindowWatcher


_SOLVE_ERROR_TEXT = {
    SolveStatus.NO_SOLUTION: "No solution found",
}


class App:
    def __init__(self) -> None:
        capture.enable_dpi_awareness()

        self.hwnd = None
        self.board = None
        self.solution = None
        self._solve_ms = None
        self._solve_nodes = None
        self._solve_error = None
        self.watcher = SolvedWatcher()
        self.dispatcher = MainThreadDispatcher()
        self.window_watcher = WindowWatcher(dispatcher=self.dispatcher)
        self._mask = None
        self._mask_shape = None

        self.overlay = Overlay(
            on_solve=self.solve,
            on_clear=self.clear,
            on_quit=self.quit,
        )
        self.overlay.bind_window_watcher(self.window_watcher)
        self._unsubscribe_window = self.window_watcher.subscribe(
            EVENT_CHANGED, self._on_window_changed
        )

    # -------------------------------------------------------------- actions
    def _on_window_changed(self, _old_state, new_state) -> None:
        if new_state.hwnd == self.hwnd:
            return
        self.hwnd = new_state.hwnd
        self._reset_solution(clear_error=True)
        self._update_status(new_state.hwnd)

    def _update_status(self, hwnd) -> None:
        if hwnd is None:
            text = "window not found"
        elif self._solve_error:
            text = self._solve_error
        elif (
            self.solution is not None
            and self.board is not None
            and self._solve_ms is not None
            and self._solve_nodes is not None
        ):
            text = (
                f"Solved {self.board.cols}x{self.board.rows} "
                f"in {format_duration(self._solve_ms)} "
                f"({self._solve_nodes} nodes)"
            )
        else:
            text = "ready"
        self.overlay.set_status(text)

    def _reset_solution(self, clear_error: bool = False) -> None:
        self.board = None
        self.solution = None
        self._solve_ms = None
        self._solve_nodes = None
        if clear_error:
            self._solve_error = None
        self._mask = None
        self._mask_shape = None
        self.watcher.reset()
        self.overlay.clear()

    def solve(self) -> None:
        state = self.window_watcher.state
        self.hwnd = state.hwnd
        self._reset_solution(clear_error=True)

        if state.hwnd is None or state.rect is None:
            self._solve_error = "window not found"
            self._update_status(state.hwnd)
            return

        self.overlay.sync(state.rect)
        panel_rect = self.overlay.visible_panel_local_rect()
        exclude_rects = [panel_rect] if panel_rect is not None else []

        self.overlay.set_status("Solving...")
        try:
            self.overlay.root.update_idletasks()
        except Exception:
            pass

        img = capture.grab(state.rect)
        if img is None:
            self._solve_error = "window not found"
            self._update_status(state.hwnd)
            return

        board = recognize(img, exclude_rects=exclude_rects)
        if board is None:
            self._solve_error = "No puzzle recognized"
            self._update_status(state.hwnd)
            return

        started = time.perf_counter()
        result = solve_board(board)
        elapsed_ms = int(round((time.perf_counter() - started) * 1000))
        if not result.ok or result.solution is None:
            self._solve_error = _SOLVE_ERROR_TEXT.get(
                result.status, "No solution found"
            )
            self._update_status(state.hwnd)
            return

        self.board = board
        self.solution = result.solution
        self._solve_ms = elapsed_ms
        self._solve_nodes = result.nodes
        self._mask = None
        self._mask_shape = None
        self.watcher.reset(board)
        self.overlay.show_solution(board, result.solution)
        self._update_status(state.hwnd)

    def clear(self) -> None:
        self._reset_solution(clear_error=True)
        state = self.window_watcher.state
        self.hwnd = state.hwnd
        self._update_status(state.hwnd)

    def quit(self) -> None:
        try:
            self.overlay.root.destroy()
        except Exception:
            pass

    # ----------------------------------------------------------------- tick
    def _pump_events(self) -> None:
        try:
            self.dispatcher.drain()
        finally:
            try:
                self.overlay.root.after(config.EVENT_PUMP_MS, self._pump_events)
            except Exception:
                pass

    def tick(self) -> None:
        try:
            self._tick()
        finally:
            try:
                self.overlay.root.after(config.TICK_MS, self.tick)
            except Exception:
                pass

    def _tick(self) -> None:
        state = self.window_watcher.state
        hwnd = state.hwnd
        self._update_status(hwnd)

        if hwnd is None:
            return

        rect = state.rect
        if (
            rect is None
            or not self.overlay.window_active(state)
            or self.overlay.applied_state != state
        ):
            return

        if self.solution is None:
            return

        img = capture.grab(rect)
        if img is None:
            return
        mask = self._overlay_mask(img.shape[:2])
        if self.watcher.update(img, mask):
            self.clear()

    def _overlay_mask(self, shape):
        if self._mask_shape == shape and self._mask is not None:
            return self._mask
        panel_rect = self.overlay.visible_panel_local_rect()
        extra_rects = [panel_rect] if panel_rect is not None else []
        mask = build_overlay_mask(
            shape, self.board, self.solution, extra_rects=extra_rects
        )
        self._mask = mask
        self._mask_shape = shape
        return mask

    def run(self) -> None:
        try:
            self.window_watcher.start()
            self.overlay.root.after(0, self._pump_events)
            self.overlay.root.after(0, self.tick)
            self.overlay.root.mainloop()
        finally:
            self._unsubscribe_window()
            self.overlay.unbind_window_watcher()
            self.window_watcher.stop()


def main() -> None:
    App().run()


if __name__ == "__main__":
    main()
