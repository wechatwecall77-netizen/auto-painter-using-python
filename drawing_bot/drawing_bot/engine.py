from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional, Sequence

import numpy as np

from .processing import (
    apply_hand_drawn_style,
    make_fill_paths,
    make_processed_binary,
    optimize_drawing_order,
    scale_and_simplify_paths,
    trace_connected_outlines,
)
from .settings import DrawingSettings, Point
from .wininput import MouseDriver


ProgressCallback = Callable[[int, int, float], None]
StatusCallback = Callable[[str], None]


class DrawingControls:
    """Thread-safe pause/stop state shared by hotkeys and the drawing worker."""

    def __init__(self) -> None:
        self.paused = threading.Event()
        self.stop_requested = threading.Event()
        self.active = threading.Event()

    def toggle_pause(self) -> Optional[bool]:
        """Return new paused state, or None when no drawing is active."""
        if not self.active.is_set() or self.stop_requested.is_set():
            return None
        if self.paused.is_set():
            self.paused.clear()
            return False
        self.paused.set()
        return True

    def stop(self) -> None:
        self.stop_requested.set()

    def wait_until_ready(self) -> bool:
        while self.paused.is_set():
            if self.stop_requested.wait(0.03):
                return False
        return not self.stop_requested.is_set()


@dataclass(frozen=True)
class RunSummary:
    total_paths: int
    completed_paths: int
    elapsed_seconds: float
    cancelled: bool


def prepare_paths(
    gray: np.ndarray,
    image_size: tuple[int, int],
    top_left: Point,
    bottom_right: Point,
    settings: DrawingSettings,
    controls: DrawingControls,
    status: StatusCallback,
) -> list[np.ndarray]:
    """Convert image pixels into screen-coordinate paths on a worker thread."""
    status("Preparing image…")
    binary = make_processed_binary(gray, settings)
    if controls.stop_requested.is_set():
        return []
    fill_paths = make_fill_paths(binary, image_size, top_left, bottom_right, settings)
    if controls.stop_requested.is_set():
        return []

    stroke_paths: list[np.ndarray] = []
    if settings.stroke_enabled:
        status("Tracing outlines…")
        source_paths = trace_connected_outlines(binary)
        if controls.stop_requested.is_set():
            return []
        status(f"Simplifying {len(source_paths):,} outlines…")
        stroke_paths = scale_and_simplify_paths(source_paths, image_size, top_left, bottom_right, settings)
        stroke_paths = apply_hand_drawn_style(stroke_paths, settings)
    if controls.stop_requested.is_set():
        return []

    # Fill is drawn first. The outline is then redrawn to keep its edge clear.
    status(f"Optimizing travel across {len(fill_paths) + len(stroke_paths):,} strokes…")
    ordered_fill = optimize_drawing_order(fill_paths, top_left)
    next_position = tuple(ordered_fill[-1][-1]) if ordered_fill else top_left
    return ordered_fill + optimize_drawing_order(stroke_paths, next_position)


class DrawingRunner:
    def __init__(self, controls: DrawingControls, settings: DrawingSettings) -> None:
        self.controls = controls
        self.settings = settings

    def _draw_path(self, driver: MouseDriver, path: np.ndarray) -> bool:
        if len(path) < 2 or not self.controls.wait_until_ready():
            return False
        driver.move_to(int(path[0, 0]), int(path[0, 1]))
        if not self.controls.wait_until_ready():
            return False
        driver.mouse_down()
        moves_sent = 0
        stroke_start = time.perf_counter()
        try:
            for offset in range(1, len(path), self.settings.batch_size):
                if not self.controls.wait_until_ready():
                    return False
                batch = path[offset : offset + self.settings.batch_size]
                driver.move_many(batch)
                moves_sent += len(batch)
                if self.settings.draw_speed:
                    target_time = stroke_start + moves_sent / self.settings.draw_speed
                    while True:
                        if not self.controls.wait_until_ready():
                            return False
                        remaining = target_time - time.perf_counter()
                        if remaining <= 0:
                            break
                        self.controls.stop_requested.wait(min(0.01, remaining))
            return True
        finally:
            # Cancelling or an exception can never leave the mouse button held down.
            driver.mouse_up()

    def run(self, paths: Sequence[np.ndarray], progress: ProgressCallback, status: StatusCallback) -> RunSummary:
        total = len(paths)
        if not total or self.controls.stop_requested.is_set():
            return RunSummary(total, 0, 0.0, self.controls.stop_requested.is_set())
        total_moves = sum(max(0, len(path) - 1) for path in paths)
        estimated = total_moves / max(1, self.settings.draw_speed) + total * 0.004
        status(f"Drawing {total:,} strokes (about {estimated:.1f}s). F9 pauses; Esc stops.")
        driver = MouseDriver()
        self.controls.active.set()
        start = time.perf_counter()
        completed = 0
        last_report = 0.0
        try:
            for index, path in enumerate(paths, start=1):
                if not self.controls.wait_until_ready() or not self._draw_path(driver, path):
                    break
                completed = index
                now = time.perf_counter()
                if now - last_report >= 0.1 or index == total:
                    progress(index, total, now - start)
                    last_report = now
        finally:
            driver.mouse_up()
            self.controls.active.clear()
        return RunSummary(total, completed, time.perf_counter() - start, self.controls.stop_requested.is_set())
