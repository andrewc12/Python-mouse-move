"""
voice_mouse_windows.py - the popup used by the "switch windows" voice command.

Tk (standard library only), like voice_mouse_ui.py, but kept out of that module because the hands
process imports it and never needs this popup.
"""
from __future__ import annotations

from voice_mouse_ui import Region


def grab_foreground(widget, user32=None) -> bool:
    """Make `widget`'s window the active one. A program that has not just received input is normally
    refused (it would be rude to steal focus), and a voice command is not input to Windows, so the
    popup could appear without focus and the next "press ..." would land in the window behind it.
    Tapping Alt first makes Windows treat this process as the one in use, which lets
    SetForegroundWindow through (the same trick the original window_switcher.py used).
    Returns True if Windows accepted it; never raises."""
    try:
        if user32 is None:
            import ctypes
            user32 = ctypes.windll.user32
        widget.update_idletasks()
        hwnd = user32.GetAncestor(widget.winfo_id(), 2)           # GA_ROOT
        VK_MENU, KEYUP = 0x12, 0x0002
        user32.keybd_event(VK_MENU, 0, 0, 0)
        user32.keybd_event(VK_MENU, 0, KEYUP, 0)
        return bool(user32.SetForegroundWindow(hwnd))
    except Exception as e:
        print(f"switch windows: could not take the focus ({type(e).__name__}: {e})")
        return False


class WindowSwitcher:
    """The "switch windows" popup: the windows Alt+Tab would show, in front-to-back order.

    `windows` is any object with list_windows() -> [(hwnd, title), ...] and switch(hwnd) -> bool
    (WinWindow in this program, RemoteWindow when the hands process does the Windows calls).
    A click on a row switches to that window, Enter switches the highlighted one, 1-9 switch straight
    away, R refreshes and Esc closes. It is a normal, focusable window: unlike the grid and status
    box, it has to take clicks and keys. It stays open in the grid (so the grid can be used to click
    a row) and is closed when you go to sleep, lock or start dictating.
    """
    WIDTH, MAX_ROWS, PAD = 640, 10, 10
    BG, FG, SELECT_BG, SELECT_FG, HINT = "#202124", "#f1f3f4", "#1a73e8", "#ffffff", "#9aa0a6"

    def __init__(self, root, screen: Region, windows, on_note=lambda text: None):
        import tkinter as tk
        import tkinter.font as tkfont
        self.tk, self.root, self.screen, self.windows = tk, root, screen, windows
        self.on_note = on_note                # short message for the status box
        self.win = self.listbox = None
        self.entries: list[tuple[int, str]] = []
        self.f_title = tkfont.Font(family="Segoe UI", size=11)
        self.f_hint = tkfont.Font(family="Segoe UI", size=9)

    def open(self) -> None:
        """List the windows now and show the popup (or explain why there is nothing to show)."""
        self.close()
        try:
            entries = [(int(hwnd), str(title)) for hwnd, title in (self.windows.list_windows() or [])
                       if str(title).strip()]
        except Exception as e:
            print(f"switch windows: {type(e).__name__}: {e}")
            self.on_note("Could not list windows")
            return
        if not entries:
            print("switch windows: no other windows to switch to")
            self.on_note("No switchable windows")
            return
        self.entries = entries
        self._build()

    def _build(self) -> None:
        tk = self.tk
        win = self.win = tk.Toplevel(self.root)
        win.title("Switch windows")
        win.configure(bg=self.BG)
        win.attributes("-topmost", True)
        win.resizable(False, False)
        win.protocol("WM_DELETE_WINDOW", self.close)

        tk.Label(win, text="Switch windows", bg=self.BG, fg=self.FG, anchor="w",
                 font=("Segoe UI", 13, "bold")).pack(fill="x", padx=self.PAD, pady=(self.PAD, 4))
        body = tk.Frame(win, bg=self.BG)
        body.pack(fill="both", expand=True, padx=self.PAD)
        scroll = tk.Scrollbar(body, orient="vertical")
        rows = min(len(self.entries), self.MAX_ROWS)
        lst = self.listbox = tk.Listbox(
            body, height=rows, activestyle="none", exportselection=False,
            bg=self.BG, fg=self.FG, selectbackground=self.SELECT_BG, selectforeground=self.SELECT_FG,
            font=self.f_title, relief="flat", borderwidth=0, highlightthickness=1,
            highlightbackground="#3c4043", highlightcolor="#3c4043", yscrollcommand=scroll.set)
        scroll.config(command=lst.yview)
        lst.pack(side="left", fill="both", expand=True)
        if len(self.entries) > rows:
            scroll.pack(side="right", fill="y")

        width = min(self.WIDTH, max(360, int(self.screen.w) - 80))
        room = width - 2 * self.PAD - 48
        for i, (_hwnd, title) in enumerate(self.entries, start=1):
            lst.insert("end", f"{i:>2}  {self._clip(title, self.f_title, room)}")
        start = 1 if len(self.entries) > 1 else 0       # like Alt+Tab: the window used before this one
        lst.selection_set(start)
        lst.activate(start)
        lst.see(start)

        tk.Label(win, text="Click a window  ·  Up/Down then Enter  ·  1-9  ·  R refresh  ·  Esc close",
                 bg=self.BG, fg=self.HINT, font=self.f_hint, anchor="w",
                 wraplength=width - 2 * self.PAD).pack(fill="x", padx=self.PAD, pady=(6, self.PAD))

        lst.bind("<ButtonRelease-1>", self._clicked)
        lst.bind("<Return>", self._choose_selected)
        lst.bind("<KP_Enter>", self._choose_selected)
        lst.bind("<MouseWheel>", self._wheel)
        win.bind("<Escape>", self._cancel)
        for n in range(1, 10):                          # 1-9 switch without moving to the list first
            win.bind(str(n), lambda _event, n=n: self._choose(n - 1))
        win.bind("r", self._refresh)
        win.bind("R", self._refresh)

        win.update_idletasks()
        w = width
        h = win.winfo_reqheight()
        x = int(self.screen.x + max(0, (self.screen.w - w) / 2))
        y = int(self.screen.y + max(0, (self.screen.h - h) / 3))
        win.geometry(f"{w}x{h}+{x}+{y}")
        win.deiconify()
        win.lift()
        grab_foreground(win)                            # Windows does not hand focus to a program that
        win.focus_force()                               # was not just used; without this the keys (and
        lst.focus_set()                                 # "press enter") would go to the previous window

    @staticmethod
    def _clip(text: str, font, pixels: float) -> str:
        """Shorten a title until it fits, keeping the start (where the useful part usually is)."""
        if font.measure(text) <= pixels:
            return text
        while text and font.measure(text + "...") > pixels:
            text = text[:-1]
        return text + "..."

    def _wheel(self, event):
        if self.listbox is not None:
            self.listbox.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"

    def _clicked(self, event):
        """A single click on a row switches straight away (clicks below the rows do nothing)."""
        if self.listbox is not None:
            i = self.listbox.nearest(event.y)
            box = self.listbox.bbox(i)
            if box is not None and box[1] <= event.y <= box[1] + box[3]:
                self._choose(i)
        return "break"

    def _choose_selected(self, _event=None):
        if self.listbox is not None:
            sel = self.listbox.curselection()
            try:
                i = int(sel[0]) if sel else int(self.listbox.index("active"))
            except (self.tk.TclError, ValueError, IndexError):
                i = 0
            self._choose(i)
        return "break"

    def _choose(self, i: int):
        if not 0 <= i < len(self.entries):
            return "break"
        hwnd, title = self.entries[i]
        self.close()                                    # give the focus back before switching
        try:
            ok = self.windows.switch(hwnd)
        except Exception as e:
            print(f"switch windows: {type(e).__name__}: {e}")
            self.on_note("Could not switch window")
            return "break"
        if ok is False:
            self.on_note(f"Could not switch to {title[:60]}")
        return "break"

    def _refresh(self, _event=None):
        win = self.win
        if win is not None:
            # Rebuild after this key event has finished, unless the popup was closed meanwhile.
            win.after_idle(lambda: self.open() if self.win is win else None)
        return "break"

    def _cancel(self, _event=None):
        self.close()
        return "break"

    def close(self) -> None:
        """Close the popup if it is open (safe to call when it is not)."""
        win, self.win, self.listbox = self.win, None, None
        self.entries = []
        if win is not None:
            try:
                win.destroy()
            except self.tk.TclError:
                pass

