"""Simple console window switcher for Windows (uses pywin32).

Install:  pip install pywin32

Prints a numbered list of windows, then asks which one to switch to.
Type a number and press Enter. Type q to quit (or just press Enter to refresh).
"""
import pywintypes
import win32api
import win32con
import win32gui


def is_switchable(hwnd):
    """Roughly the same rules Alt+Tab uses."""
    if not win32gui.IsWindowVisible(hwnd):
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
        print("Couldn't switch to that window (it may have closed).")


def main():
    while True:
        windows = list_windows()

        print()
        for i, (_, title) in enumerate(windows, start=1):
            print(f"{i}. {title}")
        print()

        choice = input("Enter a number to switch (q to quit, Enter to refresh): ").strip()

        if choice.lower() == "q":
            break
        if not choice:
            continue
        if choice.isdigit() and 1 <= int(choice) <= len(windows):
            switch_to(windows[int(choice) - 1][0])
        else:
            print("Invalid choice.")


if __name__ == "__main__":
    main()
