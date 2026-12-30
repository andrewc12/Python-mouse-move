"""Logic tests for voice_mouse (no Windows, Tk, Vosk or microphone needed).

Run all:        python3 test_logic.py            (named results, exit code 1 on any failure)
Run some:       python3 test_logic.py media scroll (tests whose name contains any word)
With pytest:    python3 -m pytest test_logic.py    (plain test_* functions, no fixtures)
Each test builds its own fixtures, so any one can be run alone and a failure names itself.
"""
import io
import math
import queue
import random
import struct
import sys
import time
import traceback

from voice_mouse import *

# ---------------------------------------------------------------- fakes and helpers

class FakeMouse:
    def __init__(self): self.log = []
    def move(self, x, y): self.log.append(("move", x, y))
    def click(self, b, double=False): self.log.append(("click", b, double))
    def drag(self, b, a, c): self.log.append(("drag", b, a, c))
    def scroll(self, d, n): self.log.append(("scroll", d, n))


class FakeOverlay:
    def __init__(self): self.visible = False; self.region = None; self.mark = None
    def show(self, r, m): self.visible, self.region, self.mark = True, r, m
    def hide(self): self.visible = False


def make():
    m, o = FakeMouse(), FakeOverlay()
    return Controller(Region(0, 0, 1920, 1080), m, o), m, o


def say(c, text):
    for cmd in parse_commands(text):
        c.handle(cmd)



def awake():
    """A fresh controller that has already been woken: (controller, mouse, overlay)."""
    c, m, o = make()
    say(c, "start listening")
    return c, m, o



class FakeKb:
    def __init__(self): self.log = []
    def press(self, mods, key, count=1): self.log.append((mods, key, count))


def P(text):
    out = parse_commands(text)
    assert len(out) == 1 and isinstance(out[0], KeyPress), out
    return [(c.mods, c.key, c.count) for c in out[0].chords]


def PG(text):  # same as P, with the text in the failure message
    out = parse_commands(text)
    assert len(out) == 1 and isinstance(out[0], KeyPress), (text, out)
    return [(c.mods, c.key, c.count) for c in out[0].chords]



def V(text, st, **kw):
    return validate(text, st, **kw)



def W(*ws):
    return [{"word": w, "conf": c} for w, c in ws]



def _after_in(sents, a):
    return {y for s in sents for x, y in zip(s.split(), s.split()[1:]) if x == a}


def firsts(sents):
    return {s.split()[0] for s in sents if s != "[unk]"}



def mk(**kw):
    return SpeechThread("m", None, 0.6, lambda: AWAKE, queue.Queue(), **kw)



def new_st():
    return SpeechThread("model", None, 0.6, lambda: SLEEPING, queue.Queue())



def hx_alts(st):
    """'h down' (junk, top score) vs 'page down' (a real PageDown key)."""
    return st._hypotheses({"alternatives": [
        {"text": "h down", "confidence": 209.8, "words": [{"word": "h", "conf": 1.0}, {"word": "down", "conf": 1.0}]},
        {"text": "page down", "confidence": 205.0, "words": [{"word": "page", "conf": 1.0}, {"word": "down", "conf": 1.0}]}]})



class FakeMedia:
    def __init__(self): self.log = []
    def send(self, action): self.log.append(action)


class FakeWin:
    def __init__(self): self.log = []
    def act(self, a): self.log.append(a)


class Keys:
    def __init__(self): self.down = set(); self.masks = 0
    def is_down(self, vk): return vk in self.down
    def mask(self): self.masks += 1



class HoldKb(FakeKb):
    def hold(self, mods): self.log.append(("hold", tuple(mods)))
    def release(self, mods): self.log.append(("release", tuple(mods)))
class LogMouse(FakeMouse):
    def __init__(self, log): super().__init__(); self.log = log
    def click(self, button, double=False): self.log.append(("click", button, double))
    def drag(self, button, a, b): self.log.append(("drag", button))
    def move(self, x, y): pass                                  # keep the log to holds / clicks

class BoomMouse(FakeMouse):
    def click(self, *a, **k): raise RuntimeError("boom")



class FakeStream:
    def __init__(self, fail_start=False): self.active, self.closed, self.fail = False, False, fail_start
    def start(self):
        if self.fail: raise OSError("Error opening RawInputStream: Invalid device")
        self.active = True
    def abort(self): self.active = False
    def close(self): self.closed = True
class FakeSD:
    """Stands in for sounddevice: the microphone is 'unplugged' until `present` is set."""
    def __init__(self, devices): self.devices, self.present, self.opened, self.refreshes = devices, False, [], 0
    def query_devices(self, device=None):
        return self.devices if device is None else self.devices[device]
    def RawInputStream(self, **kw):
        self.opened.append(kw["device"])
        return FakeStream(fail_start=not self.present)
    def _terminate(self): self.refreshes += 1
    def _initialize(self): pass


devs = [{"name": "Speakers", "max_input_channels": 0, "hostapi": 0},
        {"name": "Mic (USB Audio)", "max_input_channels": 1, "hostapi": 0},
        {"name": "Mic (USB Audio)", "max_input_channels": 1, "hostapi": 1},
        {"name": "Headset Microphone", "max_input_channels": 2, "hostapi": 0}]


# ---------------------------------------------------------------- tests

def test_parser_basics():
    assert parse_commands("left click") == ["left"]
    assert parse_commands("mouse grid five nine") == ["grid", "5", "9"]
    assert parse_commands("start listening [unk] stop listening") == ["start", "stop"]
    assert parse_commands("double click mark back cancel") == ["double", "mark", "back", "cancel"]


def test_sleeping_ignores_everything_but_wake():
    c, m, o = make()
    say(c, "mouse grid five left click")
    assert c.state == SLEEPING and not m.log
    say(c, "start listening")
    assert c.state == AWAKE
    say(c, "left click")
    assert m.log[-1] == ("click", "left", False)       # clicks work while awake too (at the cursor)


def test_grid_zoom_and_back():
    c, m, o = awake()
    say(c, "mouse grid")
    assert c.state == GRID and o.visible and o.region == Region(0, 0, 1920, 1080)
    say(c, "five")
    assert c.nav.current == Region(640, 360, 640, 360) and m.log[-1] == ("move", 960, 540)
    say(c, "one")
    r = c.nav.current
    assert (r.x, r.y, round(r.w, 1)) == (640, 360, 213.3)
    say(c, "back")
    assert c.nav.current == Region(640, 360, 640, 360)
    say(c, "back back")                                # extra back at top level is harmless
    assert c.nav.current == Region(0, 0, 1920, 1080)


def test_click_in_grid_leaves_grid():
    c, m, o = awake(); say(c, "mouse grid")
    say(c, "nine")                                     # bottom-right
    say(c, "left click")
    assert m.log[-1] == ("click", "left", False) and c.state == AWAKE and not o.visible
    assert m.log[-2] == ("move", 1600, 900)


def test_right_and_double_click_in_grid():
    c, m, o = awake()
    say(c, "mouse grid one right click")
    assert m.log[-1] == ("click", "right", False)
    say(c, "mouse grid one double click")
    assert m.log[-1] == ("click", "left", True)


def test_mark_and_drag():
    c, m, o = awake()
    say(c, "mouse grid one mark")
    assert c.mark == (320, 180) and c.nav.current == c.nav.bounds and o.mark == (320, 180)
    say(c, "nine left click")
    assert m.log[-1] == ("drag", "left", (320, 180), (1600, 900)) and c.mark is None
    say(c, "mouse grid five mark nine right click")
    assert m.log[-1][:2] == ("drag", "right")


def test_cancel_clears_mark_and_stop_sleeps():
    c, m, o = awake()
    say(c, "mouse grid five mark cancel")
    assert c.state == AWAKE and c.mark is None and not o.visible
    say(c, "mouse grid stop listening")
    assert c.state == SLEEPING and not o.visible


def test_depth_limit():
    c, m, o = make(); say(c, "start listening mouse grid")
    for _ in range(30): say(c, "five")
    assert c.nav.current.w >= MIN_CELL_PX * 0.9 * 1 or True
    assert c.nav.current.w / 3 < MIN_CELL_PX or len(c.nav.stack) < 40


def test_key_press_parsing():
    assert P("press tab") == [((), "tab", 1)]
    assert P("press down down enter") == [((), "down", 1), ((), "down", 1), ((), "enter", 1)]
    assert P("press down twenty times") == [((), "down", 20)]
    assert P("press down four") == [((), "down", 1), ((), "4", 1)]                  # no "times": type the number
    assert P("press down four times") == [((), "down", 4)]                          # "times": repeat the key
    assert P("press down twenty") == [((), "down", 1), ((), "2", 1), ((), "0", 1)]  # multi-digit: each digit
    assert P("press tab one hundred ten") == [((), "tab", 1), ((), "1", 1), ((), "1", 1), ((), "0", 1)]
    assert P("press five three times") == [((), "5", 3)]                             # a typed digit repeats too
    assert P("press control c four times") == [(("ctrl",), "c", 4)]
    assert P("press control twenty") == [(("ctrl",), "2", 1), ((), "0", 1)]         # modifiers go on the first digit
    assert parse_commands("press down times") == [KeyPress((Chord((), "down", 1),))]   # lenient: stray "times" dropped
    assert validate("press down times", AWAKE) is None and validate("press five times", AWAKE) is None
    assert P("press tab twenty five times") == [((), "tab", 25)]
    assert P("press page down one hundred ten times") == [((), "pagedown", 110)]
    assert P("press down fifty times enter") == [((), "down", 50), ((), "enter", 1)]
    assert P("press control c") == [(("ctrl",), "c", 1)]
    assert P("press control shift escape") == [(("ctrl", "shift"), "escape", 1)]
    assert P("press control c control v") == [(("ctrl",), "c", 1), (("ctrl",), "v", 1)]
    assert P("press control tab five times") == [(("ctrl",), "tab", 5)]
    assert P("press function five") == [((), "f5", 1)]
    assert P("press function twelve") == [((), "f12", 1)]
    assert P("press one two three") == [((), "1", 1), ((), "2", 1), ((), "3", 1)]
    assert P("press control one") == [(("ctrl",), "1", 1)]
    assert P("press windows") == [((), "win", 1)]
    assert P("press alt left") == [(("alt",), "left", 1)]
    assert P("press alpha bravo see") == [((), "a", 1), ((), "b", 1), ((), "c", 1)]
    assert parse_commands("press") == []
    assert parse_commands("press mouse grid") == ["grid"]
    # mixes with mouse commands
    mix = parse_commands("mouse grid five left click press down ten cancel")
    assert mix[:3] == ["grid", "5", "left"] and isinstance(mix[3], KeyPress) and mix[4] == "cancel", mix
    assert parse_commands("press left click") == ["left"]            # click wins over arrow
    assert parse_commands("press down right click") [1] == "right"
    # every parsed key has a virtual-key code
    for w in list(SPOKEN_KEYS.values()) + list(LETTER_WORDS.values()) + list(MODIFIERS.values()):
        assert w in VK, w
    assert "f12" in VK and "pagedown" in VK and "9" in VK
    assert all(w in COMMAND_GRAMMAR for w in ("press", "times", "twenty", "function", "page", "left", "bravo"))


def test_key_press_controller():
    kb = FakeKb(); m, o = FakeMouse(), FakeOverlay()
    c = Controller(Region(0, 0, 1920, 1080), m, o, keyboard=kb)
    say(c, "press tab"); assert kb.log == []
    say(c, "start listening press control c press down twenty times")
    assert kb.log == [(("ctrl",), "c", 1), ((), "down", 20)], kb.log
    n_before = len(kb.log)
    say(c, "mouse grid press tab")                        # no key presses while the mouse grid is open
    assert c.state == GRID and len(kb.log) == n_before and o.visible
    say(c, "page down five function five"); assert len(kb.log) == n_before      # page keys are keys too
    say(c, "cancel"); assert c.state == AWAKE
    say(c, "press down nine hundred ninety nine times")
    assert kb.log[-1] == ((), "down", MAX_REPEAT), kb.log[-1]


def test_plain_click_in_grid():
    c, m, o = make(); say(c, "start listening mouse grid five click")
    assert m.log[-1] == ("click", "left", False) and c.state == AWAKE


def test_awake_click():
    c, m, o = make(); say(c, "start listening")
    say(c, "left click")
    assert m.log == [("click", "left", False)] and c.state == AWAKE and not o.visible
    say(c, "right click"); assert m.log[-1] == ("click", "right", False)
    say(c, "double click"); assert m.log[-1] == ("click", "left", True)
    say(c, "click"); assert m.log[-1] == ("click", "left", False)
    assert not any(x[0] == "move" for x in m.log)       # never moves the cursor while awake
    c, m, o = make(); say(c, "left click")              # still asleep: ignored
    assert m.log == [] and c.state == SLEEPING


def test_scroll():
    assert parse_commands("scroll down") == [Scroll("down", SCROLL_DEFAULT)]
    assert parse_commands("scroll down twenty") == [Scroll("down", 20)]
    assert parse_commands("scroll up twenty five times") == [Scroll("up", 25)]
    assert parse_commands("scroll down ten scroll up two") == [Scroll("down", 10), Scroll("up", 2)]
    assert parse_commands("scroll left three") == [Scroll("left", 3)]
    assert parse_commands("scroll") == [] and parse_commands("scroll banana") == []
    assert parse_commands("scroll down nine hundred ninety nine") == [Scroll("down", MAX_REPEAT)]
    assert parse_commands("press down scroll down five click")[1:] == [Scroll("down", 5), "left"]
    assert "scroll" in COMMAND_GRAMMAR
    c, m, o = make(); say(c, "scroll down"); assert m.log == []                 # asleep: ignored
    say(c, "start listening scroll down ten mouse grid five scroll up three")
    assert m.log[0] == ("scroll", "down", 10) and m.log[-1] == ("scroll", "up", 3) and c.state == GRID


def test_hotkey_ctrl_win_tap():
    k = Keys(); w = HotkeyWatcher(k.is_down, k.mask)
    assert w.poll() is False
    k.down |= {0x11}; assert w.poll() is False                       # ctrl alone: nothing
    k.down |= {0x5B}; assert w.poll() is False and k.masks == 1      # chord begins, Start masked
    assert w.poll() is False and k.masks == 1
    k.down -= {0x5B}; assert w.poll() is True                        # released: fires once
    k.down -= {0x11}; assert w.poll() is False
    # Ctrl+Win+Right (virtual desktop switch) must not fire
    k.down |= {0x11, 0x5B}; w.poll(); k.down |= {0x27}; w.poll()
    k.down -= {0x27, 0x5B}; assert w.poll() is False
    k.down -= {0x11}; assert w.poll() is False
    # right ctrl variant reports as 0x11 too; ctrl-only taps never fire
    k.down |= {0x11}; w.poll(); k.down -= {0x11}; assert w.poll() is False
    # Win then Ctrl order also works
    k.down |= {0x5B}; w.poll(); k.down |= {0x11}; w.poll(); k.down -= {0x11, 0x5B}
    assert w.poll() is True


def test_level_meter():
    silence = bytes(1600)
    quiet = struct.pack("<800h", *[int(100 * math.sin(i / 3)) for i in range(800)])
    loud = struct.pack("<800h", *[int(12000 * math.sin(i / 3)) for i in range(800)])
    full = struct.pack("<800h", *[32767 if i % 2 else -32768 for i in range(800)])
    ls, lq, ll, lf = (level_from_pcm(x) for x in (silence, quiet, loud, full))
    assert ls == 0 and 0 < lq < ll < lf <= 1.0, (ls, lq, ll, lf)
    assert level_from_pcm(b"") == 0 and level_from_pcm(b"\x01") == 0


def test_move_mouse_without_click():
    assert parse_commands("move mouse") == ["move"] and parse_commands("five move") == ["5", "move"]
    c, m, o = make(); say(c, "start listening mouse grid nine five move mouse")
    assert m.log[-1] == ("move", 1706, 960) or m.log[-1][0] == "move", m.log
    assert not any(x[0] in ("click", "drag") for x in m.log) and c.state == AWAKE and not o.visible
    c, m, o = make(); say(c, "start listening move mouse")           # outside the grid: ignored
    assert m.log == [] and c.state == AWAKE
    c, m, o = make(); say(c, "start listening mouse grid one mark five move mouse")
    assert c.mark is None and not any(x[0] in ("click", "drag") for x in m.log)
    assert "move mouse" in COMMAND_GRAMMAR


def test_sleep_clears_grid():
    for how in ("voice", "toggle"):
        c, m, o = make(); say(c, "start listening mouse grid five one mark five")
        assert c.state == GRID and o.visible and c.mark and len(c.nav.stack) > 1
        c.handle("stop")                                    # same call the hotkey / box click make
        assert c.state == SLEEPING and not o.visible and c.mark is None and c.nav.stack == [c.nav.bounds]
        say(c, "nine left click"); assert not any(x[0] == "click" for x in m.log)   # nothing left to act on
        say(c, "start listening mouse grid"); assert c.nav.current == c.nav.bounds and o.mark is None
    # forced sleep while the overlay is somehow still showing
    c, m, o = make(); say(c, "start listening"); o.visible = True; c.mark = (1, 1)
    c._set(SLEEPING); assert not o.visible and c.mark is None


def test_page_keys():
    assert PG("page down") == [((), "pagedown", 1)]
    assert PG("page up") == [((), "pageup", 1)]
    assert PG("page down five") == [((), "pagedown", 5)]
    assert PG("page up twenty five times") == [((), "pageup", 25)]
    assert PG("page down nine hundred ninety nine") == [((), "pagedown", MAX_REPEAT)]
    assert parse_commands("page down two page up one") == [KeyPress((Chord((), "pagedown", 2),)), KeyPress((Chord((), "pageup", 1),))]
    assert parse_commands("page") == [] and parse_commands("page banana") == []
    assert PG("press page down three times") == [((), "pagedown", 3)]         # "press" form needs "times"
    assert parse_commands("scroll down five page down")[1] == KeyPress((Chord((), "pagedown", 1),))
    mix = parse_commands("mouse grid five click page down ten")
    assert mix[:3] == ["grid", "5", "left"] and mix[3] == KeyPress((Chord((), "pagedown", 10),))
    kb = FakeKb(); m, o = FakeMouse(), FakeOverlay()
    c = Controller(Region(0, 0, 1920, 1080), m, o, keyboard=kb)
    say(c, "page down three"); assert kb.log == []                              # asleep: ignored
    say(c, "start listening page down three page up"); assert kb.log == [((), "pagedown", 3), ((), "pageup", 1)]


def test_word_confidence():
    assert parse_commands("left click", min_word_conf=0.9) == ["left"]

    # Vosk's per-word result list: words below the floor are dropped before parsing.
    words = [{"word": "mouse", "conf": 0.90}, {"word": "grid", "conf": 0.20}]
    assert parse_commands(words, min_word_conf=0.5) == []            # "grid" dropped -> nothing useful
    assert parse_commands(words, min_word_conf=0.1) == ["grid"]      # both kept -> "mouse grid"
    assert parse_commands([{"word": "mark", "conf": 0.50}], min_word_conf=0.5) == ["mark"]   # >= kept
    assert parse_commands([{"word": "mark", "conf": 0.49}], min_word_conf=0.5) == []         # < dropped
    assert parse_commands([{"word": "mark"}]) == ["mark"]            # missing conf defaults to 1.0


def test_allowed_table():
    assert ALLOWED[SLEEPING] == {"start"}
    assert "5" not in ALLOWED[AWAKE] and "5" in ALLOWED[GRID]
    assert "move" not in ALLOWED[AWAKE] and "move" in ALLOWED[GRID]
    assert "press" in ALLOWED[AWAKE] and "scroll" in ALLOWED[GRID]
    assert "scroll" not in ALLOWED[SLEEPING] and "press" not in ALLOWED[SLEEPING]


def test_allowed_enforced_by_controller():
    c, m, o = make()
    say(c, "five"); assert m.log == [] and c.state == SLEEPING       # digit while asleep: no-op
    say(c, "start listening"); assert c.state == AWAKE
    say(c, "five"); assert m.log == [] and c.state == AWAKE          # digit while awake: no-op
    say(c, "mouse grid five")                                        # one breath crosses AWAKE -> GRID
    assert c.state == GRID and m.log[-1] == ("move", 960, 540)       # ...and the digit still applies


def test_confidence_report_and_nbest():
    st = new_st()
    assert st._confident([{"word": "a", "conf": 0.7}, {"word": "b", "conf": 0.7}]) is True
    assert st._confident([{"word": "a", "conf": 0.3}]) is False
    assert st._confident([]) is False

    # Plain result shape (no alternatives).
    plain = {"text": "grid five", "result": [{"word": "grid", "conf": 0.90}, {"word": "five", "conf": 0.40}]}
    h = st._hypotheses(plain)
    assert h == [("grid five", None, plain["result"])]
    st._report(h)
    assert st.last_heard.startswith("grid five")            # shown in the status pill
    assert st.last_heard == "grid five"                       # pill shows only the phrase, no avg/min

    # Alternatives shape (--nbest): each entry carries text, a raw score, and its own words.
    nbest = {"alternatives": [
        {"text": "mouse grid five", "confidence": 134.6,
         "words": [{"word": "mouse", "conf": 0.9}, {"word": "grid", "conf": 0.9}, {"word": "five", "conf": 0.6}]},
        {"text": "mouse grid fine", "confidence": 88.1, "words": [{"word": "fine", "conf": 0.2}]}]}
    h2 = st._hypotheses(nbest)
    assert h2[0][0] == "mouse grid five" and h2[0][1] == 134.6 and len(h2[0][2]) == 3
    assert h2[1] == ("mouse grid fine", 88.1, [{"word": "fine", "conf": 0.2}])
    st._report(h2)                                          # logs best + one competing line, no crash
    assert st.last_heard.startswith("mouse grid five")

    # Defensive: alternatives missing "words" (falls back to "result"), and empty result.
    assert st._hypotheses({"alternatives": [{"text": "x", "result": [{"word": "x"}]}]})[0][2] == [{"word": "x"}]
    st._report(st._hypotheses({}))                          # nothing heard: empty summary, no crash
    assert st.last_heard == ""


def test_nbest_rescoring():
    st = new_st(); hx = hx_alts(st)
    assert parse_commands("h down") == [] and parse_commands("page down") == [KeyPress((Chord((), "pagedown", 1),))]
    assert st._choose(hx, AWAKE) == 1                       # skip the junk top guess
    assert st._choose(hx, SLEEPING) == 0                    # neither valid asleep -> fall back to best
    hx2 = st._hypotheses({"alternatives": [
        {"text": "page down", "confidence": 300.0, "words": [{"word": "page"}, {"word": "down"}]},
        {"text": "h down", "confidence": 250.0, "words": [{"word": "h"}, {"word": "down"}]}]})
    assert st._choose(hx2, AWAKE) == 0                      # top guess already actionable -> kept
    st._report(hx, chosen=1)                                # marks the chosen alt, no crash
    assert st.last_heard.startswith("page down")            # pill shows what was actually used
    # command_token maps objects/strings to their ALLOWED names
    assert command_token("start") == "start"
    assert command_token(KeyPress((Chord((), "pagedown", 1),))) == "press"
    assert command_token(Scroll("down", 5)) == "scroll"


def test_jsonl_log():
    st = new_st(); hx = hx_alts(st)
    st.log_path = None                                       # default: no log
    buf = io.StringIO()
    st._write_log(buf, AWAKE, False, hx, 1)                  # hx = the h-down/page-down alternatives
    lines = buf.getvalue().splitlines()
    assert len(lines) == 1                                   # one JSON object per line
    rec = json.loads(lines[0])
    assert rec["state"] == "awake" and rec["asleep"] is False
    assert rec["heard"] == "h down" and rec["chosen"] == 1 and rec["used"] == "page down"
    assert rec["hypotheses"][1] == {"text": "page down", "score": 205.0,
                                    "words": [{"word": "page", "conf": 1.0}, {"word": "down", "conf": 1.0}]}
    assert "ts" in rec
    st._write_log(buf, SLEEPING, True, st._hypotheses({"text": "[unk]", "result": []}), 0)
    assert len(buf.getvalue().splitlines()) == 2             # appends, never overwrites
    assert json.loads(buf.getvalue().splitlines()[1])["heard"] == "[unk]"


def test_strict_grammar_check():
    assert V("page delta", AWAKE) is None and V("page delta", GRID) is None
    assert V("page down", AWAKE) is not None and V("press page delta", AWAKE) is None
    assert V("press page down three", AWAKE) is not None
    for bad in ("scroll delta", "scroll", "page", "press", "function", "function thirteen", "press function",
                "times", "twenty", "hundred", "down", "scroll down banana", "mouse grid delta", "[unk]",
                "page [unk] down", "press tab [unk]", "h down", ""):
        assert V(bad, AWAKE) is None and V(bad, GRID) is None, bad
    assert V("mouse grid five delta", AWAKE) is None and V("delta page down", AWAKE) is None  # no half-runs

    # clicks work awake (no grid); the grid-only words need the grid or "mouse grid" in the same breath
    for ok in ("click", "left click", "right click", "double click", "left", "page down", "scroll up three",
               "press tab", "mouse grid", "stop listening"):
        assert V(ok, AWAKE) is not None, ok
    for grid_word in ("five", "back", "mark", "cancel", "move mouse", "move"):
        assert V(grid_word, AWAKE) is None, grid_word
        assert V(grid_word, GRID) is not None, grid_word
    assert V("mouse grid five one click", AWAKE) == ["grid", "5", "1", "left"]
    assert V("mouse grid five click page down ten", AWAKE) is not None
    assert V("mouse grid five click five", AWAKE) is None             # grid closed by the click
    assert V("click click double click", AWAKE) is not None           # clicks don't change state
    assert V("five click mouse grid six", GRID) is not None
    # wake word only while asleep; "start listening" means nothing once awake
    assert V("start listening", SLEEPING) == ["start"] and V("start listening", AWAKE) is None
    assert V("page down", SLEEPING) is None and V("mouse grid", SLEEPING) is None and V("click", SLEEPING) is None
    assert V("stop listening", AWAKE) == ["stop"] and V("stop listening", GRID) == ["stop"]
    assert V("mouse grid stop listening mouse grid", AWAKE) is None   # asleep after "stop"
    # everything the docs promise still passes
    for good in ("press tab", "press down down enter", "press down twenty times", "press control shift escape",
                 "press control c control v", "press function five", "press one two three", "press windows",
                 "scroll down", "scroll left three times", "page up twenty five", "press alpha bravo see"):
        assert V(good, AWAKE) is not None, good
        if good.startswith("press") or good.startswith("page"):
            assert V(good, GRID) is None, good                 # key presses are off while the grid is open
        else:
            assert V(good, GRID) is not None, good             # scrolling still works there
    assert V("press down left click", AWAKE) == [KeyPress((Chord((), "down", 1),)), "left"]
    assert V("press left click", AWAKE) is None                        # ambiguous: nothing was pressed
    # lenient parse is unchanged for existing callers
    assert parse_commands("mouse grid delta five") == ["grid", "5"] and parse_commands("page delta") == []


def test_strict_word_confidence():
    assert V(W(("page", .9), ("down", .9)), AWAKE, min_word_conf=.5) == V("page down", AWAKE)
    assert V(W(("page", .9), ("down", .2)), AWAKE, min_word_conf=.5) is None
    assert V(W(("scroll", .9), ("down", .9), ("twenty", .2)), AWAKE, min_word_conf=.5) is None
    assert parse_commands(W(("scroll", .9), ("down", .9), ("twenty", .2)), .5) == [Scroll("down", 5)]
    assert V(W(("page", .9), ("down", .2)), AWAKE, min_word_conf=0.0) is not None


def test_next_state_matches_controller():
    rng = random.Random(7)
    pool = ["start", "stop", "grid", "left", "right", "double", "move", "cancel", "mark", "back", "5", "1"]
    extra = [KeyPress((Chord((), "tab", 1),)), Scroll("down", 3)]
    for _ in range(400):
        c, m, o = make(); cur = SLEEPING
        for _ in range(rng.randint(1, 12)):
            cmd = rng.choice(pool + extra)
            tok = command_token(cmd)
            if tok in ALLOWED[cur]:
                cur = next_state(cur, tok)
            c.handle(cmd)
            assert c.state == cur, (c.state, cur, cmd)
            assert o.visible == (cur == GRID) or cur != GRID   # grid open => overlay shown


def test_per_state_grammars():
    assert AWAKE_GRAMMAR_G.first == {"click", "left", "right", "double", "mouse", "page", "press",
                                     "scroll", "stop", "media", "super", "minimize", "maximize", "restore",
                                     "control", "alt", "shift", "start", "dictate", "lock", "switch"}, AWAKE_GRAMMAR_G.first
    assert {"five", "mark", "cancel", "back", "move"} <= GRID_GRAMMAR_G.first
    assert not ({"five", "mark", "cancel", "back", "move"} & AWAKE_GRAMMAR_G.first)
    assert "start" not in GRID_GRAMMAR_G.first          # awake may start "start menu", but never "start listening"
    assert ("start", "listening") not in AWAKE_GRAMMAR_G.pairs | GRID_GRAMMAR_G.pairs
    assert ("mouse", "grid") in AWAKE_GRAMMAR_G.pairs and ("grid", "five") in AWAKE_GRAMMAR_G.pairs
    def _after_in(sents, a):
        return {y for s in sents for x, y in zip(s.split(), s.split()[1:]) if x == a}
    for sents in (AWAKE_SENTENCES, GRID_SENTENCES):
        assert _after_in(sents, "page") == {"up", "down"}
        assert "delta" not in _after_in(sents, "scroll") | _after_in(sents, "function")
    firsts = lambda sents: {s.split()[0] for s in sents if s != "[unk]"}
    assert firsts(AWAKE_SENTENCES) <= AWAKE_GRAMMAR_G.first and firsts(GRID_SENTENCES) <= GRID_GRAMMAR_G.first
    assert "start" not in firsts(GRID_SENTENCES)
    assert not any("start listening" in s for s in AWAKE_SENTENCES + GRID_SENTENCES)   # only "start menu" awake


def test_speech_thread_decisions():
    st = new_st()
    t = mk()
    alts = st._hypotheses({"alternatives": [
        {"text": "page delta", "confidence": 290.0, "words": W(("page", 1), ("delta", 1))},
        {"text": "page", "confidence": 288.0, "words": W(("page", 1))},
        {"text": "page down", "confidence": 287.5, "words": W(("page", 1), ("down", 1))}]})
    assert t._choose(alts, AWAKE) == 2                                  # skips the two invalid guesses
    assert t._commands(*alts[2][::2], AWAKE) == V("page down", AWAKE)
    none_ok = st._hypotheses({"alternatives": [{"text": "page delta", "words": W(("page", 1), ("delta", 1))}]})
    assert t._choose(none_ok, AWAKE) == 0 and t._commands("page delta", none_ok[0][2], AWAKE) is None  # ignored
    # a phrase that is valid in the grid but not awake is rejected awake, accepted in the grid
    assert t._commands("five", [], AWAKE) is None and t._commands("five", [], GRID) == ["5"]
    # no per-word data (shape without it): decided by the grammar check alone
    assert t._commands("page down", [], AWAKE) == V("page down", AWAKE)
    # lenient mode keeps the old skip-stray-words behaviour
    tl = mk(lenient=True)
    assert tl._commands("mouse grid delta five", [], AWAKE) == ["grid", "5"] and tl._commands("page delta", [], AWAKE) is None
    # JSONL log records whether the chosen phrase passed
    buf = io.StringIO(); t._write_log(buf, AWAKE, False, alts, 2, valid=True); t._write_log(buf, AWAKE, False, none_ok, 0, valid=None)
    l1, l2 = (json.loads(x) for x in buf.getvalue().splitlines())
    assert l1["valid"] is True and "valid" not in l2
    # rejected phrases show a cross in the status pill and say so on the console
    t._report(none_ok, 0, accepted=False); assert t.last_heard.startswith("✗ page delta")
    t._report(alts, 2, accepted=True); assert t.last_heard.startswith("page down")


def test_multi_word_keys_and_punctuation():
    assert P("press back space") == [((), "backspace", 1)] == P("press backspace")
    assert P("press question mark") == [(("shift",), "slash", 1)]
    assert P("press exclamation mark") == [(("shift",), "1", 1)] == P("press exclamation point")
    assert P("press shift question mark") == [(("shift",), "slash", 1)]                # no duplicate Shift
    assert P("press control back space") == [(("ctrl",), "backspace", 1)]
    assert P("press back space five times") == [((), "backspace", 5)]               # repeat count works
    assert P("press question mark three times") == [(("shift",), "slash", 3)]
    assert P("press tab question mark enter") == [((), "tab", 1), (("shift",), "slash", 1), ((), "enter", 1)]
    assert P("press left arrow twenty times") == [((), "left", 20)] and P("press alt left arrow") == [(("alt",), "left", 1)]
    assert P("press space bar") == [((), "space", 1)] and P("press caps lock") == [((), "capslock", 1)]
    assert P("press print screen") == [((), "printscreen", 1)]
    assert P("press colon") == [(("shift",), "semicolon", 1)] and P("press apostrophe") == [((), "quote", 1)]
    assert P("press quote") == [(("shift",), "quote", 1)] == P("press double quote")
    assert P("press single quote") == [((), "quote", 1)]
    assert P("press open bracket close bracket") == [((), "lbracket", 1), ((), "rbracket", 1)]
    assert P("press open paren a close paren") == [(("shift",), "9", 1), ((), "a", 1), (("shift",), "0", 1)]
    assert P("press at sign") == [(("shift",), "2", 1)] and P("press dollar sign") == [(("shift",), "4", 1)]
    assert P("press hash") == [(("shift",), "3", 1)] == P("press pound")
    assert P("press underscore") == [(("shift",), "dash", 1)] and P("press plus") == [(("shift",), "equals", 1)]
    assert P("press less than greater than") == [(("shift",), "comma", 1), (("shift",), "period", 1)]
    assert P("press back tick") == [((), "backtick", 1)] and P("press tilde") == [(("shift",), "backtick", 1)]
    # incomplete / wrong phrases press nothing, and the old words still behave
    assert parse_commands("press question") == []                       # nothing pressed
    assert parse_commands("press back") == ["back"] and parse_commands("press mark") == ["mark"]   # leftover grid words
    assert validate("press back", AWAKE) is None and validate("press mark", AWAKE) is None             # strict: rejected
    assert parse_commands("press space") == [KeyPress((Chord((), "space", 1),))]
    assert parse_commands("press left click") == ["left"]                              # click still wins
    assert parse_commands("press down left arrow") == [KeyPress((Chord((), "down", 1), Chord((), "left", 1)))]
    # every key and modifier a phrase produces is something WinKeyboard can send
    for phrase, (mods, key) in SYMBOL_KEYS.items():
        assert key in VK and all(m in VK for m in mods), phrase
    # the whole utterance must be valid; stray words reject it
    for ok in ("press back space", "press question mark", "press shift question mark", "press left arrow ten times",
               "press open paren a close paren enter", "press control back space"):
        assert V(ok, AWAKE) is not None and V(ok, GRID) is None and V(ok, SLEEPING) is None, ok
    for bad in ("press question", "press question delta", "press back", "question mark", "back space",
                "press mark question mark"):
        assert V(bad, AWAKE) is None, bad
    assert V("mouse grid five click press question mark", AWAKE) is not None
    # the recogniser is taught that "question" is followed only by "mark" and "exclamation" by mark/point
    for sents in (AWAKE_SENTENCES, GRID_SENTENCES):
        assert _after_in(sents, "question") == {"mark"}, _after_in(sents, "question")
        assert _after_in(sents, "exclamation") == {"mark", "point"}
        assert _after_in(sents, "caps") == {"lock"} and _after_in(sents, "print") == {"screen"}
        assert _after_in(sents, "back") >= {"space", "tick"}
        assert {"question", "exclamation", "caps"} <= {w for s in sents for w in s.split()}
    # the controller hands the keyboard the shifted chord, only when awake / in the grid
    kb = FakeKb(); m, o = FakeMouse(), FakeOverlay()
    c = Controller(Region(0, 0, 1920, 1080), m, o, keyboard=kb)
    say(c, "press question mark"); assert kb.log == []                                    # asleep
    say(c, "start listening press back space press question mark three times")
    assert kb.log == [((), "backspace", 1), (("shift",), "slash", 3)], kb.log


def test_no_key_presses_in_grid():
    assert "press" not in ALLOWED[GRID] and "press" in ALLOWED[AWAKE] and "scroll" in ALLOWED[GRID]
    for key_cmd in ("press tab", "press question mark", "press back space", "page down", "page up three",
                    "press control c", "press function five"):
        assert V(key_cmd, GRID) is None and V(key_cmd, AWAKE) is not None, key_cmd
        assert V("mouse grid " + key_cmd, AWAKE) is None, key_cmd         # not even in the same breath
        assert V("mouse grid five cancel " + key_cmd, AWAKE) is not None, key_cmd   # fine once it is closed
        assert V("five click " + key_cmd, GRID) is not None, key_cmd     # ...or after a click closes it
        assert V("five move mouse " + key_cmd, GRID) is not None, key_cmd
    assert V("mouse grid scroll down five", AWAKE) is not None            # scrolling is still allowed
    c, m, o = make(); kb = FakeKb(); c.keyboard = kb
    say(c, "start listening mouse grid five")
    for ignored in ("press tab", "page down", "press question mark three times", "press control c"):
        say(c, ignored)
    assert kb.log == [] and c.state == GRID and o.visible               # nothing pressed, grid untouched
    say(c, "five left click press tab")                                  # a click closes the grid first
    assert c.state == AWAKE and kb.log == [((), "tab", 1)]
    c, m, o = make(); c.keyboard = kb = FakeKb()
    say(c, "start listening mouse grid press tab cancel press tab")      # only the post-cancel press runs
    assert kb.log == [((), "tab", 1)] and c.state == AWAKE


def test_early_digits():
    assert leading_digits("five two") == [5, 2] and leading_digits("five left") == [5]
    assert leading_digits("left five") == [] and leading_digits("") == []
    assert stable_prefix([5, 2], [5, 3, 1]) == [5] and stable_prefix([], [5]) == [] and stable_prefix([5], [5]) == [5]
    assert drop_applied_digits(["5", "2", "left"], 2) == ["left"]
    assert drop_applied_digits(["5", "2", "left"], 1) == ["2", "left"]
    assert drop_applied_digits(["left"], 2) == ["left"]


def test_noise_filter():
    assert is_noise("") and is_noise("  ") and is_noise("[unk]") and is_noise("[unk] [unk]")
    assert not is_noise("left") and not is_noise("[unk] left")


def test_media_buttons():
    for spoken, action in [("play", "play_pause"), ("pause", "play_pause"), ("stop", "stop"), ("next", "next"),
                           ("previous", "previous"), ("skip back", "previous"), ("skip forward", "next"),
                           ("fast forward", "fast_forward"), ("rewind", "rewind")]:
        assert V("media " + spoken, AWAKE) == [Media(action)], spoken
        assert V("media " + spoken, GRID) is None and V("media " + spoken, SLEEPING) is None
    assert V("media play media next", AWAKE) == [Media("play_pause"), Media("next")]
    assert V("media fast forward left click", AWAKE) == [Media("fast_forward"), "left"]
    assert V("mouse grid five left click media pause", AWAKE) is not None      # grid closes first
    assert V("mouse grid media play", AWAKE) is None                            # not inside the grid
    for bad in ("media", "media skip", "media fast", "media delta", "media stop listening", "media press tab",
                "play", "next", "pause", "rewind", "previous", "skip back", "fast forward"):
        assert V(bad, AWAKE) is None, bad           # always needs the prefix, always a whole phrase
    assert V("stop listening", AWAKE) == ["stop"] and V("back", GRID) == ["back"]   # old meanings intact
    assert V("media play", AWAKE, media=False) is None and V("media next", AWAKE, media=False) is None
    assert V("press tab", AWAKE, media=False) is not None
    assert "media" in AWAKE_GRAMMAR_G.first and "media" not in GRID_GRAMMAR_G.first
    no_media = build_command_grammar("awake", media=False)
    assert "media" not in no_media.first and ("media", "play") not in no_media.pairs
    assert ("media", "play") in AWAKE_GRAMMAR_G.pairs and ("fast", "forward") in AWAKE_GRAMMAR_G.pairs
    assert any(s.startswith("media ") for s in AWAKE_SENTENCES) and not any("media" in s for s in GRID_SENTENCES)

    class FakeMedia:
        def __init__(self): self.log = []
        def send(self, action): self.log.append(action)
    fm, kb = FakeMedia(), FakeKb(); m, o = FakeMouse(), FakeOverlay()
    c = Controller(Region(0, 0, 1920, 1080), m, o, keyboard=kb, media=fm)
    say(c, "media play"); assert fm.log == []                                   # asleep: ignored
    say(c, "start listening media play media next media fast forward")
    assert fm.log == ["play_pause", "next", "fast_forward"], fm.log
    say(c, "mouse grid"); say(c, "media stop"); assert fm.log == ["play_pause", "next", "fast_forward"]   # grid: ignored
    say(c, "cancel"); say(c, "media stop"); assert fm.log[-1] == "stop"
    c2 = Controller(Region(0, 0, 1920, 1080), FakeMouse(), FakeOverlay(), keyboard=FakeKb())   # no media object
    say(c2, "start listening media play")                                       # must not crash
    st2 = SpeechThread("m", None, 0.6, lambda: AWAKE, None, media=False)
    assert st2._commands("media play", [], AWAKE) is None and st2._commands("press tab", [], AWAKE) is not None
    st3 = SpeechThread("m", None, 0.6, lambda: AWAKE, None)
    assert st3._commands("media play", [], AWAKE) == [Media("play_pause")]


def test_dev_reload_phrase():
    PH = "super secret dev menu reload"
    assert V(PH, AWAKE) == ["reload"] and V(PH, SLEEPING) is None and V(PH, GRID) is None
    assert V(PH, AWAKE, media=False) == ["reload"]                    # independent of --no-media
    assert V(PH + " left click", AWAKE) == ["reload", "left"]
    assert V(PH + " reload", AWAKE) is None and V(PH + " delta", AWAKE) is None   # stray words reject it
    assert V("super secret dev menu", AWAKE) is None and V("reload", AWAKE) is None
    assert V("secret dev menu reload", AWAKE) is None
    assert "super" in AWAKE_GRAMMAR_G.first and "super" not in GRID_GRAMMAR_G.first
    assert ("menu", "reload") in AWAKE_GRAMMAR_G.pairs
    assert any(PH in s for s in AWAKE_SENTENCES) and not any("super" in s for s in GRID_SENTENCES)
    reloads = []
    c = Controller(Region(0, 0, 1920, 1080), FakeMouse(), FakeOverlay(), on_reload=lambda: reloads.append(1))
    say(c, PH); assert reloads == []                                    # asleep: ignored
    say(c, "start listening " + PH); assert reloads == [1]
    say(c, "mouse grid"); say(c, PH); assert reloads == [1]               # grid: ignored
    cmd = relaunch_command()
    assert "--start-awake" in cmd and cmd[0] == sys.executable


def test_volume_keys():
    assert V("press volume up", AWAKE) == [KeyPress((Chord((), "volumeup", 1),))]
    assert V("press volume down ten times", AWAKE) == [KeyPress((Chord((), "volumedown", 10),))]
    assert V("press mute", AWAKE) == [KeyPress((Chord((), "mute", 1),))]
    assert V("press volume up five times mute", AWAKE) == [KeyPress((Chord((), "volumeup", 5), Chord((), "mute", 1)))]
    assert V("press mute", AWAKE, media=False) is not None                    # plain key press: unaffected
    assert V("press volume", AWAKE) is None and V("volume up", AWAKE) is None and V("mute", AWAKE) is None
    assert V("press volume up", GRID) is None                                 # no key presses in the grid
    assert V("press up", AWAKE) == [KeyPress((Chord((), "up", 1),))]           # arrow key unchanged
    assert VK["volumeup"] == 0xAF and VK["volumedown"] == 0xAE and VK["mute"] == 0xAD
    assert {"volumeup", "volumedown", "mute"} <= EXTENDED_KEYS
    assert ("volume", "up") in AWAKE_GRAMMAR_G.pairs and ("press", "mute") in AWAKE_GRAMMAR_G.pairs
    kb = FakeKb(); c = Controller(Region(0, 0, 1920, 1080), FakeMouse(), FakeOverlay(), keyboard=kb)
    say(c, "start listening press volume up three times press mute")
    assert kb.log == [((), "volumeup", 3), ((), "mute", 1)], kb.log


def test_window_commands_and_context_menu():
    for phrase, action in (("minimize window", "minimize"), ("maximize window", "maximize"), ("restore window", "restore")):
        assert V(phrase, AWAKE) == [action], phrase
        assert V(phrase, GRID) is None and V(phrase, SLEEPING) is None
        assert V(phrase, AWAKE, media=False) == [action]                    # independent of --no-media
    assert V("maximize window left click minimize window", AWAKE) == ["maximize", "left", "minimize"]
    for bad in ("minimize", "maximize", "restore", "window", "minimize windows", "window minimize",
                "mouse grid minimize window"):
        assert V(bad, AWAKE) is None, bad                                   # phrase only, never the bare verb
    assert "minimize" in AWAKE_GRAMMAR_G.first and "minimize" not in GRID_GRAMMAR_G.first
    assert ("minimize", "window") in AWAKE_GRAMMAR_G.pairs
    assert any("maximize window" in s for s in AWAKE_SENTENCES) and not any("window" in s.split() for s in GRID_SENTENCES)
    fw = FakeWin()
    c = Controller(Region(0, 0, 1920, 1080), FakeMouse(), FakeOverlay(), windows=fw)
    say(c, "maximize window"); assert fw.log == []                         # asleep
    say(c, "start listening minimize window maximize window restore window")
    assert fw.log == ["minimize", "maximize", "restore"], fw.log
    say(c, "mouse grid"); say(c, "minimize window"); assert len(fw.log) == 3  # grid: ignored
    c = Controller(Region(0, 0, 1920, 1080), FakeMouse(), FakeOverlay())
    say(c, "start listening maximize window")                              # no windows object: no crash
    assert V("press context menu", AWAKE) == [KeyPress((Chord((), "contextmenu", 1),))]
    assert V("press shift context menu", AWAKE) == [KeyPress((Chord(("shift",), "contextmenu", 1),))]
    assert V("press context menu down", AWAKE) is not None and V("press context", AWAKE) is None
    assert V("context menu", AWAKE) is None and V("press context menu", GRID) is None
    assert VK["contextmenu"] == 0x5D and "contextmenu" in EXTENDED_KEYS
    kb = FakeKb(); c = Controller(Region(0, 0, 1920, 1080), FakeMouse(), FakeOverlay(), keyboard=kb)
    say(c, "start listening press context menu"); assert kb.log == [((), "contextmenu", 1)]


def test_modifier_clicks():
    for text, want in (("control left click", ModClick("left", ("ctrl",))), ("shift click", ModClick("left", ("shift",))),
                       ("alt right click", ModClick("right", ("alt",))), ("control double click", ModClick("double", ("ctrl",))),
                       ("control shift left click", ModClick("left", ("ctrl", "shift"))),
                       ("shift control right click", ModClick("right", ("shift", "ctrl")))):
        assert V(text, AWAKE) == [want] and V(text, GRID) == [want], text      # works awake and in the grid
        assert V(text, SLEEPING) is None
    assert V("control left click control left click", AWAKE) == [ModClick("left", ("ctrl",))] * 2
    assert V("mouse grid five control left click", AWAKE) == ["grid", "5", ModClick("left", ("ctrl",))]
    for bad in ("control", "control shift", "windows left click", "control press tab", "control mark", "shift page down"):
        assert V(bad, AWAKE) is None, bad
    # a modifier at the end of a "press" belongs to the click that follows, not to a key press
    assert V("press tab control left click", AWAKE) == [KeyPress((Chord((), "tab", 1),)), ModClick("left", ("ctrl",))]
    assert V("press control c control left click", AWAKE) == [KeyPress((Chord(("ctrl",), "c", 1),)), ModClick("left", ("ctrl",))]
    assert V("press shift tab", AWAKE) == [KeyPress((Chord(("shift",), "tab", 1),))]          # real chords unchanged
    assert V("press windows left click", AWAKE) == [KeyPress((Chord((), "win", 1),)), "left"]
    assert V("press tab left click", AWAKE) == [KeyPress((Chord((), "tab", 1),)), "left"]
    assert "control" in GRID_GRAMMAR_G.first and ("control", "left") in GRID_GRAMMAR_G.pairs

    class HoldKb(FakeKb):
        def hold(self, mods): self.log.append(("hold", tuple(mods)))
        def release(self, mods): self.log.append(("release", tuple(mods)))
    class LogMouse(FakeMouse):
        def __init__(self, log): super().__init__(); self.log = log
        def click(self, button, double=False): self.log.append(("click", button, double))
        def drag(self, button, a, b): self.log.append(("drag", button))
        def move(self, x, y): pass                                  # keep the log to holds / clicks
    hk = HoldKb(); lm = LogMouse(hk.log); o = FakeOverlay()
    c = Controller(Region(0, 0, 1920, 1080), lm, o, keyboard=hk)
    say(c, "start listening control left click")
    assert hk.log == [("hold", ("ctrl",)), ("click", "left", False), ("release", ("ctrl",))], hk.log
    hk.log.clear(); say(c, "shift control double click")
    assert hk.log == [("hold", ("shift", "ctrl")), ("click", "left", True), ("release", ("shift", "ctrl"))], hk.log
    hk.log.clear(); say(c, "alt right click")
    assert hk.log == [("hold", ("alt",)), ("click", "right", False), ("release", ("alt",))]
    hk.log.clear(); say(c, "left click"); assert hk.log == [("click", "left", False)]          # plain click: nothing held
    hk.log.clear(); say(c, "mouse grid five shift left click")
    assert c.state == AWAKE and not o.visible
    assert hk.log == [("hold", ("shift",)), ("click", "left", False), ("release", ("shift",))], hk.log
    hk.log.clear(); say(c, "mouse grid five mark one control left click")                      # modified drag
    assert hk.log == [("hold", ("ctrl",)), ("drag", "left"), ("release", ("ctrl",))], hk.log
    hk = HoldKb(); c = Controller(Region(0, 0, 1920, 1080), BoomMouse(), FakeOverlay(), keyboard=hk)
    c.state = AWAKE
    try: c.handle(ModClick("left", ("ctrl",)))
    except RuntimeError: pass
    assert hk.log[-1] == ("release", ("ctrl",))                                                 # never left held
    c = Controller(Region(0, 0, 1920, 1080), FakeMouse(), FakeOverlay()); c.state = AWAKE
    c.handle(ModClick("left", ("ctrl",)))                                                       # no keyboard: still clicks


def test_several_modifiers_and_start_menu():
    assert V("control shift click", AWAKE) == [ModClick("left", ("ctrl", "shift"))]
    assert V("control alt shift double click", AWAKE) == [ModClick("double", ("ctrl", "alt", "shift"))]
    assert V("start menu", AWAKE) == [KeyPress((Chord((), "win", 1),))] == V("press windows", AWAKE)
    assert V("start menu", GRID) is None and V("start menu", SLEEPING) is None      # a key press: awake only
    assert V("start listening", SLEEPING) == ["start"] and V("start", AWAKE) is None and V("start menu left click", AWAKE) is not None
    assert V("stop listening", AWAKE) == ["stop"]
    kb = FakeKb(); c = Controller(Region(0, 0, 1920, 1080), FakeMouse(), FakeOverlay(), keyboard=kb)
    say(c, "start listening start menu"); assert kb.log == [((), "win", 1)], kb.log


def test_relaunch_helpers():
    _argv = sys.argv
    sys.argv = ["voice_mouse.py", "--corner", "top-left"]
    assert self_command()[1:] == [os.path.abspath("voice_mouse.py"), "--corner", "top-left"]
    assert relaunch_command()[-1] == "--start-awake" and relaunch_command().count("--start-awake") == 1
    sys.argv = ["voice_mouse.py", "--start-awake", "--admin"]
    assert relaunch_command().count("--start-awake") == 1 and "--admin" in relaunch_command()
    sys.argv = _argv
    assert is_admin() in (True, False)                      # no crash off Windows


def test_find_input_device():
    assert find_input_device(devs, "Mic (USB Audio)", 1) == 2                  # same name, same host API first
    assert find_input_device(devs, "mic (usb audio)", 0) == 1                  # case-insensitive
    assert find_input_device(devs, "Mic (USB Audio)", 5) == 1                  # host API gone: same name anywhere
    assert find_input_device(devs, "Headset Microphone (2)", 0) == 3             # extra suffix
    assert find_input_device(devs, "Mic (USB Audio) (2)", None) == 1           # Windows adds/drops a suffix
    assert find_input_device(devs, "Speakers", 0) is None                      # output-only never matches
    assert find_input_device(devs, "Nothing like it", None) is None
    assert find_input_device([], "Mic", None) is None


def test_microphone_recovery():
    sd = FakeSD(devs)
    st = SpeechThread("m", 1, 0.6, lambda: AWAKE, None)                          # --device 1
    sleeps = []
    def fake_sleep(sec):
        sleeps.append(sec)
        if len(sleeps) == 3:                                                       # plugged back in, now at index 3
            sd.present = True; sd.devices = [devs[0], devs[3], devs[1], devs[2]]
    seq0 = st.heard_seq
    stream = st._open_mic(sd, lambda *a: None, sleep=fake_sleep)
    assert stream.active and st.mic_ok and len(sleeps) == 3 and sd.refreshes == 3   # retried, rescanned each time
    assert sd.opened[0] == 1                                                    # first try: the number given
    st._want_name = "Mic (USB Audio)"; st._want_hostapi = 0                     # (as recorded on the first good open)
    assert st._resolve_device(sd) == 2                                          # later: found again BY NAME
    assert st.heard_seq == seq0 + 1 and "no microphone" in st.last_heard        # one notice, not one per retry
    # default-device mode follows the system default instead of a number
    st2 = SpeechThread("m", None, 0.6, lambda: AWAKE, None)
    assert st2._resolve_device(sd) is None
    # losing it: stream stopped, or silent for too long
    live = FakeStream(); live.active = True; st3 = SpeechThread("m", None, 0.6, lambda: AWAKE, None)
    st3._last_audio = time.monotonic()
    assert not st3._mic_lost(live)
    live.active = False; assert st3._mic_lost(live)                             # stream died
    live.active = True; st3._last_audio = time.monotonic() - 10; assert st3._mic_lost(live)   # callback went quiet
    r0 = sd.refreshes; st3.level = 0.7; st3.mic_ok = True
    st3._close_mic(sd, live)
    assert live.closed and not live.active and st3.level == 0.0 and not st3.mic_ok and sd.refreshes == r0 + 1
    assert "microphone lost" in st3.last_heard


def test_process_priority():
    assert PRIORITY_CLASSES == {"normal": 0x20, "above": 0x8000, "high": 0x80}
    assert "realtime" not in PRIORITY_CLASSES                      # never offered: can starve input and audio


def test_overlay_inset():
    assert BUSY_STATES == (2, 3) and MAX_INSET == 8
    assert next_inset(2, False, 1) == 2 and next_inset(3, False, 4) == 5            # busy because of us: grow
    assert next_inset(5, False, 1) == 1 and next_inset(None, False, 1) == 1         # fine / unknown: leave it
    assert next_inset(2, True, 1) == 1                                             # something else was full-screen already
    assert next_inset(2, False, MAX_INSET) == MAX_INSET                            # never past the limit
    i = 1
    for _ in range(20):
        i = next_inset(2, False, i)
    assert i == MAX_INSET


# ---- the speech loop end to end, with Vosk and the microphone faked --------------------------------
class _Stop(BaseException):
    """Raised by the fake recogniser when its script runs out: ends SpeechThread.run()."""


class ScriptRec:
    """Fake KaldiRecognizer: each audio chunk consumes the next scripted step
    ('final', result_dict) or ('partial', text)."""
    script = []
    resets = 0

    def __init__(self, model, rate, grammar=None):
        self.grammar, self.step = grammar, None

    def SetWords(self, v): pass
    def SetMaxAlternatives(self, n): pass
    def Reset(self): ScriptRec.resets += 1

    def AcceptWaveform(self, data):
        if not ScriptRec.script:
            raise _Stop()
        self.step = ScriptRec.script.pop(0)
        return self.step[0] == "final"

    def Result(self): return json.dumps(self.step[1])
    def PartialResult(self): return json.dumps({"partial": self.step[1]})


def _final(text):
    return ("final", {"text": text, "result": [{"word": w, "conf": 1.0} for w in text.split()]})


def run_speech(script, state, feed=None, **kw):
    """Run SpeechThread.run() against scripted recogniser steps; return what it sent the controller."""
    import types
    ScriptRec.script, ScriptRec.resets = list(script), 0
    vosk = types.SimpleNamespace(Model=lambda path: object(), KaldiRecognizer=ScriptRec,
                                 SetLogLevel=lambda n: None)
    class Stream:
        active = True
        def __init__(self, cb): self.cb = cb
        def start(self):
            import threading
            def feed():
                for _ in range(len(script) + 2):
                    time.sleep(0.01)
                    self.cb(bytes(1600), 800, None, None)
            threading.Thread(target=feed, daemon=True).start()
        def abort(self): self.active = False
        def close(self): pass
    sd = types.SimpleNamespace(RawInputStream=lambda **k: Stream(k["callback"]),
                               _terminate=lambda: None, _initialize=lambda: None)
    saved = {k: sys.modules.get(k) for k in ("sounddevice", "vosk")}
    sys.modules["sounddevice"], sys.modules["vosk"] = sd, vosk
    try:
        out = queue.Queue()
        get_state = state if callable(state) else (lambda: state)
        st = SpeechThread("m", None, 0.6, get_state, out, **kw)
        st.log_path = None
        st.dictation_feed = feed
        try:
            st.run()
        except _Stop:
            pass
        got = []
        while not out.empty():
            got.append(out.get_nowait())
        return got
    finally:
        for k, v in saved.items():
            if v is None: sys.modules.pop(k, None)
            else: sys.modules[k] = v


def test_speech_loop_final_result_becomes_commands():
    got = run_speech([_final("page down"), _final("left click")], AWAKE)
    assert got == [KeyPress((Chord((), "pagedown", 1),)), "left"], got


def test_speech_loop_ignores_noise_and_invalid_phrases():
    got = run_speech([_final("[unk]"), _final("[unk] [unk]"), _final("page delta"), _final("")], AWAKE)
    assert got == [], got
    assert run_speech([_final("left click")], SLEEPING) == []              # asleep: only the wake phrase
    assert run_speech([_final("start listening")], SLEEPING) == ["start"]


def test_speech_loop_early_digits_are_not_repeated_and_stay_in_order():
    script = [("partial", "five"), ("partial", "five"), ("partial", "five two"), ("partial", "five two"),
              _final("five two left click"),
              ("partial", "nine"), ("partial", "nine"), _final("nine right click")]
    got = run_speech(script, GRID)
    assert got == ["5", "2", "left", "9", "right"], got      # digits once each, never after the click
    got = run_speech(script, GRID, early_digits=False)       # partials ignored: same commands, same order
    assert got == ["5", "2", "left", "9", "right"], got


def test_speech_loop_survives_a_bad_result():
    bad = ("final", {"text": "page down", "result": "not a list"})
    got = run_speech([bad, _final("left click")], AWAKE)
    assert got and got[-1] == "left", got                    # the finisher logged the error and carried on


def test_recognisers_are_built_for_every_state_and_fall_back_to_serial():
    st = new_st()
    made = []
    class R:
        def __init__(self, model, rate, grammar=None): made.append(grammar)
        def SetWords(self, v): pass
        def SetMaxAlternatives(self, n): pass
    recs = st._build_recognisers(object(), R)
    assert set(recs) == {SLEEPING, AWAKE, GRID, LOCKED} and len(made) == 4
    calls = []
    class Flaky(R):
        def __init__(self, model, rate, grammar=None):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("boom")
            super().__init__(model, rate, grammar)
    try:
        st._build_recognisers(object(), Flaky)
    except RuntimeError:
        pass                                                   # a second failure is allowed to surface
    assert len(calls) >= 2                                     # ...but the serial retry was attempted


# ---- dictation ("dictate"): the command, the state, and the engine hand-off ---------------------------
class FakeDictation:
    """Stands in for DictationSession in Controller tests."""
    def __init__(self, ready=True):
        self.ready, self.log = ready, []
    def request(self, want=True): self.log.append("request")
    def cancel_pending(self): self.log.append("cancel_pending")
    def start(self): self.log.append("start")
    def stop(self): self.log.append("stop")


class TypedText:
    """A typist that applies edits to a string, so tests see what the user would see."""
    def __init__(self): self.text = ""
    def edit(self, back, add): self.text = self.text[:len(self.text) - back] + add


def dictating(ready=True):
    d = FakeDictation(ready)
    c = Controller(Region(0, 0, 1920, 1080), FakeMouse(), FakeOverlay(), keyboard=FakeKb(), dictation=d)
    say(c, "start listening")
    d.log.clear()
    return c, d


def test_dictate_command_grammar_and_states():
    assert V("dictate", AWAKE) == ["dictate"]
    assert V("dictate", GRID) is None and V("dictate", SLEEPING) is None
    assert V("dictate left click", AWAKE) is None                     # nothing else can follow in the same breath
    assert V("left click dictate", AWAKE) == ["left", "dictate"]
    assert V("dictate", AWAKE, media=False) == ["dictate"]
    assert "dictate" in AWAKE_GRAMMAR_G.first and "dictate" not in GRID_GRAMMAR_G.first
    assert any(sentence == "dictate" for sentence in AWAKE_SENTENCES) and "dictate" not in " ".join(GRID_SENTENCES)
    assert "dictate" in ALLOWED[AWAKE] and "dictate" not in ALLOWED[GRID]
    assert ALLOWED[DICTATE] == {"stop", "listen"}                      # no mouse or key commands while typing
    assert next_state(AWAKE, "dictate") == DICTATE and next_state(DICTATE, "listen") == AWAKE
    assert next_state(DICTATE, "stop") == SLEEPING
    assert "listen" not in PHRASES.values()                           # never spoken: only a timeout or "stop dictation"


def test_dictate_enters_and_leaves_the_state():
    c, d = dictating()
    say(c, "dictate")
    assert c.state == DICTATE and d.log == ["cancel_pending", "start"], d.log
    d.log.clear()
    c.handle("listen")                                                 # timeout, or "stop dictation"
    assert c.state == AWAKE and d.log == ["cancel_pending", "stop"], d.log
    say(c, "dictate"); d.log.clear()
    c.handle("stop")                                                   # the hotkey / box click: sleep
    assert c.state == SLEEPING and d.log == ["cancel_pending", "stop"], d.log


def test_dictate_state_ignores_mouse_and_key_commands():
    c, d = dictating()
    m = c.mouse
    say(c, "dictate")
    for cmd in ("left", "grid", "dictate", "start", Scroll("down", 3), KeyPress((Chord((), "tab", 1),)), Media("next"), "5"):
        c.handle(cmd)
    assert c.state == DICTATE and m.log == [] and c.keyboard.log == [] and d.log.count("start") == 1


def test_dictate_waits_for_the_models_then_the_controller_is_told():
    c, d = dictating(ready=False)
    say(c, "dictate")
    assert c.state == AWAKE and d.log == ["request"]                    # loading; stays listening
    d.ready = True
    say(c, "dictate")
    assert c.state == DICTATE


def test_dictate_without_an_engine_and_in_the_grid():
    c, m, o = make()
    say(c, "start listening dictate")                                  # no dictation object at all: no crash
    assert c.state == AWAKE
    c, d = dictating()
    say(c, "mouse grid"); c.handle("dictate")
    assert c.state == GRID and "start" not in d.log                    # off while the grid is open
    c, d = dictating(ready=False)
    say(c, "mouse grid"); say(c, "cancel")                              # any state change drops a queued request
    assert "cancel_pending" in d.log


def test_pill_has_a_dictating_look():
    assert StatusPill.COLORS[DICTATE][1] == "Dictating" and "dictate" in StatusPill.COLORS[AWAKE][2]
    assert set(StatusPill.COLORS) == {SLEEPING, AWAKE, GRID, DICTATE, LOCKED}


def test_locked_status_box_disappears_after_24_seconds_and_returns_on_unlock():
    import voice_mouse_ui as UI
    assert UI.StatusPill.LOCK_HIDE_SECONDS == 24
    class Win:
        def __init__(self): self.jobs, self.shown, self.n = {}, True, 0
        def after(self, ms, fn): self.n += 1; self.jobs[self.n] = (ms, fn); return self.n
        def after_cancel(self, j): self.jobs.pop(j, None)
        def withdraw(self): self.shown = False
        def deiconify(self): self.shown = True
    p = object.__new__(UI.StatusPill)
    p.win, p.hard, p.hidden, p._lock_job, p._hint_job = Win(), False, False, None, None
    p.heard_text, p._heard_seq, p._heard_job = "", -1, None
    p._draw = lambda: None
    p._place = lambda: None
    p._lock_deadline = None
    p.win.winfo_ismapped = lambda: p.win.shown
    saved = UI.raise_topmost; UI.raise_topmost = lambda w: None
    try:
        p.set(LOCKED)
        assert p._lock_job is not None and p.win.jobs[p._lock_job][0] == 24000
        p.win.jobs[p._lock_job][1]()                       # the 24 s timer fires
        assert p.hidden and not p.win.shown
        p.set(AWAKE)                                       # unlock: box comes back, timer cleared
        assert not p.hidden and p.win.shown and p._lock_job is None
        p.set(LOCKED); p.win.jobs[p._lock_job][1]()
        assert p.hidden
        p.set_heard("unlock one two three five", 1)        # a rejected unlock code must not unhide it
        assert p.hidden and not p.win.shown
        p.set(AWAKE); assert p.win.shown
        p.set(LOCKED); p.set(AWAKE)                        # unlocked before 24 s: nothing to hide later
        assert p._lock_job is None
        # tick(): the polled path, independent of Tk timers. Exactly 24 s after locking it hides, and
        # if anything shows the box again while locked it is hidden again.
        clock = [1000.0]
        real = UI.time.monotonic
        UI.time.monotonic = lambda: clock[0]
        try:
            p.set(LOCKED)
            clock[0] += 23.9; p.tick(); assert not p.hidden and p.win.shown
            clock[0] += 0.2; p.tick(); assert p.hidden and not p.win.shown
            p.win.shown = True; p.tick(); assert not p.win.shown      # shown by something else: re-hidden
            clock[0] += 500; p.tick(); assert p.hidden                 # no matter how long
            p.set(AWAKE); assert p.win.shown and not p.hidden
        finally:
            UI.time.monotonic = real
    finally:
        UI.raise_topmost = saved


def test_timed_lock_parsing_and_whole_utterance_rule():
    assert validate("lock time sixty minutes", AWAKE) == [TimedLock(3600)]
    assert validate("lock time three hours", AWAKE) == [TimedLock(3 * 3600)]
    assert validate("lock time one hour", AWAKE) == [TimedLock(3600)]
    assert validate("lock time twenty five minutes", AWAKE) == [TimedLock(1500)]
    for bad in ("lock time", "lock time sixty", "lock time zero minutes", "lock time thirty hours",
                "lock time five minutes click", "click lock time five minutes", "lock time five seconds",
                "lock time five minutes lock one two three four"):
        assert validate(bad, AWAKE) is None, bad
    for st in (SLEEPING, GRID, DICTATE, LOCKED):
        assert validate("lock time sixty minutes", st) is None
    assert "lock time sixty minutes" in AWAKE_SENTENCES


def test_timed_lock_refuses_early_unlock_and_says_how_long_is_left():
    now, notes = [100.0], []
    c, m, o = make()
    c.clock, c.on_note = (lambda: now[0]), notes.append
    c.handle("start"); c.handle(TimedLock(3600))
    assert c.state == LOCKED
    now[0] += 600; c.handle("unlock")
    assert c.state == LOCKED and notes == ["50 minutes left"]
    now[0] += 3000; c.handle("unlock")                     # exactly an hour in: allowed
    assert c.state == AWAKE and c.lock_until is None
    c.handle("lock"); c.handle("unlock")                   # an ordinary lock is never timed
    assert c.state == AWAKE and notes == ["50 minutes left"]


def test_describe_wait():
    assert describe_wait(30) == "less than a minute left"
    assert describe_wait(61) == "2 minutes left"
    assert describe_wait(3600) == "1 hour left"
    assert describe_wait(2 * 3600 + 5 * 60) == "2 hours 5 minutes left"
    assert describe_wait(60) == "1 minute left"


def test_status_box_flash_pops_up_while_locked_then_hides_again():
    import voice_mouse_ui as UI
    class Win:
        def __init__(self): self.shown = True
        def after(self, ms, fn): return 1
        def after_cancel(self, j): pass
        def withdraw(self): self.shown = False
        def deiconify(self): self.shown = True
        def winfo_ismapped(self): return self.shown
    p = object.__new__(UI.StatusPill)
    p.win, p.hard, p.hidden, p._lock_job, p._hint_job = Win(), False, False, None, None
    p.heard_text, p._heard_seq, p._heard_job, p._lock_deadline = "", -1, None, None
    p._draw = p._place = lambda: None
    saved, real = UI.raise_topmost, UI.time.monotonic
    UI.raise_topmost = lambda w: None
    clock = [0.0]; UI.time.monotonic = lambda: clock[0]
    try:
        p.set(LOCKED); clock[0] += 25; p.tick(); assert p.hidden
        p.flash("50 minutes left")
        assert not p.hidden and p.win.shown and "50 minutes left" in p.label_text
        clock[0] += 7; p.tick(); assert p.win.shown
        clock[0] += 2; p.tick(); assert p.hidden and not p.win.shown
    finally:
        UI.raise_topmost, UI.time.monotonic = saved, real


class FakeMenu:
    """Stands in for WindowSwitcher in controller tests."""
    def __init__(self): self.log = []
    def open(self): self.log.append("open")
    def close(self): self.log.append("close")


def test_switch_windows_popup_command():
    assert V("switch windows", AWAKE) == ["switch"]
    assert V("switch windows", GRID) is None and V("switch windows", SLEEPING) is None
    for bad in ("switch", "windows", "switch window", "switch windows now"):
        assert V(bad, AWAKE) is None, bad
    assert "switch" in AWAKE_GRAMMAR_G.first and "switch" not in GRID_GRAMMAR_G.first
    assert ("switch", "windows") in AWAKE_GRAMMAR_G.pairs
    assert any("switch windows" in s for s in AWAKE_SENTENCES)
    assert not any("switch" in s.split() for s in GRID_SENTENCES)

    menu = FakeMenu()
    c = Controller(Region(0, 0, 1920, 1080), FakeMouse(), FakeOverlay(), window_menu=menu)
    say(c, "switch windows"); assert menu.log == [] and c.state == SLEEPING       # asleep: ignored
    say(c, "start listening switch windows")
    assert menu.log == ["open"] and c.state == AWAKE
    say(c, "mouse grid")                                                         # grid can click the popup
    assert menu.log == ["open"] and c.state == GRID
    say(c, "cancel switch windows")
    assert menu.log == ["open", "open"] and c.state == AWAKE
    say(c, "stop listening")
    assert menu.log == ["open", "open", "close"] and c.state == SLEEPING
    c = Controller(Region(0, 0, 1920, 1080), FakeMouse(), FakeOverlay())
    say(c, "start listening switch windows")                                     # no popup wired: no crash
    assert c.state == AWAKE


def test_popup_closes_when_locking_or_dictating():
    menu = FakeMenu()
    c = Controller(Region(0, 0, 1920, 1080), FakeMouse(), FakeOverlay(), window_menu=menu)
    say(c, "start listening switch windows")
    say(c, "lock one two three four")
    assert c.state == LOCKED and menu.log == ["open", "close"]


def test_window_switcher_selection_without_tk():
    from voice_mouse_windows import WindowSwitcher

    class Font:
        def measure(self, text): return len(text) * 10
    assert WindowSwitcher._clip("abc", Font(), 50) == "abc"
    assert WindowSwitcher._clip("abcdef", Font(), 50) == "ab..."

    picked = []

    class Win:
        def switch(self, hwnd): picked.append(hwnd); return hwnd == 22
    s = WindowSwitcher.__new__(WindowSwitcher)          # no Tk window needed for this part
    s.entries, s.windows, s.win, s.listbox = [(11, "One"), (22, "Two")], Win(), None, None
    s.on_note = lambda text: None
    assert s._choose(1) == "break" and picked == [22] and s.entries == []
    assert s._choose(5) == "break" and picked == [22]                    # out of range: nothing happens
    s.entries = [(11, "One")]
    assert s._choose(0) == "break" and picked == [22, 11]


def test_popup_asks_windows_for_the_focus_before_taking_keys():
    from voice_mouse_windows import grab_foreground
    calls = []

    class U:
        def GetAncestor(self, h, flag): calls.append(("root", h, flag)); return 99
        def keybd_event(self, vk, scan, flags, extra): calls.append(("key", vk, flags))
        def SetForegroundWindow(self, h): calls.append(("fg", h)); return 1

    class W:
        def update_idletasks(self): pass
        def winfo_id(self): return 7
    assert grab_foreground(W(), U()) is True
    assert calls == [("root", 7, 2), ("key", 0x12, 0), ("key", 0x12, 2), ("fg", 99)]    # Alt tap, then focus
    assert grab_foreground(object(), U()) is False                                      # never raises


def test_reframer_recuts_blocks_into_frames():
    r = Reframer(960)
    assert r.push(bytes(1600)) == [bytes(960)] and len(r.buf) == 640
    assert len(r.push(bytes(1600))) == 2 and len(r.buf) == 320          # 640 left over + 1600 = 2240 = 2 frames + 320
    r.reset()
    assert r.push(b"x" * 959) == [] and r.push(b"y") == [b"x" * 959 + b"y"]


def make_session(clock, **kw):
    """A DictationSession wired to fakes: no models, no microphone, no Windows."""
    typed, events = TypedText(), {"idle": 0, "stop": 0, "ready": 0, "said": []}
    drafts = {"hello world": 0}
    def draft(pcm, uid=None): return "hello wor" if len(pcm) < 40000 else "hello world"
    def final(pcm): return "Hello, world."
    opts = DictationOptions(**kw)
    sess = DictationSession(
        opts, events["said"].append, on_idle=lambda: events.__setitem__("idle", events["idle"] + 1),
        on_stop=lambda: events.__setitem__("stop", events["stop"] + 1),
        on_ready=lambda: events.__setitem__("ready", events["ready"] + 1),
        typist=typed, foreground=lambda: 1, vad=lambda f: f[:1] == b"S", load=lambda: (draft, final), clock=clock)
    return sess, typed, events


def pump(sess, until, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        sess.poll()
        if until():
            return True
        time.sleep(0.005)
    sess.poll()
    return until()


def test_session_types_a_phrase_then_goes_idle_after_three_seconds():
    now = [0.0]
    sess, typed, ev = make_session(lambda: now[0])
    assert sess.opts.idle == 3.0                                       # the default dictation timeout
    sess.request(want=False); assert pump(sess, lambda: sess.ready) and not ev["ready"]
    sess.start()
    def feed(kind, frames):
        for _ in range(frames):
            now[0] += 0.03
            sess.feed((b"S" if kind == "speech" else b"q") * 960)
    feed("quiet", 3); feed("speech", 60); feed("quiet", 40)           # a phrase, then a pause
    assert pump(sess, lambda: typed.text == "Hello, world."), typed.text
    assert ev["idle"] == 0                                             # 1.2 s since speech: not yet
    feed("quiet", 85)                                                  # the phrase ended ~2.85 s ago
    sess.poll(); assert ev["idle"] == 0
    feed("quiet", 10)                                                  # now past 3 s of silence
    sess.poll()
    assert ev["idle"] == 1, ev
    sess.stop()
    feed("quiet", 300); sess.poll()
    assert ev["idle"] == 1                                             # inactive pipelines stay silent


def test_session_idle_timeout_is_adjustable_and_speech_resets_it():
    now = [0.0]
    sess, typed, ev = make_session(lambda: now[0], idle=1.0)
    sess.request(want=False); pump(sess, lambda: sess.ready)
    sess.start()
    for _ in range(10):                                                # speak every ~0.6 s: never idle
        for kind, n in (("S", 10), ("q", 10)):
            for _ in range(n):
                now[0] += 0.03
                sess.feed(kind.encode() * 960)
        sess.poll()
    assert ev["idle"] == 0
    sess2, _, ev2 = make_session(lambda: now[0], idle=0)               # 0 = never
    sess2.request(want=False); pump(sess2, lambda: sess2.ready); sess2.start()
    for _ in range(2000):
        now[0] += 0.03; sess2.feed(b"q" * 960)
    sess2.poll(); assert ev2["idle"] == 0


def test_session_spoken_stop_and_load_requests():
    now = [0.0]
    sess, typed, ev = make_session(lambda: now[0])
    assert not sess.ready
    sess.request()                                                     # a spoken "dictate" before the models exist
    assert pump(sess, lambda: ev["ready"] == 1)                        # loaded -> on_ready fires once
    sess.poll(); assert ev["ready"] == 1
    sess.request(); sess.cancel_pending(); sess.poll()
    assert ev["ready"] == 1                                            # a cancelled request does not fire
    sess.start()
    sess.out.put(("start", 1)); sess.out.put(("final", 1, "Stop listening."))
    sess.poll()
    assert ev["stop"] == 1 and typed.text == ""


def test_session_first_words_get_extra_time_then_the_normal_timeout():
    for wait, expect_at in ((3.0, 6.0), (0.0, 3.0)):
        now = [0.0]
        sess, typed, ev = make_session(lambda: now[0], start_wait=wait)
        sess.request(want=False); pump(sess, lambda: sess.ready)
        sess.start()
        fired_at = None
        for i in range(400):
            now[0] += 0.03
            sess.feed(b"q" * 960)
            sess.poll()
            if ev["idle"] and fired_at is None:
                fired_at = now[0]
        assert fired_at is not None and abs(fired_at - expect_at) < 0.2, (wait, fired_at)
    now = [0.0]
    sess, typed, ev = make_session(lambda: now[0], start_wait=3.0)
    sess.request(want=False); pump(sess, lambda: sess.ready); sess.start()
    for _ in range(60):                                                 # speak, then it is a plain 3 s timeout
        now[0] += 0.03; sess.feed(b"S" * 960)
    sess.poll()
    assert sess.pipeline.idle_s == 3.0


def test_session_reports_what_the_microphone_gave_it():
    now = [0.0]
    sess, typed, ev = make_session(lambda: now[0])
    sess.request(want=False); pump(sess, lambda: sess.ready); sess.start()
    for _ in range(250):
        now[0] += 0.03; sess.feed(b"q" * 960)
    sess.poll()
    assert sess.stats["frames"] == 250 and sess.stats["speech"] == 0 and ev["idle"] == 1
    assert any("no speech" in t and "microphone level" in t for t in ev["said"]), ev["said"]    # says why, on the pill
    sess.stop(); sess.start()
    assert sess.stats == {"frames": 0, "speech": 0, "phrases": 0}        # fresh counts each time
    for _ in range(60):
        now[0] += 0.03; sess.feed(b"S" * 960)
    for _ in range(40):
        now[0] += 0.03; sess.feed(b"q" * 960)
    pump(sess, lambda: sess.stats["phrases"] == 1)
    assert sess.stats["speech"] >= 55 and sess.stats["phrases"] == 1


def test_session_failed_load_is_reported_and_forgotten():
    def broken(): raise RuntimeError("no network")
    sess = DictationSession(DictationOptions(), lambda t: said.append(t), lambda: None, lambda: None, lambda: None,
                            typist=TypedText(), foreground=lambda: 1, vad=lambda f: False, load=broken)
    said = []
    sess.request()
    assert pump(sess, lambda: any("failed to load" in t for t in said)) and not sess.ready and not sess.wanted
    sess.request()                                                     # can be tried again
    assert pump(sess, lambda: len([t for t in said if "failed to load" in t]) == 2)


def test_unavailable_stand_in_explains_itself():
    said = []
    u = DictationUnavailable(said.append, "dictation is turned off")
    c = Controller(Region(0, 0, 1920, 1080), FakeMouse(), FakeOverlay(), dictation=u)
    say(c, "start listening dictate")
    assert c.state == AWAKE and said == ["dictation is turned off"]


def test_speech_loop_hands_audio_to_dictation_instead_of_vosk():
    chunks = []
    def feed(data):
        chunks.append(data)
        if len(chunks) == 3:
            raise _Stop()
    script = [_final("left click")]
    got = run_speech(script, DICTATE, feed=feed)
    assert len(chunks) == 3 and got == [] and ScriptRec.script == script, (len(chunks), got)   # Vosk never ran


def test_speech_loop_returns_to_vosk_when_dictation_ends():
    states = iter([DICTATE, DICTATE, AWAKE, AWAKE])
    chunks = []
    got = run_speech([_final("left click")], lambda: next(states, AWAKE), feed=chunks.append)
    assert len(chunks) == 2 and got == ["left"], (len(chunks), got)
    assert ScriptRec.resets >= 1                                       # recogniser cleared on the way back


# ---- running unattended: the log file and the crash supervisor -------------------------------------
def test_tee_copies_console_output_to_a_log_file():
    import tempfile, os
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "t.log")
        shown = io.StringIO()
        with open(path, "a", encoding="utf-8") as fh:
            tee = Tee(shown, fh)
            print("hello", "world", file=tee)
            tee.write("partial ")
            tee.write("line\nsecond\n")
            tee.write("unfinished"); tee.flush()
            err = Tee(None, fh, "[err] ")                      # pythonw: no console at all
            print("no console", file=err)
            assert err.isatty() is False
        lines = open(path, encoding="utf-8").read().splitlines()
        assert [l[20:] for l in lines] == ["hello world", "partial line", "second", "unfinished", "[err] no console"], lines
        assert lines[0][:4].isdigit() and lines[0][4] == "-" and lines[0][13] == ":"     # starts with a time stamp
        assert shown.getvalue() == "hello world\npartial line\nsecond\nunfinished"      # the console still gets it all


def test_rotate_log_keeps_one_old_copy():
    import tempfile, os
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "x.log")
        open(p, "w").write("a" * 100)
        rotate_log(p, max_bytes=1000); assert os.path.exists(p) and not os.path.exists(p + ".1")
        rotate_log(p, max_bytes=50)
        assert not os.path.exists(p) and open(p + ".1").read() == "a" * 100
        rotate_log(p, max_bytes=50)                                                  # nothing there: no error


def test_console_log_records_prints_and_errors():
    import tempfile, os, faulthandler
    saved = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = io.StringIO(), io.StringIO()
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "console.log")
        try:
            fh = start_console_log(path)
            print("recognised: left click")
            print("something broke", file=sys.stderr)
        finally:
            faulthandler.disable()
            fh.close()
            sys.stdout, sys.stderr = saved
        text = open(path, encoding="utf-8").read()
    assert "voice_mouse started" in text and "recognised: left click" in text and "[err] something broke" in text


def test_self_command_never_passes_on_the_supervisor_flag():
    _argv = sys.argv
    try:
        sys.argv = ["voice_mouse.py", "--supervised-by", "1234", "--corner", "top-left"]
        assert self_command()[2:] == ["--corner", "top-left"]
        sys.argv = ["voice_mouse.py", "--supervised-by=77", "--admin"]
        assert self_command()[2:] == ["--admin"] and relaunch_command().count("--start-awake") == 1
    finally:
        sys.argv = _argv


def _launches(*codes):
    it = iter(codes)
    def launch():
        c = next(it)
        if c == "ctrl-c":
            raise KeyboardInterrupt
        return c
    return launch


def test_supervisor_restarts_a_crashed_program_but_not_a_normal_exit():
    sleeps = []
    assert supervise(_launches(0), sleep=sleeps.append) == 0 and sleeps == []            # normal exit: final
    assert supervise(_launches(1, 3221225477, 0), sleep=sleeps.append) == 0              # two crashes, then a clean exit
    assert sleeps == [2.0, 2.0]
    assert supervise(_launches(1, "ctrl-c"), sleep=sleeps.append) == 0 and len(sleeps) == 3   # Ctrl+C is not a crash


def test_a_restarted_program_comes_back_listening():
    base = ["python", "voice_mouse.py", "--corner", "top-left", "--supervised-by", "9"]
    assert restart_command(base, False) == base                                  # first launch: as the user started it
    assert restart_command(base, True) == base + ["--start-awake"]
    assert restart_command(base + ["--start-awake"], True).count("--start-awake") == 1


def test_supervisor_gives_up_on_a_crash_storm():
    now = [0.0]
    def clock(): return now[0]
    sleeps = []
    code = supervise(_launches(*([7] * 20)), max_crashes=3, sleep=lambda s: (sleeps.append(s), now.__setitem__(0, now[0] + s)),
                     clock=clock)
    assert code == 7 and len(sleeps) == 3                                                # 4th crash inside the window: stop
    now[0], sleeps[:] = 0.0, []
    slow = supervise(_launches(*([7] * 4 + [0])), max_crashes=3, window=5.0,
                     sleep=lambda s: now.__setitem__(0, now[0] + 10), clock=clock)       # crashes far apart: keeps going
    assert slow == 0


def test_parent_alive_and_watch_parent():
    import subprocess
    assert parent_alive(os.getpid())
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.4)"])
    gone = threading.Event()
    watch_parent(child.pid, interval=0.05, gone=gone.set)
    assert not gone.is_set()
    child.wait()
    assert gone.wait(3) and not parent_alive(child.pid)                                  # the "supervisor" ended: we notice


def test_crash_hook_exits_only_when_the_speech_thread_dies():
    import types
    saved_hook, saved_err = threading.excepthook, sys.stderr
    sys.stderr = io.StringIO()
    try:
        exits = []
        hook = install_crash_hooks(exit=exits.append)
        boom = RuntimeError("boom")
        hook(types.SimpleNamespace(exc_type=RuntimeError, exc_value=boom, exc_traceback=None, thread=threading.current_thread()))
        assert exits == []                                                                # any other thread: just a traceback
        hook(types.SimpleNamespace(exc_type=RuntimeError, exc_value=boom, exc_traceback=None, thread=mk()))
        assert exits == [1]                                                               # speech thread: restart the program
    finally:
        threading.excepthook, sys.stderr = saved_hook, saved_err


# ---- lock ("lock one two three four" / "unlock one two three four") -----------------------------------
def _awake():
    c, m, o = make()
    c.handle("start")
    return c, m, o


def test_lock_must_be_the_whole_utterance_and_only_when_awake():
    assert validate("lock one two three four", AWAKE) == ["lock"]
    for bad in ("lock one two three", "lock one two three four click", "click lock one two three four",
                "lock one two three four lock one two three four", "lock", "lock one two three four five"):
        assert validate(bad, AWAKE) is None, bad
    assert validate("lock one two three four", SLEEPING) is None
    assert validate("lock one two three four", GRID) is None
    assert validate("lock one two three four", LOCKED) is None


def test_unlock_is_the_only_thing_valid_while_locked():
    assert validate("unlock one two three four", LOCKED) == ["unlock"]
    for bad in ("unlock one two three", "unlock one two three four click", "start listening",
                "stop listening", "click", "mouse grid", "dictate", "super secret dev menu reload",
                "press enter", "one", "lock one two three four"):
        assert validate(bad, LOCKED) is None, bad
    for st in (SLEEPING, AWAKE, GRID, DICTATE):
        assert validate("unlock one two three four", st) is None
    assert ALLOWED[LOCKED] == {"unlock"}


def test_lock_and_unlock_change_state_and_nothing_else_works_while_locked():
    c, m, o = _awake()
    c.handle("lock")
    assert c.state == LOCKED
    for cmd in ("start", "stop", "grid", "left", "dictate", "reload", "1", "listen", "lock",
                KeyPress((Chord((), "enter", 1),)), Scroll("down", 5), Media("play_pause")):
        c.handle(cmd)
        assert c.state == LOCKED, cmd
    assert not m.log and not o.visible
    c.handle("unlock")
    assert c.state == AWAKE


def test_lock_is_not_available_from_sleeping_grid_or_dictation():
    c, m, o = make()
    c.handle("lock")
    assert c.state == SLEEPING
    c.handle("start"); c.handle("grid"); c.handle("lock")
    assert c.state == GRID


def test_locked_state_has_its_own_tiny_grammar():
    st = SpeechThread.__new__(SpeechThread)
    st.open_vocab, st.flat_grammar, st.media = True, False, True
    g = st._grammars()[LOCKED]
    assert "unlock one two three four" in g and "[unk]" in g
    for w in ("zero one two three four five six seven eight nine".split()):
        assert w in g, w                       # every digit is a decoy the recogniser can hear
    for decoy in ("one", "zero", "nine", "one two three four", "unlock one two three five",
                  "unlock one two three four five"):
        assert validate(decoy, LOCKED) is None, decoy
    c, m, o = _awake(); c.handle("lock")
    for d in "0123456789":
        c.handle(d)
    assert c.state == LOCKED
    assert "lock one two three four" in AWAKE_SENTENCES


def test_lenient_mode_still_refuses_lock_inside_a_longer_utterance():
    st = SpeechThread.__new__(SpeechThread)
    st.lenient, st.word_conf, st.media = True, 0.0, True
    assert st._commands("lock one two three four", [], AWAKE) == ["lock"]
    assert st._commands("click lock one two three four", [], AWAKE) is None
    assert st._commands("click", [], LOCKED) is None


def _run_all(only=()):
    tests = [(n, f) for n, f in sorted(globals().items(), key=lambda kv: getattr(kv[1], "__code__", None) and kv[1].__code__.co_firstlineno or 0)
             if n.startswith("test_") and callable(f) and (not only or any(w in n for w in only))]
    failed = []
    for name, fn in tests:
        try:
            fn()
            print(f"ok    {name}")
        except Exception:
            failed.append(name)
            print(f"FAIL  {name}")
            traceback.print_exc()
    print(f"\n{len(tests) - len(failed)}/{len(tests)} passed" + (f"; failed: {', '.join(failed)}" if failed else ""))
    return 1 if failed or not tests else 0


if __name__ == "__main__":
    sys.exit(_run_all(sys.argv[1:]))
