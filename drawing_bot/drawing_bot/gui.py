from __future__ import annotations

import os
import queue
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Callable, Optional

import keyboard
import numpy as np
from PIL import ImageTk

from .engine import DrawingControls, DrawingRunner, prepare_paths
from .processing import load_grayscale_image, make_preview
from .settings import DrawingSettings, Point, validate_preparation
from .wininput import get_cursor_position


class DrawingBotApp(tk.Tk):
    """The persistent control panel. All real drawing runs stay off the Tk thread."""

    def __init__(self) -> None:
        super().__init__()
        self.title("Persistent Image Drawing Bot")
        self.geometry("1140x790")
        self.minsize(940, 640)

        self.image_path: Optional[Path] = None
        self.gray: Optional[np.ndarray] = None
        self.top_left: Optional[Point] = None
        self.bottom_right: Optional[Point] = None
        self.controls: Optional[DrawingControls] = None
        self.worker_running = False
        self._capture_after: Optional[str] = None
        self._ui_events: queue.Queue[Callable[[], None]] = queue.Queue()

        self.image_name_var = tk.StringVar(value="No image selected")
        self.top_left_var = tk.StringVar(value="Not captured")
        self.bottom_right_var = tk.StringVar(value="Not captured")
        self.status_var = tk.StringVar(value="Choose an image, then capture the two canvas corners.")
        self.progress_var = tk.StringVar(value="Idle")
        self.threshold_var = tk.IntVar(value=160)
        self.speed_var = tk.IntVar(value=6500)
        self.minimum_path_var = tk.IntVar(value=12)
        self.simplification_var = tk.DoubleVar(value=1.25)
        self.merge_distance_var = tk.DoubleVar(value=2.0)
        self.batch_size_var = tk.IntVar(value=128)
        self.smoothing_var = tk.BooleanVar(value=True)
        self.dots_var = tk.BooleanVar(value=True)
        self.stroke_var = tk.BooleanVar(value=True)
        self.fill_mode_var = tk.StringVar(value="None")
        self.fill_spacing_var = tk.DoubleVar(value=3.0)
        self.minimum_fill_var = tk.DoubleVar(value=3.0)
        self.hand_drawn_var = tk.BooleanVar(value=False)
        self.hand_jitter_var = tk.DoubleVar(value=0.8)
        self.sketch_passes_var = tk.IntVar(value=1)
        self.hand_seed_var = tk.IntVar(value=1)
        self.topmost_var = tk.BooleanVar(value=False)

        self._build_ui()
        self._hotkeys = [
            keyboard.add_hotkey("f8", lambda: self._ui_events.put(self.start_drawing)),
            keyboard.add_hotkey("f9", self._on_pause_hotkey),
            keyboard.add_hotkey("esc", self._on_stop_hotkey),
        ]
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(25, self._drain_ui_events)

    def _build_ui(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass
        outer = ttk.PanedWindow(self, orient="horizontal")
        outer.pack(fill="both", expand=True, padx=10, pady=10)
        panel = ttk.Frame(outer, padding=8)
        preview_panel = ttk.Frame(outer, padding=(12, 8, 8, 8))
        outer.add(panel, weight=0)
        outer.add(preview_panel, weight=1)

        ttk.Label(panel, text="Drawing control panel", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        ttk.Label(panel, text="This window stays open after every run.", foreground="#555555").pack(anchor="w", pady=(0, 10))

        tabs = ttk.Notebook(panel)
        tabs.pack(fill="both", expand=True, pady=(0, 4))
        setup_tab = ttk.Frame(tabs, padding=2)
        style_tab = ttk.Frame(tabs, padding=2)
        tabs.add(setup_tab, text="Setup & run")
        tabs.add(style_tab, text="Style & quality")

        source = ttk.LabelFrame(setup_tab, text="1. Image", padding=8)
        source.pack(fill="x", pady=4)
        ttk.Button(source, text="Choose image…", command=self.choose_image).pack(anchor="w")
        ttk.Label(source, textvariable=self.image_name_var, wraplength=290).pack(anchor="w", pady=(6, 0))

        canvas = ttk.LabelFrame(setup_tab, text="2. Canvas area", padding=8)
        canvas.pack(fill="x", pady=4)
        ttk.Button(canvas, text="Capture top-left (3 seconds)", command=lambda: self.capture_corner("top-left")).pack(fill="x")
        ttk.Label(canvas, textvariable=self.top_left_var).pack(anchor="w", pady=(2, 6))
        ttk.Button(canvas, text="Capture bottom-right (3 seconds)", command=lambda: self.capture_corner("bottom-right")).pack(fill="x")
        ttk.Label(canvas, textvariable=self.bottom_right_var).pack(anchor="w", pady=(2, 0))

        settings = ttk.LabelFrame(style_tab, text="Drawing settings", padding=8)
        settings.pack(fill="x", pady=4)
        self._number_control(settings, "Threshold", self.threshold_var, 0, 255, self.schedule_preview)
        self._number_control(settings, "Speed (moves/sec)", self.speed_var, 0, 100000)
        self._number_control(settings, "Minimum path length", self.minimum_path_var, 1, 100000)
        self._number_control(settings, "Simplification", self.simplification_var, 0.0, 100.0, self.schedule_preview, increment=0.05)
        self._number_control(settings, "Path merge gap", self.merge_distance_var, 0.0, 100.0, increment=0.25)
        self._number_control(settings, "Input batch size", self.batch_size_var, 1, 1024)
        ttk.Checkbutton(settings, text="Smooth edges (denoise)", variable=self.smoothing_var, command=self.schedule_preview).pack(anchor="w", pady=(4, 0))
        ttk.Checkbutton(settings, text="Remove isolated dots", variable=self.dots_var, command=self.schedule_preview).pack(anchor="w")
        ttk.Separator(settings).pack(fill="x", pady=6)
        ttk.Checkbutton(settings, text="Draw outline stroke", variable=self.stroke_var).pack(anchor="w")
        self._choice_control(settings, "Fill", self.fill_mode_var, ("None", "Hatched", "Cross-hatched", "Solid (dense)"))
        self._number_control(settings, "Fill line gap (px)", self.fill_spacing_var, 0.25, 100.0, increment=0.25)
        self._number_control(settings, "Minimum fill length", self.minimum_fill_var, 0.0, 10000.0, increment=0.5)
        ttk.Separator(settings).pack(fill="x", pady=6)
        ttk.Checkbutton(settings, text="Hand-drawn / sketch strokes", variable=self.hand_drawn_var).pack(anchor="w")
        self._number_control(settings, "Hand wobble (px)", self.hand_jitter_var, 0.0, 12.0, increment=0.1)
        self._number_control(settings, "Sketch passes", self.sketch_passes_var, 1, 4)
        variation = ttk.Frame(settings)
        variation.pack(fill="x", pady=1)
        ttk.Label(variation, text="Sketch variation").pack(side="left")
        ttk.Button(variation, text="New variation", command=self.new_hand_variation).pack(side="right")
        ttk.Checkbutton(settings, text="Keep panel on top", variable=self.topmost_var, command=self._set_topmost).pack(anchor="w")

        actions = ttk.LabelFrame(setup_tab, text="3. Run", padding=8)
        actions.pack(fill="x", pady=4)
        self.start_button = ttk.Button(actions, text="Start drawing (F8)", command=self.start_drawing)
        self.start_button.pack(fill="x")
        self.pause_button = ttk.Button(actions, text="Pause / resume (F9)", command=self.toggle_pause)
        self.pause_button.pack(fill="x", pady=(5, 0))
        self.stop_button = ttk.Button(actions, text="Stop safely (Esc)", command=self.stop_drawing)
        self.stop_button.pack(fill="x", pady=(5, 0))
        ttk.Label(actions, text="Edits made while drawing apply to the next run.", wraplength=290, foreground="#555555").pack(anchor="w", pady=(6, 0))

        ttk.Label(panel, textvariable=self.status_var, wraplength=300, foreground="#1f4e79").pack(fill="x", pady=(8, 0))
        ttk.Label(panel, textvariable=self.progress_var).pack(anchor="w")

        ttk.Label(preview_panel, text="Outline preview", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        ttk.Label(preview_panel, text="Black pixels are the contours the bot will draw.", foreground="#555555").pack(anchor="w", pady=(0, 6))
        self.preview = ttk.Label(preview_panel, text="Choose an image to see its outline preview.", anchor="center", relief="solid")
        self.preview.pack(fill="both", expand=True)
        ttk.Label(preview_panel, text="Activity log").pack(anchor="w", pady=(8, 0))
        self.log = scrolledtext.ScrolledText(preview_panel, height=6, state="disabled", wrap="word")
        self.log.pack(fill="x")

    @staticmethod
    def _number_control(parent: ttk.LabelFrame, label: str, variable: tk.Variable, minimum: float, maximum: float, command: Optional[Callable[[], None]] = None, increment: float = 1) -> None:
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=1)
        ttk.Label(row, text=label).pack(side="left")
        spin = ttk.Spinbox(row, textvariable=variable, from_=minimum, to=maximum, increment=increment, width=10, command=command)
        spin.pack(side="right")
        if command:
            variable.trace_add("write", lambda *_: command())

    @staticmethod
    def _choice_control(parent: ttk.LabelFrame, label: str, variable: tk.StringVar, values: tuple[str, ...]) -> None:
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=1)
        ttk.Label(row, text=label).pack(side="left")
        ttk.Combobox(row, textvariable=variable, values=values, state="readonly", width=15).pack(side="right")

    def _set_topmost(self) -> None:
        self.attributes("-topmost", self.topmost_var.get())

    def new_hand_variation(self) -> None:
        self.hand_seed_var.set(self.hand_seed_var.get() + 1)
        self.log_message("A new hand-drawn variation will be used for the next run.")

    def log_message(self, message: str) -> None:
        self.status_var.set(message)
        self.log.configure(state="normal")
        self.log.insert("end", f"{time.strftime('%H:%M:%S')}  {message}\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def current_settings(self) -> DrawingSettings:
        try:
            return DrawingSettings(
                threshold=self.threshold_var.get(), draw_speed=self.speed_var.get(), min_path_length=self.minimum_path_var.get(),
                smoothing=self.smoothing_var.get(), simplification=self.simplification_var.get(),
                remove_isolated_dots=self.dots_var.get(), path_merge_distance=self.merge_distance_var.get(), batch_size=self.batch_size_var.get(),
                stroke_enabled=self.stroke_var.get(),
                fill_mode={"None": "none", "Hatched": "hatch", "Cross-hatched": "crosshatch", "Solid (dense)": "solid"}.get(self.fill_mode_var.get(), "none"),
                fill_spacing=self.fill_spacing_var.get(), minimum_fill_length=self.minimum_fill_var.get(),
                hand_drawn=self.hand_drawn_var.get(), hand_jitter=self.hand_jitter_var.get(),
                sketch_passes=self.sketch_passes_var.get(), hand_seed=self.hand_seed_var.get(),
            ).normalized()
        except tk.TclError as error:
            raise ValueError("Enter valid numeric settings.") from error

    def choose_image(self) -> None:
        file_name = filedialog.askopenfilename(title="Choose an image to draw", filetypes=[("Image files", "*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tif *.tiff"), ("All files", "*.*")])
        if not file_name:
            return
        path = Path(file_name)
        try:
            gray = load_grayscale_image(path)
        except Exception as error:
            messagebox.showerror("Could not open image", str(error), parent=self)
            return
        self.image_path, self.gray = path, gray
        self.image_name_var.set(f"{path.name}  ({gray.shape[1]:,} × {gray.shape[0]:,})")
        self.log_message(f"Loaded {path.name}.")
        self.refresh_preview()

    def capture_corner(self, corner: str) -> None:
        if self._capture_after is not None:
            return
        self.status_var.set(f"Move pointer to the {corner} of the canvas. Capturing in 3…")
        self.log_message(f"Corner capture started for {corner}.")
        self._capture_countdown(corner, 3)

    def _capture_countdown(self, corner: str, seconds: int) -> None:
        if seconds:
            self.status_var.set(f"Move pointer to the {corner} corner. Capturing in {seconds}…")
            self._capture_after = self.after(1000, lambda: self._capture_countdown(corner, seconds - 1))
            return
        self._capture_after = None
        position = get_cursor_position()
        if corner == "top-left":
            self.top_left = position
            self.top_left_var.set(f"Top-left: {position[0]}, {position[1]}")
        else:
            self.bottom_right = position
            self.bottom_right_var.set(f"Bottom-right: {position[0]}, {position[1]}")
        self.log_message(f"Captured {corner}: {position[0]}, {position[1]}.")

    def schedule_preview(self) -> None:
        if not hasattr(self, "_preview_after"):
            self._preview_after = None
        if self._preview_after is not None:
            self.after_cancel(self._preview_after)
        self._preview_after = self.after(140, self.refresh_preview)

    def refresh_preview(self) -> None:
        self._preview_after = None
        if self.gray is None:
            return
        try:
            preview_image = make_preview(self.gray, self.current_settings(), (760, 520))
            photo = ImageTk.PhotoImage(preview_image)
            self.preview.configure(image=photo, text="")
            self.preview.image = photo
        except Exception as error:
            self.status_var.set(f"Preview error: {error}")

    def start_drawing(self) -> None:
        if self.worker_running:
            return
        error = validate_preparation(self.image_path, self.top_left, self.bottom_right)
        if error:
            self.log_message(error)
            return
        try:
            settings = self.current_settings()
        except ValueError as invalid:
            self.log_message(str(invalid))
            return
        assert self.gray is not None and self.top_left is not None and self.bottom_right is not None
        self.worker_running = True
        self.controls = DrawingControls()
        self.start_button.state(["disabled"])
        self.progress_var.set("Preparing…")
        self.log_message("Preparing a drawing run. Focus the target canvas before it begins.")
        gray, image_size, top_left, bottom_right = self.gray.copy(), (self.gray.shape[1], self.gray.shape[0]), self.top_left, self.bottom_right
        threading.Thread(target=self._run_worker, args=(gray, image_size, top_left, bottom_right, settings, self.controls), daemon=True, name="drawing-worker").start()

    def _run_worker(self, gray: np.ndarray, image_size: tuple[int, int], top_left: Point, bottom_right: Point, settings: DrawingSettings, controls: DrawingControls) -> None:
        def status(message: str) -> None:
            self._ui_events.put(lambda: self.log_message(message))

        def progress(done: int, total: int, elapsed: float) -> None:
            self._ui_events.put(lambda: self.progress_var.set(f"Progress: {done:,}/{total:,} strokes ({done * 100 / total:.1f}%) · {elapsed:.1f}s"))

        try:
            paths = prepare_paths(gray, image_size, top_left, bottom_right, settings, controls, status)
            if controls.stop_requested.is_set():
                summary_message = "Preparation cancelled."
            elif not paths:
                summary_message = "No drawable paths found. Try raising the threshold."
            else:
                summary = DrawingRunner(controls, settings).run(paths, progress, status)
                if summary.cancelled:
                    summary_message = f"Stopped after {summary.completed_paths:,}/{summary.total_paths:,} strokes ({summary.elapsed_seconds:.1f}s)."
                else:
                    summary_message = f"Finished {summary.total_paths:,} strokes in {summary.elapsed_seconds:.1f}s. Ready for another image."
        except Exception as error:
            summary_message = f"Drawing error: {error}"
        self._ui_events.put(lambda: self._finished(summary_message))

    def _finished(self, message: str) -> None:
        self.worker_running = False
        self.start_button.state(["!disabled"])
        self.progress_var.set("Idle")
        self.log_message(message)

    def toggle_pause(self) -> None:
        if self.controls is None:
            return
        paused = self.controls.toggle_pause()
        if paused is True:
            self.log_message("Drawing paused. Press F9 or click Pause / resume to continue.")
        elif paused is False:
            self.log_message("Drawing resumed.")

    def stop_drawing(self) -> None:
        if self.controls and self.worker_running:
            self.controls.stop()
            self.log_message("Stop requested; releasing the mouse after the current input batch.")

    def _on_pause_hotkey(self) -> None:
        self._ui_events.put(self.toggle_pause)

    def _on_stop_hotkey(self) -> None:
        self._ui_events.put(self.stop_drawing)

    def _drain_ui_events(self) -> None:
        try:
            while True:
                self._ui_events.get_nowait()()
        except queue.Empty:
            pass
        if self.winfo_exists():
            self.after(25, self._drain_ui_events)

    def close(self) -> None:
        if self._capture_after is not None:
            self.after_cancel(self._capture_after)
        self.stop_drawing()
        for hotkey in self._hotkeys:
            keyboard.remove_hotkey(hotkey)
        self.destroy()


def run_app() -> None:
    if os.name != "nt":
        raise SystemExit("This drawing bot requires Windows because it uses Win32 SendInput.")
    app = DrawingBotApp()
    app.mainloop()
