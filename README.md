# 🎨 Auto Painter Using Python

A Windows-based image drawing bot that converts images into drawable paths and automatically recreates them on a canvas using mouse input.

## 📸 Screenshots

### 🖥️ Main Interface

![Main Interface](./Screenshot%202026-08-15%20210144.png)

### 🎨 Drawing Preview

![Drawing Preview](./Screenshot%202026-08-15%20210156.png)

### ⚙️ Program Interface

![Program Interface](./Screenshot%202026-08-15%20210204.png)

## ✨ Features

- 🖼️ Supports PNG, JPG, JPEG, BMP, GIF, WEBP, and TIFF
- 🎯 Capture the drawing canvas area
- 👀 Live outline preview
- ⚙️ Adjustable drawing settings
- 🚀 Adjustable drawing speed
- ✏️ Outline drawing
- 🖌️ Hatched and cross-hatched filling
- 🎨 Solid/dense filling
- ✍️ Hand-drawn/sketch effect
- 🎲 Random sketch variations
- 📊 Real-time progress tracking
- ⏸️ Pause and resume
- 🛑 Safe stopping
- 📌 Always-on-top control panel
- ⌨️ Global keyboard shortcuts
- 🧵 Background drawing thread keeps the interface responsive

## ⌨️ Controls

| Key | Action |
|---|---|
| `F8` | Start drawing |
| `F9` | Pause / Resume |
| `ESC` | Stop safely |

## 🚀 How To Use

### 1. Select an Image

Choose the image you want the bot to recreate.

### 2. Select the Canvas

Use **Capture Top-Left** and **Capture Bottom-Right** to define the drawing area.

A 3-second countdown gives you time to move the mouse into position.

### 3. Configure Settings

Adjust the drawing speed, threshold, path length, smoothing, fill style, hand-drawn effect, and other available settings.

### 4. Preview

Check the generated outline before starting the drawing.

### 5. Start Drawing

Focus the target canvas and press **F8**, or click **Start Drawing**.

### 6. Pause or Stop

Press **F9** to pause/resume.

Press **ESC** to safely stop the drawing.

## 🛠️ Requirements

- Windows
- Python 3.x
- Required Python packages
- A target application with a drawable canvas

This project requires Windows because it uses Windows `SendInput` for mouse input.

## 📦 Installation

```bash
git clone https://github.com/wechatwecall77-netizen/auto-painter-using-python.git
cd auto-painter-using-python
pip install -r requirements.txt
