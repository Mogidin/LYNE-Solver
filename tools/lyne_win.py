# -*- coding: utf-8 -*-
"""Хелперы: найти окно LYNE, привести на передний план, скриншот клиентской области."""
import ctypes
import ctypes.wintypes as wt
import time

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32

# ---- WinAPI ----
SetForegroundWindow = user32.SetForegroundWindow
IsIconic = user32.IsIconic
ShowWindow = user32.ShowWindow
SW_RESTORE = 9

class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

GetClientRect = user32.GetClientRect
ClientToScreen = user32.ClientToScreen
SetProcessDPIAware = user32.SetProcessDPIAware


def find_lyne(process_name="LYNE"):
    """Возвращает hWnd процесса LYNE по имени процесса."""
    import subprocess
    out = subprocess.check_output(
        ["powershell", "-NoProfile", "-Command",
         "Get-Process | Where-Object { $_.ProcessName -eq '%s' -and $_.MainWindowHandle -ne 0 } | Select-Object -First 1 -ExpandProperty MainWindowHandle" % process_name],
        text=True).strip()
    return int(out) if out else None


def get_client_rect(hwnd):
    cr = RECT()
    GetClientRect(hwnd, ctypes.byref(cr))
    return cr.left, cr.top, cr.right, cr.bottom


def client_origin(hwnd):
    """Абсолютные экранные координаты левого-верхнего угла клиентской области."""
    pt = wt.POINT(0, 0)
    ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y


def activate(hwnd):
    if IsIconic(hwnd):
        ShowWindow(hwnd, SW_RESTORE)
    try:
        SetForegroundWindow(hwnd)
    except Exception:
        pass
    time.sleep(0.15)


def capture_client(hwnd, out_path=None):
    """Скриншот клиентской области окна. Возвращает (PIL Img, w, h, ox, oy)."""
    from PIL import ImageGrab
    ox, oy = client_origin(hwnd)
    l, t, r, b = get_client_rect(hwnd)
    w, h = r - l, b - t
    img = ImageGrab.grab(bbox=(ox, oy, ox + w, oy + h), all_screens=True)
    if out_path:
        img.save(out_path)
    return img, w, h, ox, oy


if __name__ == "__main__":
    SetProcessDPIAware()
    hwnd = find_lyne()
    print("hwnd:", hwnd)
    if hwnd:
        activate(hwnd)
        img, w, h, ox, oy = capture_client(hwnd)
        print("client =", w, "x", h, "at", ox, oy)