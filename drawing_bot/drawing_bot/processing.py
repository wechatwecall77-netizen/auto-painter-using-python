from __future__ import annotations

from pathlib import Path
from typing import List, Sequence, Tuple

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from .settings import DrawingSettings, Point


GREEDY_ORDER_LIMIT = 3000


def load_grayscale_image(image_path: Path) -> np.ndarray:
    with Image.open(image_path) as image:
        image = ImageOps.exif_transpose(image)
        return np.ascontiguousarray(np.asarray(image.convert("L"), dtype=np.uint8))


def make_processed_binary(gray: np.ndarray, settings: DrawingSettings) -> np.ndarray:
    """Convert gray pixels to clean foreground pixels, with an optional 3px denoise."""
    source = gray
    if settings.smoothing:
        source = np.asarray(Image.fromarray(gray).filter(ImageFilter.MedianFilter(size=3)), dtype=np.uint8)
    foreground = source <= np.uint8(settings.threshold)
    if not settings.remove_isolated_dots or not foreground.any():
        return foreground
    padded = np.pad(foreground, 1, mode="constant", constant_values=False)
    neighbors = (
        padded[:-2, 1:-1].astype(np.uint8)
        + padded[2:, 1:-1].astype(np.uint8)
        + padded[1:-1, :-2].astype(np.uint8)
        + padded[1:-1, 2:].astype(np.uint8)
    )
    return foreground & (neighbors > 0)


def make_preview(gray: np.ndarray, settings: DrawingSettings, maximum_size: Tuple[int, int]) -> Image.Image:
    binary = make_processed_binary(gray, settings)
    preview = Image.fromarray(np.where(binary, 0, 255).astype(np.uint8))
    preview.thumbnail(maximum_size, Image.Resampling.NEAREST)
    return preview


def _fit_transform(image_size: Tuple[int, int], top_left: Point, bottom_right: Point) -> Tuple[float, float, float]:
    """Return uniform scale and screen origin for a centered image."""
    image_width, image_height = image_size
    canvas_width = bottom_right[0] - top_left[0]
    canvas_height = bottom_right[1] - top_left[1]
    scale = min(canvas_width / image_width, canvas_height / image_height)
    origin_x = top_left[0] + (canvas_width - image_width * scale) / 2
    origin_y = top_left[1] + (canvas_height - image_height * scale) / 2
    return scale, origin_x, origin_y


def _runs(mask: np.ndarray) -> List[Tuple[int, int]]:
    """Return inclusive start/end locations for each contiguous True run."""
    padded = np.concatenate(([False], mask, [False]))
    changes = np.flatnonzero(padded[1:] != padded[:-1])
    return list(zip(changes[::2], changes[1::2] - 1))


def _horizontal_fill_paths(
    binary: np.ndarray,
    scale: float,
    origin_x: float,
    origin_y: float,
    settings: DrawingSettings,
    solid: bool,
) -> List[np.ndarray]:
    """Create pen-down scanlines for dark image areas."""
    source_step = 1 if solid else max(1, int(round(settings.fill_spacing / scale)))
    paths: List[np.ndarray] = []
    for y in range(0, binary.shape[0], source_step):
        for first_x, last_x in _runs(binary[y]):
            start = np.array([round(origin_x + first_x * scale), round(origin_y + y * scale)], dtype=np.int32)
            end = np.array([round(origin_x + (last_x + 1) * scale), round(origin_y + y * scale)], dtype=np.int32)
            if float(np.linalg.norm(end.astype(np.float64) - start)) >= settings.minimum_fill_length:
                paths.append(np.vstack((start, end)))
    return paths


def _vertical_fill_paths(
    binary: np.ndarray,
    scale: float,
    origin_x: float,
    origin_y: float,
    settings: DrawingSettings,
) -> List[np.ndarray]:
    source_step = max(1, int(round(settings.fill_spacing / scale)))
    paths: List[np.ndarray] = []
    for x in range(0, binary.shape[1], source_step):
        for first_y, last_y in _runs(binary[:, x]):
            start = np.array([round(origin_x + x * scale), round(origin_y + first_y * scale)], dtype=np.int32)
            end = np.array([round(origin_x + x * scale), round(origin_y + (last_y + 1) * scale)], dtype=np.int32)
            if float(np.linalg.norm(end.astype(np.float64) - start)) >= settings.minimum_fill_length:
                paths.append(np.vstack((start, end)))
    return paths


def make_fill_paths(
    binary: np.ndarray,
    image_size: Tuple[int, int],
    top_left: Point,
    bottom_right: Point,
    settings: DrawingSettings,
) -> List[np.ndarray]:
    """Build optional fill paths in screen coordinates.

    Solid fill is a dense set of scanlines, so it works in any drawing app and
    does not depend on a paint-bucket tool.
    """
    if settings.fill_mode == "none":
        return []
    scale, origin_x, origin_y = _fit_transform(image_size, top_left, bottom_right)
    horizontal = _horizontal_fill_paths(
        binary, scale, origin_x, origin_y, settings, solid=settings.fill_mode == "solid"
    )
    if settings.fill_mode == "crosshatch":
        return horizontal + _vertical_fill_paths(binary, scale, origin_x, origin_y, settings)
    return horizontal


def _boundary_edges(binary: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    height, width = binary.shape
    stride = width + 1
    padded = np.pad(binary, 1, mode="constant", constant_values=False)
    center = padded[1:-1, 1:-1]
    boundary_masks = (center & ~padded[:-2, 1:-1], center & ~padded[1:-1, 2:], center & ~padded[2:, 1:-1], center & ~padded[1:-1, :-2])
    starts, ends, directions = [], [], []
    for direction, mask in enumerate(boundary_masks):
        ys, xs = np.nonzero(mask)
        if not len(xs):
            continue
        base = ys.astype(np.int64) * stride + xs.astype(np.int64)
        if direction == 0:
            start, end = base, base + 1
        elif direction == 1:
            start, end = base + 1, base + 1 + stride
        elif direction == 2:
            start, end = base + 1 + stride, base + stride
        else:
            start, end = base + stride, base
        starts.append(start)
        ends.append(end)
        directions.append(np.full(len(base), direction, dtype=np.int8))
    if not starts:
        empty = np.empty(0, dtype=np.int64)
        return empty, empty, np.empty(0, dtype=np.int8), stride
    return np.concatenate(starts), np.concatenate(ends), np.concatenate(directions), stride


def _build_successors(starts: np.ndarray, ends: np.ndarray, directions: np.ndarray) -> np.ndarray:
    successors = np.full(len(starts), -1, dtype=np.int64)
    outgoing_keys = starts * 4 + directions.astype(np.int64)
    order = np.argsort(outgoing_keys)
    sorted_keys = outgoing_keys[order]
    for turn in (1, 0, 3, 2):  # right, straight, left, reverse
        unresolved = np.flatnonzero(successors < 0)
        if not len(unresolved):
            break
        desired = ends[unresolved] * 4 + ((directions[unresolved].astype(np.int64) + turn) & 3)
        positions = np.searchsorted(sorted_keys, desired)
        valid = positions < len(sorted_keys)
        valid[valid] &= sorted_keys[positions[valid]] == desired[valid]
        successors[unresolved[valid]] = order[positions[valid]]
    return successors


def trace_connected_outlines(binary: np.ndarray) -> List[np.ndarray]:
    starts, ends, directions, stride = _boundary_edges(binary)
    if not len(starts):
        return []
    successors = _build_successors(starts, ends, directions)
    visited = np.zeros(len(starts), dtype=bool)
    paths: List[np.ndarray] = []
    for seed in range(len(starts)):
        if visited[seed]:
            continue
        current, last_edge, points = seed, -1, []
        while current >= 0 and not visited[current]:
            visited[current] = True
            vertex = int(starts[current])
            points.append((vertex % stride, vertex // stride))
            last_edge = current
            current = int(successors[current])
        if last_edge >= 0:
            vertex = int(ends[last_edge])
            final = (vertex % stride, vertex // stride)
            if not points or points[-1] != final:
                points.append(final)
            if len(points) >= 3:
                paths.append(np.asarray(points, dtype=np.float64))
    return paths


def _remove_duplicate_neighbors(points: np.ndarray) -> np.ndarray:
    if len(points) < 2:
        return points
    keep = np.ones(len(points), dtype=bool)
    keep[1:] = np.any(points[1:] != points[:-1], axis=1)
    return points[keep]


def _remove_collinear_closed_points(points: np.ndarray) -> np.ndarray:
    if len(points) < 5 or not np.array_equal(points[0], points[-1]):
        return points
    core = points[:-1]
    previous, following = np.roll(core, 1, axis=0), np.roll(core, -1, axis=0)
    first_vector, second_vector = core - previous, following - core
    cross = first_vector[:, 0] * second_vector[:, 1] - first_vector[:, 1] * second_vector[:, 0]
    dot = first_vector[:, 0] * second_vector[:, 0] + first_vector[:, 1] * second_vector[:, 1]
    reduced = core[(np.abs(cross) > 1e-9) | (dot <= 0)]
    return np.vstack((reduced if len(reduced) >= 3 else core, (reduced if len(reduced) >= 3 else core)[0]))


def _rdp(points: np.ndarray, tolerance: float) -> np.ndarray:
    if len(points) <= 2 or tolerance <= 0:
        return points
    keep = np.zeros(len(points), dtype=bool)
    keep[0] = keep[-1] = True
    stack, tolerance_squared = [(0, len(points) - 1)], tolerance * tolerance
    while stack:
        first, last = stack.pop()
        if last - first <= 1:
            continue
        segment = points[first + 1:last]
        direction = points[last] - points[first]
        length_squared = float(np.dot(direction, direction))
        if length_squared <= 1e-12:
            distances = np.sum((segment - points[first]) ** 2, axis=1)
        else:
            relative = segment - points[first]
            cross = relative[:, 0] * direction[1] - relative[:, 1] * direction[0]
            distances = cross * cross / length_squared
        local_index = int(np.argmax(distances))
        if distances[local_index] > tolerance_squared:
            split = first + 1 + local_index
            keep[split] = True
            stack.extend(((first, split), (split, last)))
    return points[keep]


def _simplify_closed_path(points: np.ndarray, tolerance: float) -> np.ndarray:
    points = _remove_collinear_closed_points(_remove_duplicate_neighbors(points))
    if len(points) < 5 or not np.array_equal(points[0], points[-1]) or tolerance <= 0:
        return points
    core = points[:-1]
    farthest = int(np.argmax(np.sum((core - core[0]) ** 2, axis=1)))
    if farthest == 0:
        return points
    first = _rdp(core[:farthest + 1], tolerance)
    second = _rdp(np.vstack((core[farthest:], core[0])), tolerance)
    return _remove_collinear_closed_points(np.vstack((first, second[1:])))


def _merge_nearby_open_paths(paths: Sequence[np.ndarray], maximum_gap: float) -> List[np.ndarray]:
    # Closed contours stay separate: joining them could add visible connector marks.
    closed = [path for path in paths if len(path) >= 3 and np.array_equal(path[0], path[-1])]
    open_paths = [path for path in paths if not (len(path) >= 3 and np.array_equal(path[0], path[-1]))]
    gap_squared = maximum_gap * maximum_gap
    changed = True
    while changed:
        changed = False
        for first_index, first in enumerate(open_paths):
            best = None
            for second_index in range(first_index + 1, len(open_paths)):
                second = open_paths[second_index]
                for left in (first, first[::-1]):
                    for right in (second, second[::-1]):
                        distance = float(np.sum((left[-1] - right[0]) ** 2))
                        if best is None or distance < best[0]:
                            best = (distance, second_index, left, right)
            if best and best[0] <= gap_squared:
                _, second_index, left, right = best
                open_paths[first_index] = np.vstack((left, right[1:]))
                del open_paths[second_index]
                changed = True
                break
    return closed + open_paths


def scale_and_simplify_paths(paths: Sequence[np.ndarray], image_size: Tuple[int, int], top_left: Point, bottom_right: Point, settings: DrawingSettings) -> List[np.ndarray]:
    scale, origin_x, origin_y = _fit_transform(image_size, top_left, bottom_right)
    source_tolerance = settings.simplification / max(scale, 1e-9)
    scaled_paths = []
    for path in paths:
        if len(path) - 1 < settings.min_path_length:
            continue
        simple = _simplify_closed_path(path, source_tolerance) if len(path) >= 3 and np.array_equal(path[0], path[-1]) else _rdp(path, source_tolerance)
        if len(simple) < 2:
            continue
        screen_path = np.empty_like(simple, dtype=np.int32)
        screen_path[:, 0] = np.rint(origin_x + simple[:, 0] * scale)
        screen_path[:, 1] = np.rint(origin_y + simple[:, 1] * scale)
        screen_path = _remove_duplicate_neighbors(screen_path)
        if len(screen_path) >= 2:
            scaled_paths.append(screen_path)
    return _merge_nearby_open_paths(scaled_paths, settings.path_merge_distance)


def _resample_with_hand_jitter(path: np.ndarray, jitter: float, rng: np.random.Generator) -> np.ndarray:
    """Subdivide straight segments and add small perpendicular pen-like variation."""
    closed = len(path) >= 3 and np.array_equal(path[0], path[-1])
    points: List[np.ndarray] = [path[0].astype(np.float64)]
    for start, end in zip(path[:-1], path[1:]):
        start_float = start.astype(np.float64)
        end_float = end.astype(np.float64)
        direction = end_float - start_float
        length = float(np.linalg.norm(direction))
        steps = max(1, int(np.ceil(length / 9.0)))
        normal = np.array([-direction[1], direction[0]]) / length if length else np.zeros(2)
        for step in range(1, steps + 1):
            if closed and step == steps and np.array_equal(end, path[-1]):
                continue
            value = start_float + direction * (step / steps)
            if step < steps or not np.array_equal(end, path[-1]):
                # Perpendicular noise reads more like a hand line than arbitrary XY noise.
                value = value + normal * rng.normal(0.0, jitter)
            points.append(value)
    if closed:
        points.append(points[0].copy())
    return _remove_duplicate_neighbors(np.rint(np.asarray(points)).astype(np.int32))


def apply_hand_drawn_style(paths: Sequence[np.ndarray], settings: DrawingSettings) -> List[np.ndarray]:
    """Create one to four subtly different, reproducible sketch passes per outline."""
    if not settings.hand_drawn:
        return list(paths)
    rng = np.random.default_rng(settings.hand_seed)
    styled: List[np.ndarray] = []
    for path in paths:
        for _ in range(settings.sketch_passes):
            varied = _resample_with_hand_jitter(path, settings.hand_jitter, rng)
            if len(varied) >= 2:
                styled.append(varied)
    return styled


def _rotate_path_to_cursor(path: np.ndarray, cursor: np.ndarray) -> np.ndarray:
    if len(path) >= 3 and np.array_equal(path[0], path[-1]):
        core = path[:-1]
        index = int(np.argmin(np.sum((core.astype(np.float64) - cursor) ** 2, axis=1)))
        return np.vstack((core[index:], core[:index + 1]))
    if np.sum((path[-1].astype(np.float64) - cursor) ** 2) < np.sum((path[0].astype(np.float64) - cursor) ** 2):
        return path[::-1]
    return path


def optimize_drawing_order(paths: Sequence[np.ndarray], starting_position: Point) -> List[np.ndarray]:
    if not paths:
        return []
    boxes = np.asarray([(p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()) for p in paths], dtype=np.float64)
    cursor, ordered = np.asarray(starting_position, dtype=np.float64), []
    if len(paths) <= GREEDY_ORDER_LIMIT:
        remaining = np.arange(len(paths))
        while len(remaining):
            candidates = boxes[remaining]
            dx = np.maximum(np.maximum(candidates[:, 0] - cursor[0], cursor[0] - candidates[:, 2]), 0)
            dy = np.maximum(np.maximum(candidates[:, 1] - cursor[1], cursor[1] - candidates[:, 3]), 0)
            position = int(np.argmin(dx * dx + dy * dy))
            path = _rotate_path_to_cursor(paths[int(remaining[position])], cursor)
            ordered.append(path)
            cursor, remaining = path[-1].astype(np.float64), np.delete(remaining, position)
        return ordered
    centers = (boxes[:, :2] + boxes[:, 2:]) / 2
    row_size = max(24.0, (centers[:, 1].max() - centers[:, 1].min()) / 48.0)
    rows = ((centers[:, 1] - centers[:, 1].min()) / row_size).astype(np.int32)
    x_order = centers[:, 0].copy()
    x_order[rows % 2 == 1] *= -1
    for index in np.lexsort((x_order, rows)):
        path = _rotate_path_to_cursor(paths[int(index)], cursor)
        ordered.append(path)
        cursor = path[-1].astype(np.float64)
    return ordered
