from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple


Point = Tuple[int, int]


@dataclass(frozen=True)
class DrawingSettings:
    """A per-run snapshot; edits in the panel do not mutate an active run."""

    threshold: int = 180
    draw_speed: int = 120
    min_path_length: int = 0
    smoothing: bool = False
    simplification: float = 0
    remove_isolated_dots: bool = True
    path_merge_distance: float = 2.0
    batch_size: int = 3
    stroke_enabled: bool = True
    fill_mode: str = "none"  # none, hatch, crosshatch, solid
    fill_spacing: float = 3.0
    minimum_fill_length: float = 3.0
    hand_drawn: bool = False
    hand_jitter: float = 0.8
    sketch_passes: int = 1
    hand_seed: int = 1

    def normalized(self) -> "DrawingSettings":
        return DrawingSettings(
            threshold=max(0, min(255, int(self.threshold))),
            draw_speed=max(0, int(self.draw_speed)),
            min_path_length=max(1, int(self.min_path_length)),
            smoothing=bool(self.smoothing),
            simplification=max(0.0, float(self.simplification)),
            remove_isolated_dots=bool(self.remove_isolated_dots),
            path_merge_distance=max(0.0, float(self.path_merge_distance)),
            batch_size=max(1, min(1024, int(self.batch_size))),
            stroke_enabled=bool(self.stroke_enabled),
            fill_mode=self.fill_mode if self.fill_mode in {"none", "hatch", "crosshatch", "solid"} else "none",
            fill_spacing=max(0.25, float(self.fill_spacing)),
            minimum_fill_length=max(0.0, float(self.minimum_fill_length)),
            hand_drawn=bool(self.hand_drawn),
            hand_jitter=max(0.0, min(12.0, float(self.hand_jitter))),
            sketch_passes=max(1, min(4, int(self.sketch_passes))),
            hand_seed=max(0, int(self.hand_seed)),
        )


@dataclass(frozen=True)
class PreparedDrawing:
    image_path: Path
    image_size: Tuple[int, int]
    canvas_top_left: Point
    canvas_bottom_right: Point
    settings: DrawingSettings


def validate_preparation(
    image_path: Optional[Path],
    top_left: Optional[Point],
    bottom_right: Optional[Point],
) -> Optional[str]:
    if image_path is None:
        return "Choose an image first."
    if not image_path.is_file():
        return "The selected image cannot be found. Choose it again."
    if top_left is None or bottom_right is None:
        return "Capture both canvas corners first."
    if bottom_right[0] <= top_left[0] or bottom_right[1] <= top_left[1]:
        return "The bottom-right corner must be below and right of the top-left corner."
    return None
