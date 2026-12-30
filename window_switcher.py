"""Console window switcher for Windows.

Lists the windows you can Alt+Tab to, numbered. Press a number to switch.
No third-party packages needed (uses ctypes + msvcrt).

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

user32 = ctypes.windll.user32
dwmapi = ctypes.windll.dwmapi

GWL_EXSTYLE = -20
GW_OWNER = 4
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
DWMWA_CLOAKED = 14
SW_RESTORE = 9
VK_MENU = 0x12
KEYEVENTF_KEYUP = 0x0002

user32.GetWindowLongW.restype = ctypes.c_long
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindow.restype = wintypes.HWND
user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.BringWindowToTop.argtypes = [wintypes.HWND]

EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def is_switchable(hwnd):
    """Roughly the same rules Alt+Tab uses."""
    if not user32.IsWindowVisible(hwnd):
        return False

    # Skip "cloaked" windows (e.g. UWP apps on other virtual desktops).
    cloaked = ctypes.c_int(0)
    dwmapi.DwmGetWindowAttribute(
        hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
    )
    if cloaked.value:
        return False

    ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    if ex_style & WS_EX_TOOLWINDOW:
        return False
    # Owned windows (dialogs etc.) don't show in Alt+Tab unless AppWindow.
    if user32.GetWindow(hwnd, GW_OWNER) and not (ex_style & WS_EX_APPWINDOW):
        return False

    return user32.GetWindowTextLengthW(hwnd) > 0


def list_windows():
    windows = []

    def callback(hwnd, _lparam):
        if is_switchable(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if title and title != "Program Manager":
                windows.append((hwnd, title))
        return True

    user32.EnumWindows(EnumWindowsProc(callback), 0)
    return windows


def switch_to(hwnd):
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    # Tapping Alt lets SetForegroundWindow succeed despite Windows' focus lock.
    user32.keybd_event(VK_MENU, 0, 0, 0)
    user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)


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
