# Persistent Windows Image Drawing Bot

This is a Windows-only desktop app that converts a picture into simplified outlines and draws them using Win32 `SendInput`.

## Install and run

```powershell
python -m pip install -r requirements.txt
python main.py
```

Keep the control panel open. Pick an image, set the canvas corners, review the preview, then press **Start drawing** (or F8). The app remains open after a run so you can choose a new image or change settings.

## Stroke, fill, and hand-drawn options

The **Style & quality** tab gives you independent controls for the outline and dark areas of the thresholded image:

- **Draw outline stroke** traces crisp contour lines. Leave it enabled when using a fill mode, so the outline is redrawn after the fill.
- **Hatched** fills dark regions with evenly spaced horizontal strokes. Increase *Fill line gap* for a lighter, faster effect.
- **Cross-hatched** adds vertical strokes too for darker shading; it takes about twice as long as hatching.
- **Solid (dense)** places one scanline per image row. This is slowest, but is the closest app-independent fill option.
- **Hand-drawn / sketch strokes** subdivides outlines and introduces controlled, perpendicular pen wobble. Use a small wobble (0.4-1.2 px) for an organic ink line; use two sketch passes for a pencil/sketch effect. **New variation** changes the deterministic pattern used on the next run.

The fill modes apply to pixels considered dark by the threshold. For line art like the supplied example, they reinforce thick dark features rather than filling white areas bounded by an outline. A paint-bucket-style fill would depend on the target application's tools, whereas these fill modes work with any app that accepts mouse drags.

## Controls

- **F8**: start the prepared drawing
- **F9**: pause/resume
- **Esc**: stop the current drawing safely
- **Capture top-left / bottom-right**: press the button, move the pointer to the target Paint canvas corner, and wait for the short countdown. This avoids a calibration key competing with Paint.

The panel is deliberately *not* forced to stay above every other application: that would obstruct the drawing target. It stays open and responsive throughout the run, with an optional **Keep panel on top** setting.

## Notes

- Select the target canvas in a paint application before starting.
- The bot traces *outlines*, not shaded fills. Raise threshold for more dark detail; lower it for less.
- Settings edited during a run apply to the next run. Stop the current run first if you need a new preview.
- The first execution may require Windows permission for global hotkeys/input hooks.
