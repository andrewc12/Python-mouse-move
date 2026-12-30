"""Console window switcher for Windows (uses pywin32).

Install:  pip install pywin32

Lists the windows you can Alt+Tab to, numbered. Press a number to switch.

Keys:
  1-9 ...... switch to that window (for 10+ windows, type the number; it
             switches as soon as it's unambiguous, or press Enter)
  r ........ refresh the list
  q / Esc .. quit
"""
import ctypes
import msvcrt
import os
from ctypes import wintypes

import pywintypes
import win32api
import win32con
import win32gui

DWMWA_CLOAKED = 14


def is_cloaked(hwnd):
    """True for windows hidden by Windows (e.g. UWP apps on other desktops).
    pywin32 doesn't expose the DWM API, so this one check uses ctypes."""
    cloaked = ctypes.c_int(0)
    ctypes.windll.dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(hwnd), DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
    )
    return bool(cloaked.value)


def is_switchable(hwnd):
    """Roughly the same rules Alt+Tab uses."""
    if not win32gui.IsWindowVisible(hwnd) or is_cloaked(hwnd):
        return False

    ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
    if ex_style & win32con.WS_EX_TOOLWINDOW:
        return False
    # Owned windows (dialogs etc.) don't show in Alt+Tab unless AppWindow.
    if win32gui.GetWindow(hwnd, win32con.GW_OWNER) and not (
        ex_style & win32con.WS_EX_APPWINDOW
    ):
        return False

    return bool(win32gui.GetWindowText(hwnd).strip())


def list_windows():
    windows = []

    def callback(hwnd, _extra):
        if is_switchable(hwnd):
            title = win32gui.GetWindowText(hwnd).strip()
            if title != "Program Manager":
                windows.append((hwnd, title))

    win32gui.EnumWindows(callback, None)
    return windows


def switch_to(hwnd):
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    # Tapping Alt lets SetForegroundWindow succeed despite Windows' focus lock.
    win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
    win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
    try:
        win32gui.SetForegroundWindow(hwnd)
    except pywintypes.error:
        pass  # window closed or refused focus


def draw(windows, typed=""):
    os.system("cls")
    print("Switch to window  (r = refresh, q/Esc = quit)\n")
    width = len(str(len(windows)))
    for i, (_, title) in enumerate(windows, start=1):
        print(f"  {i:>{width}}. {title}")
    print()
    if len(windows) > 9:
        print(f"Number: {typed}", end="", flush=True)
    else:
        print("Press a number: ", end="", flush=True)


def main():
    windows = list_windows()
    typed = ""
    draw(windows, typed)

    while True:
        ch = msvcrt.getwch()

        # Arrow/function keys send a two-char sequence; swallow the second.
        if ch in ("\x00", "\xe0"):
            msvcrt.getwch()
            continue

        if ch in ("q", "Q", "\x1b"):
            os.system("cls")
            return

        if ch in ("r", "R"):
            windows = list_windows()
            typed = ""
            draw(windows, typed)
            continue

        if ch == "\b":
            typed = typed[:-1]
            draw(windows, typed)
            continue

        if ch.isdigit():
            typed += ch
            n = int(typed)
            count = len(windows)
            # Switch immediately once no longer number could still match.
            if 1 <= n <= count and n * 10 > count:
                switch_to(windows[n - 1][0])
                typed = ""
                windows = list_windows()
                draw(windows, typed)
            elif n > count or n == 0:
                typed = ""
                draw(windows, typed)
            else:
                draw(windows, typed)
            continue

        if ch == "\r" and typed:
            n = int(typed)
            if 1 <= n <= len(windows):
                switch_to(windows[n - 1][0])
            typed = ""
            windows = list_windows()
            draw(windows, typed)


if __name__ == "__main__":
    main()
