from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Tuple

import numpy as np


INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("union",)
    _fields_ = [("type", wintypes.DWORD), ("union", INPUTUNION)]


def enable_dpi_awareness() -> None:
    """Keep calibration and mouse events in the same physical-pixel coordinates."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def get_cursor_position() -> Tuple[int, int]:
    point = POINT()
    if not ctypes.windll.user32.GetCursorPos(ctypes.byref(point)):
        raise ctypes.WinError(ctypes.get_last_error())
    return point.x, point.y


class MouseDriver:
    """Fast absolute mouse output. Mouse button events do not reposition the cursor."""

    def __init__(self) -> None:
        self.user32 = ctypes.windll.user32
        self.user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
        self.user32.SendInput.restype = wintypes.UINT
        self.virtual_left = self.user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
        self.virtual_top = self.user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        self.virtual_width = self.user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
        self.virtual_height = self.user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
        self.button_is_down = False
        if self.virtual_width < 2 or self.virtual_height < 2:
            raise RuntimeError("Could not read virtual desktop dimensions.")

    def _absolute_coordinates(self, x: int, y: int) -> Tuple[int, int]:
        absolute_x = round((x - self.virtual_left) * 65535 / (self.virtual_width - 1))
        absolute_y = round((y - self.virtual_top) * 65535 / (self.virtual_height - 1))
        return max(0, min(65535, absolute_x)), max(0, min(65535, absolute_y))

    def _send(self, event: INPUT) -> None:
        sent = self.user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(INPUT))
        if sent != 1:
            raise ctypes.WinError(ctypes.get_last_error())

    def move_to(self, x: int, y: int) -> None:
        dx, dy = self._absolute_coordinates(x, y)
        event = INPUT(type=INPUT_MOUSE)
        event.mi = MOUSEINPUT(dx, dy, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, 0, 0)
        self._send(event)

    def _button(self, flag: int) -> None:
        event = INPUT(type=INPUT_MOUSE)
        event.mi = MOUSEINPUT(0, 0, 0, flag, 0, 0)
        self._send(event)

    def mouse_down(self) -> None:
        if not self.button_is_down:
            self._button(MOUSEEVENTF_LEFTDOWN)
            self.button_is_down = True

    def mouse_up(self) -> None:
        if self.button_is_down:
            self._button(MOUSEEVENTF_LEFTUP)
            self.button_is_down = False

    def move_many(self, points: np.ndarray) -> None:
        """Send one efficient batch, including a retry for any partial SendInput call."""
        count = len(points)
        if not count:
            return
        events = (INPUT * count)()
        for index, point in enumerate(points):
            dx, dy = self._absolute_coordinates(int(point[0]), int(point[1]))
            events[index].type = INPUT_MOUSE
            events[index].mi = MOUSEINPUT(dx, dy, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, 0, 0)

        offset = 0
        while offset < count:
            remaining_events = ctypes.cast(
                ctypes.byref(events, offset * ctypes.sizeof(INPUT)),
                ctypes.POINTER(INPUT),
            )
            sent = self.user32.SendInput(count - offset, remaining_events, ctypes.sizeof(INPUT))
            if not sent:
                raise ctypes.WinError(ctypes.get_last_error())
            offset += sent
