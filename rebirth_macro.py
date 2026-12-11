"""
Rebirth macro - the engine. The window is glass_ui.py (a web page in pywebview).

Modes (Home page):
    Rebirth  - Progress -> x10 -> Rebirth -> Confirm -> Upgrades -> Buy Everything I Can -> Sure? -> repeat
               (optionally waits until the cash at the top left can afford the next x10)
    Potions  - watches Merlin's shop and buys/drinks the potions you toggle on
    Both     - watches the shop; when the cash reaches your target it rebirths x10 until it can't
               afford another, then presses E to reopen the shop
Layouts: One Roblox (full-screen pictures in images/fullscreen), Two side by side (images/) or
Three side by side (images/three - falls back to the two-side-by-side pictures until you capture
its own). The "Arrange windows" button on Home lays the Roblox windows out for you.

Setup + run:  double-click 'Start Macro.bat' (installs everything the first time, then opens the UI).

Usage:
    Capture each button (Rebirth / Potions pages), Test it, then Start (F9). F8 stops.
"""

import collections
import ctypes
import datetime
import json
import os
import queue
import shutil
import sys
import threading
import time
import traceback
import tkinter as tk
import urllib.error
import urllib.request
import uuid

import cv2
import keyboard
import numpy as np
import pyautogui
from PIL import Image, ImageTk

# Make Windows report real pixel coordinates (must happen before Tk starts)
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


# ---------------------------------------------------------------- real mouse input (Windows)
IS_WIN = os.name == "nt"
if IS_WIN:
    from ctypes import wintypes

    ULONG_PTR = ctypes.c_size_t

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    _user32 = ctypes.windll.user32
    _MOVE, _LDOWN, _LUP, _ABS = 0x0001, 0x0002, 0x0004, 0x8000


def _send(flags, dx=0, dy=0):
    inp = INPUT(type=0, mi=MOUSEINPUT(dx, dy, 0, flags, 0, 0))
    _user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))


SCAN_E = 0x12


def _key_tap(scan, hold=0.06):
    """Press and release a key by scan code (games like Roblox ignore virtual-key-only input)."""
    for flags in (0x0008, 0x0008 | 0x0002):              # KEYEVENTF_SCANCODE, then + KEYUP
        inp = INPUT(type=1, ki=KEYBDINPUT(0, scan, flags, 0, 0))
        _user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))
        time.sleep(hold)


def _abs_move(x, y):
    sw, sh = _user32.GetSystemMetrics(0), _user32.GetSystemMetrics(1)
    _send(_MOVE | _ABS, int(x * 65535 / max(sw - 1, 1)), int(y * 65535 / max(sh - 1, 1)))


pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.02

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
IMG_DIR = os.path.join(BASE_DIR, "images")
SETTINGS_FILE = os.path.join(BASE_DIR, "settings.json")
# Each layout keeps its own pictures - the game scales its menus with the window size.
LAYOUT_DIRS = {"dual": IMG_DIR, "single": os.path.join(IMG_DIR, "fullscreen"),
               "triple": os.path.join(IMG_DIR, "three")}
LAYOUT_NAMES = {"single": "One Roblox (focused)", "dual": "Two Roblox side by side",
                "triple": "Three Roblox side by side"}
LAYOUT_COUNT = {"single": 1, "dual": 2, "triple": 3}
MODE_NAMES = {"rebirth": "Rebirth loop", "potions": "Potion auto-buy", "both": "Potions + rebirths"}
for _d in LAYOUT_DIRS.values():
    os.makedirs(_d, exist_ok=True)
_img_dir = LAYOUT_DIRS["dual"]


def set_layout(layout):
    global _img_dir
    _img_dir = LAYOUT_DIRS.get(layout, IMG_DIR)

# key, label shown in the GUI, required?
STAGES = [
    ("progress", "Progress tab", True),
    ("x10", "x10 button", True),
    ("rebirth", "Rebirth button", True),
    ("confirm", "Confirm button", False),
    ("upgrades", "Upgrades tab", True),
    ("buy_all", "Buy everything I can", True),
    ("buy_confirm", "'Sure?' button", False),
    ("auto_off", "Auto roll showing OFF", False),
    ("auto_on", "Auto roll showing ON", False),
]

# key, name, description   (image saved as images/potion_<key>.png)
POTIONS = [
    ("luck1", "Luck Potion I", "x1.5 luck - 5 min"),
    ("cash1", "Cash Potion I", "x1.5 cash from sales - 10 min"),
    ("luck2", "Luck Potion II", "x2 luck - 10 min"),
    ("speed", "Speed Potion", "30% faster rolls - 10 min"),
    ("cash2", "Cash Potion II", "x2 cash from sales - 10 min"),
    ("luck3", "Luck Potion III", "x3 luck - 10 min"),
    ("divine", "Divine Elixir", "x6 luck - 5 min"),
]
POTION_NAMES = {k: n for k, n, _ in POTIONS}
STAGE_LABELS = {k: n for k, n, _ in STAGES}

SHOP_BUTTONS = [
    ("shop_open", "Open shop button", "Opens Merlin's shop (needed to buy during the rebirth loop)"),
    ("shop_close", "Close (X) button", "Closes the shop again"),
    ("potion_confirm", "Purchase confirm", "Only if the game asks to confirm a purchase"),
]

# key, label, default
SETTINGS = [
    ("capture_delay", "Capture delay (s)", "3"),
    ("conf", "Color match", "0.80"),
    ("edge_conf", "Outline match", "0.62"),
    ("step_delay", "Delay after click (s)", "0.0"),
    ("rebirth_delay", "Delay after rebirth (s)", "0.0"),
    ("timeout", "Wait for button (s)", "5"),
    ("hover", "Hover before click (s)", "0.03"),
    ("hold", "Mouse hold time (s)", "0.03"),
    ("verify", "Wait to verify click (s)", "1.5"),
    ("potion_every", "Potion check every (s)", "120"),
    ("potion_scan", "Potion scan interval (s)", "0.3"),
]

REF_SIZE = [958, 1000]   # Roblox window size (client area) the pictures were captured at

STOP_KEY = "f8"
START_KEY = "f9"
POTION_KEY = "f10"

ROI_MARGIN = 40          # px around a button's last known spot to search first
FULL_SCAN_EVERY = 0.25   # s; how often to fall back to a full-screen search while a button is missing
POLL_SLEEP = 0.005       # s between screen checks
RB_MISS_LIMIT = 3        # failed rebirth-count reads in a row before it's only tried now and then
RB_RETRY_EVERY = 10      # ...every this many cycles
MAX_BUYS = 10            # max purchases of one potion per pass
POTION_CONF = 0.88       # stricter match for potions (Luck I/II/III and the inventory icons look alike)
POTION_DIFF = 11         # max colour difference for a potion match (right one <= ~7, look-alikes >= ~14)
DRINK_WAIT = 0.6         # s max wait for a potion's count to drop after a drink
DRINK_FAST = 0.15        # s wait per drink on big stacks whose count is rounded (x1.30K)
DRINK_BUDGET = 5.0       # s of drinking per pass before checking the shop for restocks again
DRINK_BUDGET_REBIRTH = 20.0  # s of drinking per potion check during the rebirth loop
AUTO_COOLDOWN = 4.0
UPGRADE_CLICKS = 8
UPGRADE_FOCUS = 45.0     # s to stay on the Upgrades panel buying as cash comes in, before a quick shop visit
SHOP_VISIT = 6.0         # s at the shop (buy restocks, drink) before going back to the upgrades       # max "Buy everything" clicks per visit to the Upgrades panel
HUD_CONF = 0.85          # HUD label match (on slightly blurred images: right one >= 0.94, wrong <= 0.76)      # never click auto roll twice within this many seconds

# ---------------------------------------------------------------- theme
BG = "#0a0a0f"
SURFACE = "#14141c"
SURFACE2 = "#1d1d29"
BORDER = "#262635"
BORDER_HI = "#34344a"
PURPLE = "#8b5cf6"
PURPLE_HI = "#a78bfa"
PURPLE_DIM = "#2a1f4d"
TEXT = "#ffffff"
MUTED = "#9a9ab0"
FAINT = "#5c5c72"
GREEN = "#4ade80"
GREEN_DIM = "#123321"
AMBER = "#fbbf24"

F_TITLE = ("Segoe UI Semibold", 17)
F_TAB = ("Segoe UI Semibold", 11)
F_BODY = ("Segoe UI", 10)
F_BOLD = ("Segoe UI Semibold", 10)
F_SMALL = ("Segoe UI", 9)
F_CAPS = ("Segoe UI Semibold", 8)
F_MONO = ("Consolas", 9)


class Stopped(Exception):
    pass


# ---------------------------------------------------------------- matching
def save_path(key):
    """Where a new capture goes: always the current layout's own folder."""
    return os.path.join(_img_dir, key + ".png")


def img_path(key):
    p = os.path.join(_img_dir, key + ".png")
    if _img_dir == LAYOUT_DIRS["triple"] and not os.path.exists(p):
        return os.path.join(LAYOUT_DIRS["dual"], key + ".png")   # until three-wide ones are captured
    return p


def best_match(screen_bgr, tpl_bgr, conf, edge_conf, max_diff=None):
    """Color match first, then outline match (ignores fill color / hover state).
    edge_conf > 1 disables the outline match. max_diff also requires the colours to be
    close (mean pixel difference), e.g. so Luck Potion II never passes for Luck Potion III.
    Returns (box (x, y, w, h) or None, score, method)."""
    h, w = tpl_bgr.shape[:2]
    sh, sw = screen_bgr.shape[:2]
    if h > sh or w > sw:
        return None, 0.0, "none"

    res = cv2.matchTemplate(screen_bgr, tpl_bgr, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(res)
    if score >= conf:
        if max_diff is not None:
            # compare colours after removing any overall brightness shift (the shop panel is
            # see-through, so the scenery behind it brightens or darkens everything)
            patch = screen_bgr[loc[1]:loc[1] + h, loc[0]:loc[0] + w].astype(np.float32)
            t = tpl_bgr.astype(np.float32)
            diff = np.abs((patch - patch.mean(axis=(0, 1))) - (t - t.mean(axis=(0, 1)))).mean()
            if float(diff) > max_diff:
                return None, float(score), "none"
        return (loc[0], loc[1], w, h), float(score), "color"
    if edge_conf > 1:
        return None, float(score), "none"

    s_edges = cv2.Canny(cv2.cvtColor(screen_bgr, cv2.COLOR_BGR2GRAY), 50, 150)
    t_edges = cv2.Canny(cv2.cvtColor(tpl_bgr, cv2.COLOR_BGR2GRAY), 50, 150)
    res = cv2.matchTemplate(s_edges, t_edges, cv2.TM_CCOEFF_NORMED)
    _, escore, _, loc = cv2.minMaxLoc(res)
    if escore >= edge_conf:
        return (loc[0], loc[1], w, h), float(escore), "edges"
    return None, float(max(score, escore)), "none"


def center(box):
    return box[0] + box[2] // 2, box[1] + box[3] // 2


def color_fraction(rgb, box, kind):
    """Fraction of pixels in box that are 'orange' (selected / rebirth), 'red' (confirm) or 'green' (auto ON)."""
    x, y, w, h = box
    reg = rgb[max(y, 0):y + h, max(x, 0):x + w].astype(int)
    if reg.size == 0:
        return 0.0
    r, g, b = reg[..., 0], reg[..., 1], reg[..., 2]
    if kind == "orange":
        m = (r > 200) & (g > 110) & (g < 205) & (b < 110)
    elif kind == "green":
        m = (g > 120) & (g - r > 60) & (g - b > 40)     # bright or hover-darkened green
    else:  # red
        m = (r > 180) & (g < 120) & (b < 120)
    return float(m.mean())


def dark_fraction(rgb, box):
    x, y, w, h = box
    reg = rgb[max(y, 0):y + h, max(x, 0):x + w].astype(int)
    return float((reg.max(axis=2) < 120).mean()) if reg.size else 0.0      # dark grey or navy


def find_buy_button(rgb, box):
    """Finds the green cash Buy button under a potion card.
    Returns (x, y, top_row) or None if it's sold out. Scans downward from the card and
    stops at the blue Robux button, so it can never pick the Robux button or another card's button."""
    x, y, w, h = box
    H, W = rgb.shape[:2]
    x0, x1 = max(x + w // 5, 0), min(x + w - w // 5, W)
    y0 = y + h
    y1 = min(H, y0 + max(int(h * 2.5), 160))
    if x1 - x0 < 5 or y1 - y0 < 5:
        return None
    reg = rgb[y0:y1, x0:x1].astype(np.int16)
    r, g, b = reg[..., 0], reg[..., 1], reg[..., 2]
    gf = ((g > 150) & (g - r > 60) & (g - b > 40)).mean(axis=1)
    bf = ((b > 180) & (b - r > 80) & (b - g > 30)).mean(axis=1)
    start = None
    for i in range(len(gf)):
        if gf[i] > 0.5:
            if start is None:
                start = i
            continue
        if start is not None:
            if i - start >= 6:
                return (x0 + x1) // 2, y0 + (start + i) // 2, y0 + start
            start = None
        if bf[i] > 0.5:  # reached the Robux button without passing a green one -> sold out
            return None
    return None


def find_drink_button(rgb, box):
    """Finds the purple Drink button under a 'My potions' slot. Returns (x, y) or None."""
    x, y, w, h = box
    H, W = rgb.shape[:2]
    x0, x1 = max(x + w // 5, 0), min(x + w - w // 5, W)
    y0 = y + h
    y1 = min(H, y0 + max(2 * h, 70))
    if x1 - x0 < 5 or y1 - y0 < 5:
        return None
    reg = rgb[y0:y1, x0:x1].astype(np.int16)
    r, g, b = reg[..., 0], reg[..., 1], reg[..., 2]
    pf = ((b > 200) & (r > 110) & (r - g > 35) & (b - g > 120)).mean(axis=1)
    start = None
    for i, v in enumerate(list(pf) + [0.0]):
        if v > 0.5:
            if start is None:
                start = i
        elif start is not None:
            if i - start >= 6:
                return (x0 + x1) // 2, y0 + (start + i) // 2
            start = None
    return None


def slot_sig(rgb, box):
    """Pixels of the count text ("x755") just above a 'My potions' slot template."""
    x, y, w, h = box
    return rgb[max(y - 16, 0):y, x:x + w + 12].astype(np.int16)


def card_sig(rgb, box, top):
    """Pixels of the card between the template and the buy button (the 'Stock: x / y' line)."""
    x, y, w, h = box
    ys = y + h if top - (y + h) >= 4 else y
    return rgb[ys:top, x:x + w].astype(np.int16)


def sig_changed(a, b):
    if a.shape != b.shape:
        return True
    return int((np.abs(a - b).max(axis=2) > 40).sum()) > 12


# ---------------------------------------------------------------- reading the cash (top-left HUD)
GLYPH_DIR = os.path.join(IMG_DIR, "glyphs")
AUTO_GLYPH_DIR = os.path.join(IMG_DIR, "glyphs_auto")    # characters the reader taught itself
GLYPH_H, GLYPH_W = 20, 16
SUFFIXES = ["", "K", "M", "B", "T", "Qa", "Qi", "Sx", "Sp", "Oc", "No", "Dc"]
SUFFIX_LETTERS = {ch for s in SUFFIXES for ch in s}
GLYPH_MAX_DIFF = 0.12      # a glyph closer than this to a template is that character
GLYPH_GUESS_DIFF = 0.22    # looser limit, only used when the rest of the line backs the guess up
GLYPH_MARGIN = 0.05        # ...and the runner-up character has to be at least this much worse
CASH_REF_HS = (16, 23)     # digit heights (px) the cash glyphs were taught at (side-by-side, fullscreen)
AUTO_LEARN_READS = 3       # a guessed read must come back identical this many times before it's learned
AUTO_MAX_PER_CHAR = 12


def cash_mask(rgb):
    """Pixels of the bright green cash text."""
    r, g, b = (rgb[..., i].astype(np.int16) for i in range(3))
    return (g > 150) & (g - r > 50) & (g - b > 30)


def norm_glyph(m):
    """Binary glyph -> fixed-size float image, scaled by height only (so '1' stays thin)."""
    h, w = m.shape
    nw = max(1, min(GLYPH_W, round(w * GLYPH_H / h)))
    g = cv2.resize(m.astype(np.float32), (nw, GLYPH_H), interpolation=cv2.INTER_AREA)
    out = np.zeros((GLYPH_H, GLYPH_W), np.float32)
    x0 = (GLYPH_W - nw) // 2
    out[:, x0:x0 + nw] = g
    return out


def split_glyphs(mask):
    """Find the cash line in a mask and cut it into glyphs. The cash is the left-most line of
    same-height characters (the green "+$1.55B" income popups float to the right of the panel).
    Returns (glyph boxes [(x0, x1, y0, y1)], digit height)."""
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    comps = [tuple(int(v) for v in stats[i][:4]) for i in range(1, n) if stats[i][4] >= 3]
    tall = [c for c in comps if c[3] >= 8 and c[2] <= c[3] * 1.6]
    lines, used = [], set()
    for c in sorted(tall, key=lambda c: -c[3]):
        if c in used:
            continue
        base = c[1] + c[3]
        same = sorted((d for d in tall if abs((d[1] + d[3]) - base) <= max(3, c[3] * 0.25)
                       and abs(d[3] - c[3]) <= c[3] * 0.45), key=lambda d: d[0])
        # split into runs of characters that sit next to each other
        run = []
        for d in same:
            if run and d[0] - (run[-1][0] + run[-1][2]) > c[3] * 0.8:
                if len(run) >= 2:
                    lines.append(run)
                run = []
            run.append(d)
        if len(run) >= 2:
            lines.append(run)
        used.update(same)
    if not lines:
        return [], 0
    def height(L):
        return sorted(d[3] for d in L)[len(L) // 2]
    tallest = max(height(L) for L in lines)
    line = min((L for L in lines if height(L) >= tallest * 0.7), key=lambda L: L[0][0])
    hs = sorted(d[3] for d in line)
    H = hs[len(hs) // 2]                             # median = digit height
    top = min(d[1] for d in line)
    bot = max(d[1] + d[3] for d in line)
    left, right = line[0][0], line[-1][0] + line[-1][2]
    # every small component in the line's band (adds '$', '.', letter pieces); skips background blobs
    band = [c for c in comps if c[3] <= H * 1.8 and c[2] <= H * 1.8
            and c[1] >= top - H * 0.6 and c[1] + c[3] <= bot + H * 0.6
            and left - H * 2.5 <= c[0] <= right + H * 4]
    band.sort(key=lambda c: c[0])
    merged = []                                      # pieces that overlap horizontally = one glyph
    for x, y, w, h in band:
        if merged and x <= merged[-1][1]:
            m = merged[-1]
            merged[-1] = [m[0], max(m[1], x + w), min(m[2], y), max(m[3], y + h)]
        else:
            merged.append([x, x + w, y, y + h])
    return [tuple(m) for m in merged], H


def rescale_to(rgb, H, ref):
    """Scale an image so text H px tall becomes `ref` px tall (no-op when it's already close)."""
    f = ref / H
    if abs(f - 1) < 0.06:
        return rgb
    return cv2.resize(rgb, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC if f > 1 else cv2.INTER_AREA)


def cash_lines(rgb):
    """The cash line at its own size and scaled to each height the glyphs were taught at, so one
    set of glyphs covers small windows, side-by-side and fullscreen.
    Yields (mask, glyph boxes, digit height)."""
    mask = cash_mask(rgb)
    boxes, H = split_glyphs(mask)
    if not boxes:                                   # tiny window: text too small to find, look bigger
        rgb = cv2.resize(rgb, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        mask = cash_mask(rgb)
        boxes, H = split_glyphs(mask)
        if not boxes:
            return
    yield mask, boxes, H
    for ref in sorted(CASH_REF_HS, key=lambda r: abs(r - H)):
        scaled = rescale_to(rgb, H, ref)
        if scaled is not rgb:
            m = cash_mask(scaled)
            b, h = split_glyphs(m)
            if b:
                yield m, b, h


def cash_line(rgb):
    """The best-reading variant from cash_lines: (mask, glyph boxes, digit height)."""
    best = None
    for mask, boxes, H in cash_lines(rgb):
        best = best or (mask, boxes, H)
    return best or (cash_mask(rgb), [], 0)


def glyph_code(ch):
    """File name part for a character. Windows file names ignore case, so lower-case letters
    get their own prefix ('a' -> 'lc_a', otherwise it would overwrite 'A')."""
    if ch == "$":
        return "dollar"
    if ch == ".":
        return "dot"
    return "lc_" + ch if ch.islower() else ch


def code_char(code):
    if code.startswith("lc_"):
        return code[3:]
    return {"dollar": "$", "dot": "."}.get(code, code)


def load_glyphs(folder=None):
    """{char: [normalised glyph, ...]} from images/glyphs/<code>_<n>.png (or another folder)."""
    folder = folder or GLYPH_DIR
    db = {}
    if not os.path.isdir(folder):
        return db
    for f in os.listdir(folder):
        if not f.endswith(".png"):
            continue
        ch = code_char(f.rsplit("_", 1)[0])
        im = cv2.imread(os.path.join(folder, f), cv2.IMREAD_GRAYSCALE)
        if im is not None and im.shape == (GLYPH_H, GLYPH_W):
            db.setdefault(ch, []).append(im.astype(np.float32) / 255)
    return db


def save_glyph(folder, ch, g, limit=16):
    """Write one normalised glyph as <code>_<n>.png. False when that character is already full."""
    os.makedirs(folder, exist_ok=True)
    code = glyph_code(ch)
    taken = {f for f in os.listdir(folder) if f.rsplit("_", 1)[0] == code}
    if len(taken) >= limit:
        return False
    n = 0
    while f"{code}_{n}.png" in taken:
        n += 1
    cv2.imwrite(os.path.join(folder, f"{code}_{n}.png"), (g * 255).astype(np.uint8))
    return True


_BANKS = []        # [(db, chars, stacked refs)] - recent glyph dicts as one array each


def _bank(db):
    for d, chars, arr in _BANKS:
        if d is db and len(chars) == sum(len(v) for v in db.values()):
            return chars, arr
    chars = [ch for ch, refs in db.items() for _ in refs]
    arr = np.stack([r for refs in db.values() for r in refs]) if chars else np.zeros((0, GLYPH_H, GLYPH_W), np.float32)
    _BANKS[:] = [b for b in _BANKS if b[0] is not db][-7:] + [(db, chars, arr)]
    return chars, arr


def _shifts(g):
    """g nudged by up to 1 px each way: a glyph cut one pixel off still matches."""
    p = np.pad(g, 1)
    return np.stack([p[1 + dy:1 + dy + GLYPH_H, 1 + dx:1 + dx + GLYPH_W]
                     for dy in (-1, 0, 1) for dx in (-1, 0, 1)])


def rank(g, db, only=None):
    """[(distance, char)] best first, one entry per character."""
    chars, arr = _bank(db)
    if not chars:
        return []
    d = np.abs(_shifts(g)[:, None] - arr[None]).mean(axis=(2, 3)).min(axis=0)
    best = {}
    for ch, v in zip(chars, d.tolist()):
        if (only is None or ch in only) and v < best.get(ch, 9.0):
            best[ch] = v
    return sorted((v, ch) for ch, v in best.items())


def classify(g, db, only=None, limit=GLYPH_MAX_DIFF, margin=0.0):
    """Best character for glyph g, or None if nothing is within `limit` (or the runner-up is
    closer than `margin` behind). Returns (char, distance)."""
    r = rank(g, db, only)
    if not r:
        return None, 9.0
    d, ch = r[0]
    if d > limit or (margin and len(r) > 1 and r[1][0] - d < margin):
        return None, d
    return ch, d


def _merge_db(*dbs):
    out = {}
    for db in dbs:
        for ch, refs in db.items():
            out.setdefault(ch, []).extend(refs)
    return out


def read_cash_glyphs(rgb, db):
    """Cut the cash line into glyphs and classify them, trying it at every size cash_lines offers
    and keeping the cleanest read. Returns (entries, H); each entry is
    {"ch": char or None, "d": distance, "g": normalised glyph or None for '.', "box": ...}."""
    best, best_score, best_H = [], None, 0
    for mask, boxes, H in cash_lines(rgb):
        ents = _classify_line(mask, boxes, H, db)
        text = "".join(e["ch"] or "?" for e in ents)
        ds = [e["d"] for e in ents if e["g"] is not None]
        score = (parse_cash(text) is None, text.count("?"), sum(ds) / max(len(ds), 1))
        if best_score is None or score < best_score:
            best, best_score, best_H = ents, score, H
        if score[0] is False and score[2] < 0.06:   # clean read: no need to try other sizes
            break
    return best, best_H


def _classify_line(mask, boxes, H, db):
    ents = []
    for x0, x1, y0, y1 in boxes:
        if y1 - y0 <= H * 0.4 and (x1 - x0) <= H * 0.5:
            ents.append({"ch": ".", "d": 0.0, "g": None, "box": (x0, x1, y0, y1)})
            continue
        g = norm_glyph(mask[y0:y1, x0:x1])
        ch, d = classify(g, db)
        ents.append({"ch": ch, "d": d, "g": g, "box": (x0, x1, y0, y1)})
    # the '$' is always the character right before the first digit: if it didn't match (it
    # varies most between sizes), take it from its position instead
    if not any(e["ch"] == "$" for e in ents):
        k = next((k for k, e in enumerate(ents) if e["ch"] is not None and e["ch"].isdigit()), None)
        p = ents[k - 1]["box"] if k else None
        # it's the tall, narrow one ('$' pokes out above and below the digits)
        if k and ents[k - 1]["ch"] is None and ents[k - 1]["g"] is not None \
                and p[3] - p[2] >= H * 1.06 and p[1] - p[0] <= H * 0.8 \
                and ents[k]["box"][0] - p[1] <= H * 0.8 \
                and not any(e["ch"] is None and e["g"] is not None for e in ents[:k - 1]
                            if e["box"][3] - e["box"][2] >= H * 0.85 and e["box"][1] - e["box"][0] <= H * 1.2):
            ents[k - 1]["ch"] = "$"
    # a dot too small to survive (tiny windows) still leaves a gap: put it back, so "$8.17T"
    # never reads as "$817T"
    gaps = [ents[k + 1]["box"][0] - ents[k]["box"][1] for k in range(len(ents) - 1)
            if ents[k]["g"] is not None and ents[k + 1]["g"] is not None]
    if gaps and not any(e["ch"] == "." for e in ents):
        normal = sorted(gaps)[len(gaps) // 2]
        for k in range(len(ents) - 1):
            a, b = ents[k], ents[k + 1]
            if a["g"] is not None and b["g"] is not None and (a["ch"] or "").isdigit() \
                    and (b["ch"] or "?") in "0123456789?" \
                    and b["box"][0] - a["box"][1] >= max(normal + H * 0.22, H * 0.3):
                x = a["box"][1]
                ents.insert(k + 1, {"ch": ".", "d": 0.0, "g": None, "box": (x, x, a["box"][3], a["box"][3])})
                break
    # keep only the run that starts at the first '$' (floating "+$182M" popups sit further right)
    i = next((k for k, e in enumerate(ents) if e["ch"] == "$"), None)
    if i is not None:
        j = i + 1
        while j < len(ents) and ents[j]["box"][0] - ents[j - 1]["box"][1] <= H * 0.8:
            j += 1
        ents = ents[i:j]
        # the game shows 3 digits ("$20.3T", "$8.66T", "$512B"), so whatever follows the 3rd digit
        # is the suffix: read it as a letter (a 'T' can look a lot like a '4'). Exception: right
        # as it reaches a new power of ten it briefly shows 4 ("$10.00T") - a 4th digit is kept
        # only if it really is a digit AND a clear suffix letter comes straight after it.
        digits = 0
        for k in range(1, len(ents)):
            e = ents[k]
            if digits == 3 and e["ch"] != "." and _fourth_digit(ents, k, H, db):
                digits += 1
                continue
            if digits >= 3 and e["ch"] != ".":
                for e2 in ents[k:]:
                    if e2["g"] is not None:
                        e2["ch"], e2["d"] = classify(e2["g"], db, SUFFIX_LETTERS)
                ents = ents[:k + 2]                  # a suffix is at most 2 letters
                break
            if e["ch"] is not None and e["ch"].isdigit():
                digits += 1
    return ents


def _fourth_digit(ents, k, H, db):
    """Is ents[k] a 4th digit (as in "$10.00T") rather than the start of the suffix?"""
    e = ents[k]
    if not (e["ch"] or "").isdigit() or e["d"] > GLYPH_GUESS_DIFF or k + 1 >= len(ents):
        return False
    nxt = ents[k + 1]
    if nxt["g"] is None or nxt["box"][0] - e["box"][1] > H * 0.8:
        return False
    as_letter = classify(e["g"], db, SUFFIX_LETTERS)[1]
    if e["d"] + GLYPH_MARGIN > as_letter:                 # looks about as much like a letter ('4' vs 'T')
        return False
    ch, d = classify(nxt["g"], db, SUFFIX_LETTERS, GLYPH_GUESS_DIFF)
    if ch is None:
        return False
    if (nxt["ch"] or "").isdigit() and nxt["d"] + GLYPH_MARGIN < d:   # next one is clearly a digit too
        return False
    return True


def read_text(rgb, db):
    """Read the cash line in an RGB image. Returns (text, glyph boxes, H); unknown glyphs are '?'."""
    ents, H = read_cash_glyphs(rgb, db)
    return "".join(e["ch"] or "?" for e in ents), [e["box"] for e in ents], H


def parse_cash(text):
    """'$1.25T' -> 1.25e12. Ignores anything before the first '$'. None if it doesn't parse."""
    if "$" not in text:
        return None
    s = text[text.index("$") + 1:]
    num = ""
    while s and (s[0].isdigit() or s[0] == "."):
        num, s = num + s[0], s[1:]
    if not num or num.count(".") > 1 or num == "." or "?" in s[:2]:
        return None
    suf = ""
    for cand in sorted(SUFFIXES, key=len, reverse=True):
        if cand and s.startswith(cand):
            suf = cand
            break
    if not suf and (s[:1].isalpha() or "." in num):    # decimals only ever come with a suffix
        return None
    return float(num) * 1000 ** SUFFIXES.index(suf)


def fmt_cash(v):
    if v is None:
        return "?"
    i = 0
    while abs(v) >= 1000 and i < len(SUFFIXES) - 1:
        v, i = v / 1000, i + 1
    s = f"{v:.2f}".rstrip("0").rstrip(".") if v < 100 else f"{v:.0f}"
    return f"${s}{SUFFIXES[i]}"


def parse_amount(s):
    """User input like '500b', '1.2T', '57.8 B' -> number. None if it doesn't parse."""
    s = s.strip().replace(",", "").replace("$", "").replace(" ", "")
    if not s:
        return None
    i = len(s)
    while i and s[i - 1].isalpha():
        i -= 1
    num, suf = s[:i], s[i:].lower()
    sufs = {x.lower(): n for n, x in enumerate(SUFFIXES)}
    try:
        return float(num) * 1000 ** sufs[suf]
    except (ValueError, KeyError):
        return None


class CashReader:
    """Reads the cash and keeps itself working without anyone typing labels in.

    * Any window size: each read is also tried scaled to the sizes the glyphs were taught at.
    * Self-teaching: when a character doesn't match well enough (new window size, new
      suffix like 'Qa' once the cash reaches quadrillions), it works out what the character must
      be from the rest of the line - the digits it can read, the "at most 3 digits, then a
      suffix" format, and the last cash it read for that window. Only when that guess comes back
      identical AUTO_LEARN_READS times in a row is it used and saved to images/glyphs_auto, and a
      character is never saved if it already looks like a *different* character (that's how the
      old mislabelled templates broke trillions). Delete images/glyphs_auto to forget it all.
    """

    def __init__(self, folder=AUTO_GLYPH_DIR):
        self.folder = folder
        self.lock = threading.Lock()
        self.auto = load_glyphs(folder)
        self.last = {}          # key -> (value, time) of the last sure read
        self.pending = {}       # key -> (guessed text, times seen in a row)
        self.learned = 0

    def read(self, rgb, db, key="W1"):
        """Cash in a window's HUD crop -> (value or None, text it saw)."""
        with self.lock:
            full = self._db = _merge_db(db, self.auto)
            ents, H = read_cash_glyphs(rgb, full)
            text = "".join(e["ch"] or "?" for e in ents)
            v = parse_cash(text)
            if v is not None:
                self.pending.pop(key, None)
                self.last[key] = (v, time.time())
                return v, text
            guess = self._guess(ents, full, key) or self._guess_digit(ents, key)
            if guess is None:
                self.pending.pop(key, None)
                return None, text
            gtext, gv, fixes = guess
            seen = self.pending.get(key)
            n = seen[1] + 1 if seen and seen[0] == gtext else 1
            self.pending[key] = (gtext, n)
            if n < AUTO_LEARN_READS:
                return None, text
            self.pending.pop(key, None)
            for g, ch in fixes:
                self._learn(g, ch, full)
            self.last[key] = (gv, time.time())
            return gv, gtext

    def _guess(self, ents, db, key):
        """Work out the unreadable characters from the rest of the line.
        Returns (text, value, [(glyph, char) to learn]) or None."""
        if len(ents) < 3 or ents[0]["ch"] != "$":
            return None
        chars = [e["ch"] for e in ents]
        fixes, fixed = [], []
        # 1) number part: '?' -> the closest digit, if it's clearly closer than any other digit
        k, digits = 1, 0
        while k < len(ents) and digits < 3:
            e = ents[k]
            if chars[k] == "." or (chars[k] or "").isdigit():
                digits += chars[k] != "."
                k += 1
                continue
            if chars[k] is not None:                 # a letter: the suffix starts here
                break
            ch, _ = classify(e["g"], db, None, GLYPH_GUESS_DIFF, GLYPH_MARGIN)
            if ch is None or not ch.isdigit():       # not clearly a digit: must be the suffix
                break
            chars[k] = ch
            fixes.append((e["g"], ch))
            fixed.append(k)
            digits += 1
            k += 1
        num = "".join(chars[1:k])
        if not num or num.count(".") > 1 or num.startswith(".") or num.endswith("."):
            return None
        tail = ents[k:k + 2]
        tchars = chars[k:k + 2]
        # 2) suffix: whichever suffix fits the letters it can read and the last known cash
        if not tail or all(c is not None for c in tchars):
            if any(c is None for c in tchars):
                return None
            text = "$" + num + "".join(tchars)
            v = parse_cash(text)
            if v is None or not fixes or not self._digits_fit(chars[:k] + tchars, fixed, key):
                return None
            return text, v, fixes
        cands = []
        for idx, s in enumerate(SUFFIXES):
            if not s or len(s) > len(tail):
                continue
            ok = True
            for pos, letter in enumerate(s):
                c = tchars[pos]
                if c is not None and c != letter:
                    ok = False
                    break
                if c is None:
                    # a letter it already knows would have matched - unless it's only a near miss
                    near, _ = classify(tail[pos]["g"], db, {letter}, GLYPH_GUESS_DIFF)
                    if letter in db and near is None:
                        ok = False
                        break
            if ok and len(s) == len(tail):
                cands.append((idx, s))
        if not cands:
            return None
        base = float(num)
        last = self._last(key)
        if last:
            idx, s = min(cands, key=lambda c: abs(np.log10(max(base * 1000 ** c[0], 1e-9) / last)))
            if abs(np.log10(base * 1000 ** idx / last)) > 1.5:     # nowhere near the last cash
                return None
        else:
            known = [i for i, s in enumerate(SUFFIXES) if s and all(ch in db for ch in s)]
            top = max(known, default=0)
            above = [c for c in cands if c[0] > top]   # cash only grows: a new suffix is a bigger one
            if not above:
                return None
            idx, s = min(above)
        if fixed and not self._digits_fit(chars[:k] + list(s), fixed, key):
            return None
        for pos, letter in enumerate(s):
            if tchars[pos] is None:
                fixes.append((tail[pos]["g"], letter))
        text = "$" + num + s
        return text, base * 1000 ** idx, fixes

    def _digits_fit(self, chars, fixed, key):
        """Guessed digits are only trusted when each one is also the digit that keeps the cash
        closest to the last sure read (and clearly so): a shape guess alone can turn an 8 into a 9."""
        last = self._last(key)
        if not last:
            return False
        lastpos = max((i for i, c in enumerate(chars) if c is not None and c.isdigit()), default=-1)
        for k in fixed:
            if k == lastpos:
                # the last digit ticks up as cash comes in, so history can't pin it down: the
                # shape picked it, history only has to agree it's in the right ballpark
                v = parse_cash("".join(c or "?" for c in chars))
                if v is None or v <= 0 or abs(np.log(v / last)) > 0.05:
                    return False
                continue
            tries = []
            for d in "0123456789":
                v = parse_cash("".join(chars[:k]) + d + "".join(c or "?" for c in chars[k + 1:]))
                if v is not None and v > 0:
                    tries.append((abs(np.log(v / last)), d))
            tries.sort()
            if not tries or tries[0][1] != chars[k] or tries[0][0] > 0.05 \
                    or (len(tries) > 1 and tries[1][0] < tries[0][0] * 2 + 0.005):
                return False
        return True

    def _guess_digit(self, ents, key):
        """One digit it has never seen: the only digit that keeps the cash close to what it read
        a moment ago ("$8.16T" then "$?.17T" -> 8). Needs a recent sure read."""
        last = self._last(key)
        chars = [e["ch"] for e in ents]
        unknown = [k for k, e in enumerate(ents) if e["ch"] is None and e["g"] is not None]
        if not last or len(unknown) != 1 or len(ents) < 3 or chars[0] != "$":
            return None
        k = unknown[0]
        after = chars[k + 1:]
        if not any(c is not None and c.isdigit() for c in after):
            return None                     # the last digit keeps changing: history can't tell it
        tries = []
        for d in "0123456789":
            text = "".join(chars[:k]) + d + "".join(c or "?" for c in chars[k + 1:])
            v = parse_cash(text)
            if v is not None and v > 0:
                tries.append((abs(np.log(v / last)), d, text, v))
        tries.sort()
        if not tries or tries[0][0] > 0.05 or (len(tries) > 1 and tries[1][0] < tries[0][0] * 2 + 0.005):
            return None
        _, d, text, v = tries[0]
        shape = rank(ents[k]["g"], self._db, set("0123456789"))
        mine = next((x for x, c in shape if c == d), None)
        if shape and shape[0][1] != d and (mine is None or shape[0][0] + 0.02 < mine):
            return None                     # the shape clearly says another digit
        return text, v, [(ents[k]["g"], d)]

    def _last(self, key):
        v = self.last.get(key)
        return v[0] if v and v[0] > 0 and time.time() - v[1] < 900 else None

    def _plausible(self, key, v):
        last = self._last(key)
        return last is None or v <= 0 or abs(np.log10(v / last)) <= 1.5

    def _learn(self, g, ch, db):
        if g is None:
            return
        other = [r for r in rank(g, db) if r[1] != ch]
        if other and other[0][0] <= GLYPH_MAX_DIFF * 0.75:   # looks like another character: refuse
            return
        if save_glyph(self.folder, ch, g, AUTO_MAX_PER_CHAR):
            self.auto.setdefault(ch, []).append(g)
            self.learned += 1


CASH = CashReader()


def read_cash(rgb, db, key="W1"):
    """Cash in a window's HUD crop -> (value or None, text it saw). Teaches itself (see CashReader)."""
    return CASH.read(rgb, db, key)


def teach_glyphs(rgb, label):
    """Save the glyphs of the cash line in `rgb`, labelled with `label` (e.g. '$1.05T').
    Returns (ok, message)."""
    mask, boxes, H = cash_line(rgb)
    if not boxes:
        return False, "couldn't find the cash on screen - try again"
    label = label.strip().replace(" ", "")
    if not label.startswith("$"):
        label = "$" + label
    # the money icon sits left of '$' (short and wide) and "+$92.6M" income popups float to the
    # right: start at the first full-height glyph and stop at the first big gap
    start = next((i for i, (x0, x1, y0, y1) in enumerate(boxes)
                  if y1 - y0 >= H * 0.85 and x1 - x0 <= H * 1.2), 0)
    end = start + 1
    while end < len(boxes) and boxes[end][0] - boxes[end - 1][1] <= H * 0.8:
        end += 1
    boxes = boxes[start:end]
    if len(boxes) != len(label):
        return False, f"found {len(boxes)} characters but '{label}' has {len(label)} - try again"
    saved = 0
    for (x0, x1, y0, y1), ch in zip(boxes, label):
        if ch != "." and save_glyph(GLYPH_DIR, ch, norm_glyph(mask[y0:y1, x0:x1])):
            saved += 1
    return True, f"learned {saved} characters from {label}"


def cash_roi(w, h):
    """Where the cash sits in a Roblox window: the top-left HUD panel."""
    return 0, 0, max(1, int(w * 0.32)), max(1, int(h * 0.2))


# ---------------------------------------------------------------- reading the rebirth count (Progress header)
REBIRTH_GLYPH_DIR = os.path.join(IMG_DIR, "glyphs_rebirth")
REBIRTH_REF_H = 14         # digit height (px) the rebirth glyphs are stored at


def rebirth_mask(rgb):
    """Pixels of the yellow-orange '★ Rebirth 8460 • luck x2116' header text."""
    r, g, b = (rgb[..., i].astype(np.int16) for i in range(3))
    return (r > 160) & (g > 90) & (b < 160) & (r - b > 70)


def rebirth_roi(w, h):
    """Where the Progress panel's header sits in a Roblox window (skips the HUD on the left)."""
    return int(w * 0.2), int(h * 0.25), int(w * 0.8), int(h * 0.5)


def header_words(mask):
    """Cut the biggest line of text in the mask into words of glyph boxes. Returns (words, H)."""
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    comps = [tuple(int(v) for v in stats[i][:4]) for i in range(1, n) if stats[i][4] >= 3]
    tall = [c for c in comps if c[3] >= 8 and c[2] <= c[3] * 1.6]
    best = None
    for c in tall:
        base = c[1] + c[3]
        line = [d for d in tall if abs((d[1] + d[3]) - base) <= max(3, c[3] * 0.2)
                and abs(d[3] - c[3]) <= c[3] * 0.35]
        if best is None or len(line) > len(best):
            best = line
    if not best or len(best) < 3:
        return [], 0
    hs = sorted(d[3] for d in best)
    H = hs[len(hs) // 2]
    top, bot = min(d[1] for d in best), max(d[1] + d[3] for d in best)
    left, right = min(d[0] for d in best), max(d[0] + d[2] for d in best)
    band = sorted((c for c in comps if c[3] <= H * 1.5 and c[2] <= H * 1.5
                   and c[1] >= top - H * 0.5 and c[1] + c[3] <= bot + H * 0.5
                   and left - H * 3 <= c[0] <= right + H * 3), key=lambda c: c[0])
    merged = []
    for x, y, w, h in band:
        if merged and x <= merged[-1][1]:
            m = merged[-1]
            merged[-1] = [m[0], max(m[1], x + w), min(m[2], y), max(m[3], y + h)]
        else:
            merged.append([x, x + w, y, y + h])
    words = []
    for m in merged:
        if words and m[0] - words[-1][-1][1] <= H * 0.45:
            words[-1].append(tuple(m))
        else:
            words.append([tuple(m)])
    return words, H


def rebirth_words(rgb):
    """header_words at any window size: scales the image so the text is REBIRTH_REF_H px tall."""
    mask = rebirth_mask(rgb)
    words, H = header_words(mask)
    if not words:
        rgb = cv2.resize(rgb, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        mask = rebirth_mask(rgb)
        words, H = header_words(mask)
        if not words:
            return mask, [], 0
    scaled = rescale_to(rgb, H, REBIRTH_REF_H)
    if scaled is not rgb:
        mask = rebirth_mask(scaled)
        words, H = header_words(mask)
    return mask, words, H


def read_rebirth(rgb, db):
    """The rebirth count from the Progress header ('★ Rebirth 8460 • luck x2116' -> 8460), or None.
    It's the first word made only of known digits ('Rebirth' and 'x2116' contain letters)."""
    if not db:
        return None
    mask, words, H = rebirth_words(rgb)
    for word in words:
        out = ""
        for x0, x1, y0, y1 in word:
            if y1 - y0 <= H * 0.4:
                out += "."
                continue
            ch, _ = classify(norm_glyph(mask[y0:y1, x0:x1]), db)
            if ch is None or not ch.isdigit():
                out = None
                break
            out += ch
        if out and out.isdigit():
            return int(out)
    return None


def teach_rebirth_glyphs(rgb, word_labels):
    """Save digit glyphs from header words. word_labels: {word index: '8460'} ('.' is skipped)."""
    mask, words, H = rebirth_words(rgb)
    os.makedirs(REBIRTH_GLYPH_DIR, exist_ok=True)
    saved = 0
    for i, label in word_labels.items():
        boxes = words[i]
        if len(boxes) != len(label):
            return False, f"word {i} has {len(boxes)} characters, '{label}' has {len(label)}"
        for (x0, x1, y0, y1), ch in zip(boxes, label):
            if not ch.isdigit():
                continue
            n = len([f for f in os.listdir(REBIRTH_GLYPH_DIR) if f.startswith(ch + "_")])
            if n >= 16:
                continue
            cv2.imwrite(os.path.join(REBIRTH_GLYPH_DIR, f"{ch}_{n}.png"),
                        (norm_glyph(mask[y0:y1, x0:x1]) * 255).astype(np.uint8))
            saved += 1
    return True, f"learned {saved} digits"


def make_grabber():
    """Fast screen grabber returning a BGR array. Must be created in the thread that uses it."""
    try:
        import mss
        sct = mss.mss()
        mon = sct.monitors[1]  # primary monitor, same as pyautogui

        def grab(region=None):
            area = mon if region is None else \
                {"left": region[0], "top": region[1], "width": region[2], "height": region[3]}
            return cv2.cvtColor(np.asarray(sct.grab(area)), cv2.COLOR_BGRA2BGR)
        return grab, "mss"
    except Exception:
        def grab(region=None):
            return cv2.cvtColor(np.array(pyautogui.screenshot(region=region)), cv2.COLOR_RGB2BGR)
        return grab, "pyautogui (pip install mss for faster screenshots)"


MAX_COVERED = 0.5        # a Roblox window more than half hidden behind other windows is ignored
_EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM) if IS_WIN else None


def _window_title(hwnd):
    n = _user32.GetWindowTextLengthW(hwnd)
    if not n:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    _user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _frame_rect(hwnd):
    """The window's visible frame (without the invisible resize shadow Windows adds around it)."""
    r = wintypes.RECT()
    try:
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r)) == 0:
            return r.left, r.top, r.right, r.bottom      # DWMWA_EXTENDED_FRAME_BOUNDS
    except Exception:
        pass
    _user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def _on_screen(hwnd):
    """Shown, not minimised and not cloaked (cloaked = on another virtual desktop, or a hidden
    Windows shell/store window)."""
    if not _user32.IsWindowVisible(hwnd) or _user32.IsIconic(hwnd):
        return False
    v = ctypes.c_int(0)
    try:
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(v), 4) == 0 and v.value:
            return False                                 # DWMWA_CLOAKED
    except Exception:
        pass
    return True


def roblox_windows(with_hidden=False):
    """[(hwnd, (x, y, w, h) of its client area on screen)] for every Roblox window you can actually
    see, left to right. A Roblox window that is minimised, on another virtual desktop, off the main
    monitor, or mostly covered by other windows (e.g. a third Roblox maximised behind two
    side-by-side ones) is skipped - reading or clicking it would really hit whatever is on top.
    The macro's own windows don't count as covering. with_hidden=True also returns the skipped
    ones as a second list of (hwnd, rect, why)."""
    if not IS_WIN:
        return ([], []) if with_hidden else []
    order = []                                           # every top-level window, front to back
    _user32.EnumWindows(_EnumProc(lambda h, _lp: order.append(h) or True), 0)
    me = os.getpid()
    above = []                                           # frames of the windows in front so far
    found, hidden = [], []
    for hwnd in order:
        if not _on_screen(hwnd):
            continue
        if _window_title(hwnd) == "Roblox":
            r = client_rect(hwnd)
            if not r or r[2] < 200 or r[3] < 200:
                hidden.append((hwnd, r, "off the main monitor or too small"))
            else:
                cov = _covered(r, above)
                if cov > MAX_COVERED:
                    hidden.append((hwnd, r, f"{cov:.0%} covered by other windows"))
                else:
                    found.append((hwnd, r))
        pid = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        ex = _user32.GetWindowLongW(hwnd, -20)           # GWL_EXSTYLE
        if pid.value == me or ex & 0x20:                 # ours, or click-through overlay (WS_EX_TRANSPARENT)
            continue
        l, t, rr, b = _frame_rect(hwnd)
        if rr - l > 0 and b - t > 0:
            above.append((l, t, rr, b))
    found.sort(key=lambda w: (w[1][0], w[1][1]))
    return (found, hidden) if with_hidden else found


def skipped_roblox_note():
    """'' or a line saying which Roblox windows are being ignored and why."""
    if not IS_WIN:
        return ""
    _, hidden = roblox_windows(with_hidden=True)
    if not hidden:
        return ""
    whys = sorted({why for _, _, why in hidden})
    return (f"Ignoring {len(hidden)} hidden Roblox window{'s' if len(hidden) > 1 else ''} ({'; '.join(whys)}). "
            "Bring a window to the front if you want it used.")


if IS_WIN:
    # own copies, so setting argument types here can't change how the rest of the file calls them
    _u32, _g32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    _VP = ctypes.c_void_p
    for _fn, _res, _args in (
            (_u32.GetDC, _VP, [_VP]), (_u32.ReleaseDC, ctypes.c_int, [_VP, _VP]),
            (_u32.PrintWindow, wintypes.BOOL, [_VP, _VP, wintypes.UINT]),
            (_g32.CreateCompatibleDC, _VP, [_VP]), (_g32.CreateCompatibleBitmap, _VP, [_VP, ctypes.c_int, ctypes.c_int]),
            (_g32.SelectObject, _VP, [_VP, _VP]), (_g32.DeleteObject, wintypes.BOOL, [_VP]),
            (_g32.DeleteDC, wintypes.BOOL, [_VP]),
            (_g32.GetDIBits, ctypes.c_int, [_VP, _VP, wintypes.UINT, wintypes.UINT, _VP, _VP, wintypes.UINT])):
        _fn.restype, _fn.argtypes = _res, _args


def window_snapshot(hwnd):
    """BGR picture of a window's client area even when it's behind other windows (None if it's
    minimised or can't be captured)."""
    if not IS_WIN or _user32.IsIconic(hwnd):
        return None
    rc = wintypes.RECT()
    if not _user32.GetClientRect(hwnd, ctypes.byref(rc)) or rc.right < 50 or rc.bottom < 50:
        return None
    w, h = rc.right, rc.bottom
    hdc = _u32.GetDC(hwnd)
    mdc = _g32.CreateCompatibleDC(hdc)
    bmp = _g32.CreateCompatibleBitmap(hdc, w, h)
    try:
        _g32.SelectObject(mdc, bmp)
        if not _u32.PrintWindow(hwnd, mdc, 1 | 2):         # PW_CLIENTONLY | PW_RENDERFULLCONTENT
            return None

        class BIH(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("w", ctypes.c_long), ("h", ctypes.c_long),
                        ("planes", wintypes.WORD), ("bits", wintypes.WORD), ("comp", wintypes.DWORD),
                        ("img", wintypes.DWORD), ("xp", ctypes.c_long), ("yp", ctypes.c_long),
                        ("used", wintypes.DWORD), ("imp", wintypes.DWORD)]
        bi = BIH(ctypes.sizeof(BIH), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = np.empty((h, w, 4), np.uint8)
        if not _g32.GetDIBits(mdc, bmp, 0, h, buf.ctypes.data, ctypes.byref(bi), 0):
            return None
        return np.ascontiguousarray(buf[:, :, :3])
    finally:
        _g32.DeleteObject(bmp)
        _g32.DeleteDC(mdc)
        _u32.ReleaseDC(hwnd, hdc)


def work_area():
    """(x, y, w, h) of the main monitor without the taskbar."""
    r = wintypes.RECT()
    if IS_WIN and _user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0):    # SPI_GETWORKAREA
        return r.left, r.top, r.right - r.left, r.bottom - r.top
    return 0, 0, _user32.GetSystemMetrics(0), _user32.GetSystemMetrics(1)


def roblox_clients(db=None):
    """Every Roblox window, wherever it is, for the window picker: list of dicts with hwnd,
    where it is ('visible', 'covered', 'minimised', 'other monitor', 'other desktop'), its size,
    the cash it shows (if it's Limited RNG) and a small preview. Left to right, main monitor first."""
    if not IS_WIN:
        return []
    order = []
    _user32.EnumWindows(_EnumProc(lambda h, _lp: order.append(h) or True), 0)
    vis, hidden = roblox_windows(with_hidden=True)
    hidden_why = {h: why for h, _, why in hidden}
    visible = {h for h, _ in vis}
    sw, sh = _user32.GetSystemMetrics(0), _user32.GetSystemMetrics(1)
    out = []
    for hwnd in order:
        if not _user32.IsWindowVisible(hwnd) or _window_title(hwnd) != "Roblox":
            continue
        l, t, r, b = _frame_rect(hwnd)
        v = ctypes.c_int(0)
        try:
            ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(v), 4)
        except Exception:
            pass
        if _user32.IsIconic(hwnd):
            where = "minimised"
        elif v.value:
            where = "other desktop"
        elif hwnd in visible:
            where = "visible"
        elif l >= sw or r <= 0 or t >= sh or b <= 0 or "off the main" in hidden_why.get(hwnd, ""):
            where = "other monitor"
        else:
            where = "covered"
        snap = None if where in ("minimised", "other desktop") else window_snapshot(hwnd)
        cash = small = None
        if snap is not None:
            hh, ww = snap.shape[:2]
            x0, y0, x1, y1 = cash_roi(ww, hh)
            try:
                cash = parse_cash(read_text(np.ascontiguousarray(snap[y0:y1, x0:x1, ::-1]),
                                            db if db is not None else load_glyphs())[0])
            except Exception:  # noqa - a preview, never worth failing over
                cash = None
            small = cv2.resize(snap, (240, max(int(240 * hh / ww), 1)), interpolation=cv2.INTER_AREA)
        out.append({"hwnd": int(hwnd), "where": where, "size": (r - l, b - t), "pos": (l, t),
                    "cash": cash, "small": small})
    out.sort(key=lambda c: (c["where"] == "other monitor", c["pos"][0], c["pos"][1]))
    return out


def arrange_roblox(hwnds, log=print):
    """Lay the given Roblox windows out on the main monitor, left to right in that order:
    one fills the screen (maximised), 2-3 share it in equal columns. Brings them to the front.
    Returns the client rects they ended up with."""
    hwnds = [h for h in hwnds if _user32.IsWindow(h)][:3]
    if not hwnds:
        return []
    ax, ay, aw, ah = work_area()
    n = len(hwnds)
    for i, hwnd in enumerate(hwnds):
        if _user32.IsIconic(hwnd) or _user32.IsZoomed(hwnd):
            _user32.ShowWindow(hwnd, 9)                          # SW_RESTORE
            time.sleep(0.25)
        x0, x1 = ax + aw * i // n, ax + aw * (i + 1) // n
        wr = wintypes.RECT()
        _user32.GetWindowRect(hwnd, ctypes.byref(wr))
        fl, ft, fr, fb = _frame_rect(hwnd)                       # the invisible border around the frame
        ml, mt, mr, mb = fl - wr.left, ft - wr.top, wr.right - fr, wr.bottom - fb
        if n == 1:                                               # onto the main monitor, then maximise
            _user32.SetWindowPos(hwnd, 0, ax - ml, ay - mt, min(aw, 1280) + ml + mr, min(ah, 800) + mt + mb,
                                 0x0004 | 0x0010)                # SWP_NOZORDER | SWP_NOACTIVATE
            time.sleep(0.1)
            _user32.ShowWindow(hwnd, 3)                          # SW_MAXIMIZE
        else:
            _user32.SetWindowPos(hwnd, 0, x0 - ml, ay - mt, (x1 - x0) + ml + mr, ah + mt + mb,
                                 0x0004 | 0x0010)
    time.sleep(0.3)
    for hwnd in hwnds:                                           # bring to the front without stealing focus
        _user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)   # TOPMOST
        _user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)   # NOTOPMOST
    rects = [client_rect(h) for h in hwnds]
    log("Arranged " + ", ".join(f"W{i + 1} {r[2]}x{r[3]}" if r else f"W{i + 1} ?" for i, r in enumerate(rects)))
    return rects


def _covered(rect, above, step=8):
    """Fraction of rect (x, y, w, h) hidden under the given (l, t, r, b) frames."""
    x, y, w, h = rect
    if not above:
        return 0.0
    gw, gh = max(w // step, 1), max(h // step, 1)
    mask = np.zeros((gh, gw), bool)
    for l, t, r, b in above:
        c0, c1 = max((l - x) // step, 0), min(-(-(r - x) // step), gw)
        r0, r1 = max((t - y) // step, 0), min(-(-(b - y) // step), gh)
        if c0 < c1 and r0 < r1:
            mask[r0:r1, c0:c1] = True
    return float(mask.mean())


def focused_roblox(wins):
    """The Roblox window in front, else the biggest one. [] if there are none."""
    if not wins:
        return []
    fg = _user32.GetForegroundWindow() if IS_WIN else None
    for w in wins:
        if w[0] == fg:
            return [w]
    return [max(wins, key=lambda w: w[1][2] * w[1][3])]


def fit_windows(wins, ref_w, ref_h, log):
    """Resize every Roblox window whose client area isn't ref_w x ref_h, so the pictures match
    (the game scales its menus with the window). Tries to keep the window where it is without
    overlapping the others. Returns True if anything was resized."""
    sw, sh = _user32.GetSystemMetrics(0), _user32.GetSystemMetrics(1)
    if len(wins) > 1 and ref_w * len(wins) > sw + 20:
        log(f"  [!] not resizing: {len(wins)} windows of {ref_w}x{ref_h} don't fit side by side on a {sw}px "
            "screen. Your side-by-side pictures look like they came from a full-screen window - "
            "re-capture them in a half-screen window, or switch to 'One Roblox'.")
        return False
    rects = {h: r for h, r in wins}
    changed = False

    def overlaps(a, b):
        return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]

    for i, (hwnd, (x, y, w, h)) in enumerate(wins):
        if abs(w - ref_w) <= 2 and abs(h - ref_h) <= 2:
            continue
        others = [r for hh, r in rects.items() if hh != hwnd]
        ny = min(y, max(sh - ref_h, 0))
        target = None
        for nx in (x, x + w - ref_w, 0, sw - ref_w):          # keep left edge, keep right edge, screen edges
            nx = min(max(nx, 0), max(sw - ref_w, 0))
            cand = (nx, ny, ref_w, ref_h)
            if not any(overlaps(cand, o) for o in others):
                target = cand
                break
        if target is None:
            target = (min(max(x, 0), max(sw - ref_w, 0)), ny, ref_w, ref_h)
        if _user32.IsZoomed(hwnd):
            _user32.ShowWindow(hwnd, 9)                        # SW_RESTORE - un-maximise first
            time.sleep(0.3)
            x, y, w, h = client_rect(hwnd) or (x, y, w, h)
        wr = wintypes.RECT()
        _user32.GetWindowRect(hwnd, ctypes.byref(wr))
        bl, bt = x - wr.left, y - wr.top                       # window frame around the client area
        extra_w, extra_h = (wr.right - wr.left) - w, (wr.bottom - wr.top) - h
        _user32.SetWindowPos(hwnd, 0, target[0] - bl, target[1] - bt, ref_w + extra_w, ref_h + extra_h,
                             0x0004 | 0x0010)                  # SWP_NOZORDER | SWP_NOACTIVATE
        time.sleep(0.2)
        nr = client_rect(hwnd)
        if nr and abs(nr[2] - ref_w) <= 2 and abs(nr[3] - ref_h) <= 2:
            log(f"  resized Roblox window {w}x{h} -> {nr[2]}x{nr[3]} so the pictures match")
            rects[hwnd] = nr
            changed = True
        else:
            now = f"{nr[2]}x{nr[3]}" if nr else "?"
            log(f"  [!] couldn't resize a Roblox window to {ref_w}x{ref_h} (it's {now}) - resize it by hand")
    return changed


def client_rect(hwnd):
    """(x, y, w, h) of a window's client area in screen pixels, or None if it's gone/minimised."""
    if not _user32.IsWindow(hwnd) or _user32.IsIconic(hwnd):
        return None
    rc = wintypes.RECT()
    pt = wintypes.POINT(0, 0)
    if not _user32.GetClientRect(hwnd, ctypes.byref(rc)) or not _user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None
    sw, sh = _user32.GetSystemMetrics(0), _user32.GetSystemMetrics(1)
    x, y = max(pt.x, 0), max(pt.y, 0)
    w, h = min(pt.x + rc.right, sw) - x, min(pt.y + rc.bottom, sh) - y
    return (x, y, w, h) if w > 0 and h > 0 else None


# ---------------------------------------------------------------- engine (runs in the worker thread)
# ---------------------------------------------------------------- discord webhook
WH_PURPLE, WH_VIOLET, WH_GOLD, WH_RED, WH_DEEP = 0x8B5CF6, 0xA78BFA, 0xF5B942, 0xEF4444, 0x5B21B6
WH_AUTHOR = "REBIRTH MACRO  ✦  limited rng"
WH_AGENT = "DiscordBot (rebirth-macro, 1.0)"
POTION_EMOJI = {"luck1": "🍀", "luck2": "🍀", "luck3": "🍀", "cash1": "💰", "cash2": "💰",
                "speed": "⚡", "divine": "✨"}
POTION_RANK = {k: i for i, (k, _, _) in enumerate(POTIONS)}   # later in the list = rarer


def _dur(s):
    s = int(s)
    h, r = divmod(s, 3600)
    m, s = divmod(r, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m {s:02d}s"


def _stat(v):
    """A big boxed number for an embed field."""
    return f"```ansi\n\u001b[1;35m{v}\u001b[0m\n```"


def _bar(frac, n=12):
    frac = min(max(frac, 0.0), 1.0)
    full = round(frac * n)
    return "▰" * full + "▱" * (n - full)


def post_webhook(url, payload, files=()):
    """Send one Discord webhook message (with optional PNG attachments). Returns (ok, info)."""
    for _ in range(3):
        if files:
            boundary = uuid.uuid4().hex
            parts = [(f'--{boundary}\r\nContent-Disposition: form-data; name="payload_json"\r\n'
                      'Content-Type: application/json\r\n\r\n').encode() + json.dumps(payload).encode() + b"\r\n"]
            for i, (name, data) in enumerate(files):
                parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="files[{i}]"; '
                              f'filename="{name}"\r\nContent-Type: image/png\r\n\r\n').encode() + data + b"\r\n")
            parts.append(f"--{boundary}--\r\n".encode())
            body, ctype = b"".join(parts), f"multipart/form-data; boundary={boundary}"
        else:
            body, ctype = json.dumps(payload).encode(), "application/json"
        req = urllib.request.Request(url, data=body, method="POST",
                                     headers={"Content-Type": ctype, "User-Agent": WH_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return True, r.status
        except urllib.error.HTTPError as e:
            if e.code == 429:                                   # rate limited - wait as told
                try:
                    wait = float(json.loads(e.read()).get("retry_after", 1))
                except Exception:
                    wait = 1.0
                time.sleep(min(wait, 10))
                continue
            return False, f"HTTP {e.code} {e.read()[:150].decode(errors='ignore')}"
        except Exception as e:  # noqa
            return False, repr(e)
    return False, "rate limited"


def valid_webhook(url):
    return url.startswith(("https://discord.com/api/webhooks/", "https://discordapp.com/api/webhooks/",
                           "https://canary.discord.com/api/webhooks/", "https://ptb.discord.com/api/webhooks/"))


class Reporter:
    """Turns macro events into Discord embeds. Sends from its own thread so the macro never
    waits on the network. Purchases and drinks are grouped for a few seconds into one message."""
    GROUP_WAIT = 4.0
    FAIL_GAP = 120.0          # at most one 'cycle failed' message per window per 2 minutes

    def __init__(self, url, opts, log):
        self.url, self.opts, self.log = url, opts, log
        self.q = queue.Queue()
        self.lock = threading.Lock()
        self.t0 = time.time()
        self.mode = self.layout = ""
        self.bought, self.drunk = {}, {}             # potion key -> count this session
        self.buy_fails = 0
        self.ok, self.secs, self.fails = {}, {}, {}  # per window: good cycles, their total time, failed cycles
        self.pending, self.pending_since = [], 0.0
        self.last_progress = time.time()
        self.last_fail_msg = {}
        self.errors = 0
        self.cash_now, self.earned, self.batches = {}, 0.0, 0
        self.rb_now, self.rb_first = {}, {}
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    # ---------- events (called from the macro thread - never block)
    def start(self, mode, layout, wins, potions):
        self.mode, self.layout = mode, layout
        mode_name = MODE_NAMES.get(mode, mode)
        lines = [f"> **Mode** · {mode_name}", f"> **Layout** · {LAYOUT_NAMES.get(layout, layout)}",
                 f"> **Windows** · {' · '.join(wins) or 'whole screen'}"]
        fields = []
        if potions:
            fields.append({"name": "Watching the shop for",
                           "value": "\n".join(f"{POTION_EMOJI.get(k, '🧪')} {POTION_NAMES[k]}" for k in potions)})
        self._queue(self._embed("⚡  Session started", WH_PURPLE, "\n".join(lines), fields))

    def bought_one(self, win, key):
        with self.lock:
            self.bought[key] = self.bought.get(key, 0) + 1
            if self.opts["buys"]:
                self._pend((win, "buy", key, 1))

    def drank(self, win, key, n):
        with self.lock:
            self.drunk[key] = self.drunk.get(key, 0) + n
            if self.opts["buys"]:
                self._pend((win, "drink", key, n))

    def cash(self, win, v):
        with self.lock:
            prev = self.cash_now.get(win)
            if prev is not None and v > prev:
                self.earned += v - prev                  # income only - rebirth spending isn't counted
            self.cash_now[win] = v

    def rebirth_count(self, win, v):
        """The account's rebirth count as shown in its Progress panel."""
        with self.lock:
            self.rb_now[win] = v
            self.rb_first.setdefault(win, v)

    def rebirth_batch(self, win, n, start, end, rb_from=None, rb_to=None):
        with self.lock:
            self.batches += 1
        if not self.opts["progress"]:
            return
        fields = [{"name": "Rebirths", "value": _stat(f"+{n * 10}"), "inline": True},
                  {"name": "Spent", "value": _stat(fmt_cash(max(start - end, 0))), "inline": True},
                  {"name": "Cash left", "value": _stat(fmt_cash(end)), "inline": True}]
        desc = f"`{win}` rebirthed **x10 × {n}** · {fmt_cash(start)} → {fmt_cash(end)}"
        if rb_to:
            desc += (f"\n> ★ **Rebirth {rb_from:,} → {rb_to:,}**" if rb_from and rb_from != rb_to
                     else f"\n> ★ **Rebirth {rb_to:,}**")
        self._queue(self._embed("🔁  Rebirthed", WH_VIOLET, desc, fields))

    def buy_failed(self):
        with self.lock:
            self.buy_fails += 1

    def cycle_ok(self, win, secs):
        with self.lock:
            self.ok[win] = self.ok.get(win, 0) + 1
            self.secs[win] = self.secs.get(win, 0.0) + secs

    def cycle_failed(self, win, n, stuck_at, shot):
        with self.lock:
            self.fails[win] = self.fails.get(win, 0) + 1
            if not self.opts["alerts"] or time.time() - self.last_fail_msg.get(win, 0) < self.FAIL_GAP:
                return
            self.last_fail_msg[win] = time.time()
        desc = (f"`{win}` cycle **#{n}** got stuck at **{stuck_at or 'an unknown step'}**.\n"
                "-# The macro retries on its own - this is just a heads-up.")
        f = self._file(shot, "miss.png")
        self._queue(self._embed("⚠️  Cycle failed", WH_RED, desc, image="miss.png" if f else None), [f])

    def window_stopped(self, win, n, stuck_at, shot):
        if not self.opts["alerts"]:
            return
        desc = (f"`{win}` failed **3 cycles in a row** (last one at **{stuck_at or 'an unknown step'}**, "
                f"cycle #{n}) and has been **stopped**.\n")
        f = self._file(shot, "miss.png")
        desc += ("Check the screenshot below - " if f else "") + "a button probably needs re-capturing."
        self._queue(self._embed("🛑  Window stopped", WH_RED, desc, image="miss.png" if f else None), [f], ping=True)

    def crashed(self, err):
        self.errors += 1
        if self.opts["alerts"]:
            self._queue(self._embed("💥  Macro crashed", WH_RED, f"```py\n{err[:1500]}\n```"), ping=True)

    def finish(self, reason):
        """Send the end-of-session summary, then shut the sender down."""
        self.q.put(("end", reason))

    # ---------- message building
    def _pend(self, item):
        if not self.pending:
            self.pending_since = time.time()
        self.pending.append(item)

    def _queue(self, embed, files=(), ping=False):
        self.q.put(("msg", embed, [f for f in files if f], ping))

    @staticmethod
    def _file(path, name):
        try:
            with open(path, "rb") as f:
                return (name, f.read())
        except (OSError, TypeError):
            return None

    def _embed(self, title, color, desc=None, fields=(), thumb=None, image=None):
        mode = MODE_NAMES.get(self.mode, "Rebirth Macro")
        e = {"title": title, "color": color, "author": {"name": WH_AUTHOR},
             "footer": {"text": f"{mode}  •  session {_dur(time.time() - self.t0)}"},
             "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat()}
        if desc:
            e["description"] = desc
        if fields:
            e["fields"] = list(fields)
        if thumb:
            e["thumbnail"] = {"url": "attachment://" + thumb}
        if image:
            e["image"] = {"url": "attachment://" + image}
        return e

    def _flush_pending(self):
        with self.lock:
            items, self.pending = self.pending, []
            bought, drunk = dict(self.bought), dict(self.drunk)
        if not items:
            return
        buys, drinks = {}, {}                        # (win, key) -> count
        for win, kind, key, n in items:
            d = buys if kind == "buy" else drinks
            d[(win, key)] = d.get((win, key), 0) + n

        def lines(d):
            order = sorted(d.items(), key=lambda kv: (-POTION_RANK[kv[0][1]], kv[0][0]))
            return "\n".join(f"{POTION_EMOJI.get(k, '🧪')} **{POTION_NAMES[k]}** ×{n}  `{w}`" for (w, k), n in order)

        divine = any(k == "divine" for (_, k) in buys)
        if divine:
            title, color = "✨  DIVINE ELIXIR SECURED", WH_GOLD
        elif buys:
            title, color = "🧪  Potions bought", WH_PURPLE
        else:
            title, color = "🥤  Potions drunk", WH_VIOLET
        fields = []
        if buys:
            fields.append({"name": "Bought", "value": lines(buys), "inline": True})
        if drinks:
            fields.append({"name": "Drunk", "value": lines(drinks), "inline": True})
        totals = [f"{POTION_EMOJI.get(k, '🧪')} {POTION_NAMES[k]} · **{bought.get(k, 0)}** bought"
                  + (f" · {drunk[k]} drunk" if drunk.get(k) else "")
                  for k in sorted(set(bought) | set(drunk), key=lambda k: -POTION_RANK[k])]
        fields.append({"name": "Session totals", "value": "\n".join(totals) or "—", "inline": False})
        top = max((k for (_, k) in (buys or drinks)), key=lambda k: POTION_RANK[k])
        thumb = self._file(img_path("potion_" + top), "potion.png")
        self._send(self._embed(title, color, None, fields, thumb="potion.png" if thumb else None),
                   [thumb] if thumb else [], ping=divine)

    def _rebirth_fields(self):
        with self.lock:
            ok, secs, fails = dict(self.ok), dict(self.secs), dict(self.fails)
        total, elapsed = sum(ok.values()), max(time.time() - self.t0, 1)
        avg = sum(secs.values()) / total if total else 0
        rate = total / elapsed * 3600
        fields = [{"name": "Rebirths", "value": _stat(f"{total:,}"), "inline": True},
                  {"name": "Per hour", "value": _stat(f"{rate:,.0f}"), "inline": True},
                  {"name": "Avg cycle", "value": _stat(f"{avg:.2f}s"), "inline": True}]
        wins = sorted(set(ok) | set(fails))
        if len(wins) > 1 or fails:
            best = max(ok.values() or [1]) or 1
            rows = [f"`{w}` {_bar(ok.get(w, 0) / best)} **{ok.get(w, 0):,}**"
                    + (f"  ·  {fails[w]} failed" if fails.get(w) else "") for w in wins]
            fields.append({"name": "Per window", "value": "\n".join(rows), "inline": False})
        with self.lock:
            rb_now, rb_first = dict(self.rb_now), dict(self.rb_first)
        if rb_now:
            rows = [f"`{w}` ★ **{v:,}**" + (f"  (+{v - rb_first[w]:,})" if v > rb_first.get(w, v) else "")
                    for w, v in sorted(rb_now.items())]
            fields.append({"name": "Rebirth count", "value": "\n".join(rows), "inline": False})
        with self.lock:
            cash, earned = dict(self.cash_now), self.earned
        if cash:
            fields.append({"name": "Cash", "value": " · ".join(f"`{w}` **{fmt_cash(v)}**" for w, v in sorted(cash.items())),
                           "inline": True})
            fields.append({"name": "Earning", "value": f"**{fmt_cash(earned / elapsed * 3600)}** / hour", "inline": True})
        return fields, total

    def _send_progress(self):
        fields, _ = self._rebirth_fields()
        with self.lock:
            n_bought = sum(self.bought.values())
        if n_bought:
            fields.append({"name": "Potions bought", "value": f"🧪 **{n_bought}** this session", "inline": False})
        self._send(self._embed("📈  Progress report", WH_VIOLET, None, fields))

    def _send_end(self, reason):
        fields = []
        if self.mode in ("rebirth", "both"):
            fields, _ = self._rebirth_fields()
        with self.lock:
            bought, drunk, buy_fails = dict(self.bought), dict(self.drunk), self.buy_fails
        if bought or drunk:
            rows = [f"{POTION_EMOJI.get(k, '🧪')} {POTION_NAMES[k]} · **{bought.get(k, 0)}** bought"
                    + (f" · {drunk[k]} drunk" if drunk.get(k) else "")
                    for k in sorted(set(bought) | set(drunk), key=lambda k: -POTION_RANK[k])]
            fields.append({"name": "Potions", "value": "\n".join(rows), "inline": False})
        if buy_fails:
            fields.append({"name": "Failed buys", "value": f"{buy_fails} (not enough cash?)", "inline": False})
        desc = f"> **Ran for** · {_dur(time.time() - self.t0)}\n> **Why it stopped** · {reason}"
        bad = reason.startswith(("Crash", "Every window"))
        self._send(self._embed("🏁  Session ended", WH_RED if bad else WH_DEEP, desc, fields))

    # ---------- sender thread
    def _send(self, embed, files=(), ping=False):
        payload = {"username": "Rebirth Macro", "embeds": [embed], "allowed_mentions": {"parse": []}}
        uid = self.opts.get("ping", "").strip()
        if ping and uid.isdigit():
            payload["content"] = f"<@{uid}>"
            payload["allowed_mentions"] = {"users": [uid]}
        ok, info = post_webhook(self.url, payload, files)
        if not ok:
            self.errors += 1
            if self.errors <= 3:
                self.log(f"  [!] webhook didn't send: {info}")
        time.sleep(0.4)                                     # stay well under Discord's rate limit

    def _run(self):
        while True:
            try:
                item = self.q.get(timeout=0.5)
            except queue.Empty:
                item = None
            try:
                if item and item[0] == "end":
                    self._flush_pending()
                    self._send_end(item[1])
                    return
                if item:
                    self._send(*item[1:])
                with self.lock:
                    due = self.pending and time.time() - self.pending_since >= self.GROUP_WAIT
                if due:
                    self._flush_pending()
                if (self.opts["progress"] and self.mode in ("rebirth", "both")
                        and time.time() - self.last_progress >= self.opts["every"] * 60):
                    self.last_progress = time.time()
                    self._send_progress()
            except Exception as e:  # noqa - never let the webhook take the macro down
                self.log(f"  [!] webhook error: {e!r}")


def send_test_webhook(url, ping, log):
    """A sample message so the user can see the style and check the URL works."""
    rep = Reporter.__new__(Reporter)
    rep.t0, rep.mode = time.time() - 3723, "rebirth"
    fields = [{"name": "Rebirths", "value": _stat("1,284"), "inline": True},
              {"name": "Per hour", "value": _stat("1,036"), "inline": True},
              {"name": "Avg cycle", "value": _stat("1.74s"), "inline": True},
              {"name": "Per window", "value": f"`W1` {_bar(1)} **652**\n`W2` {_bar(632 / 652)} **632**",
               "inline": False}]
    embed = rep._embed("✅  Webhook connected", WH_PURPLE,
                       "This channel will now get your macro's **purchases**, **progress reports**, "
                       "**failures** and a **summary** when it stops.\n-# Example progress report below.",
                       fields)
    payload = {"username": "Rebirth Macro", "embeds": [embed], "allowed_mentions": {"parse": []}}
    if ping.strip().isdigit():
        payload["content"] = f"<@{ping.strip()}> pings work too"
        payload["allowed_mentions"] = {"users": [ping.strip()]}
    ok, info = post_webhook(url, payload)
    log("Webhook test sent - check Discord." if ok else f"[!] Webhook test failed: {info}")


# ---------------------------------------------------------------- debug recorder
DEBUG_ROOT = os.path.join(BASE_DIR, "debug", "sessions")
DEBUG_KEEP_SESSIONS = 10      # older session folders are deleted
DEBUG_MAX_SHOTS = 1500        # per session; the oldest screenshots are deleted after that
DEBUG_SNAP_EVERY = 15.0       # s between routine snapshots of each window


class DebugRec:
    """Saves a timestamped log plus screenshots (before every click, on every failure and every
    few seconds) into debug/sessions/<date time>/ so a run can be looked at afterwards."""

    def __init__(self, mode, cfg):
        os.makedirs(DEBUG_ROOT, exist_ok=True)
        old = sorted(d for d in os.listdir(DEBUG_ROOT) if os.path.isdir(os.path.join(DEBUG_ROOT, d)))
        for d in old[:max(len(old) - (DEBUG_KEEP_SESSIONS - 1), 0)]:
            shutil.rmtree(os.path.join(DEBUG_ROOT, d), ignore_errors=True)
        self.dir = os.path.join(DEBUG_ROOT, datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S") + "_" + mode)
        os.makedirs(self.dir, exist_ok=True)
        self.lock = threading.Lock()
        self.n = 0
        self.files = collections.deque()
        self.logf = open(os.path.join(self.dir, "log.txt"), "a", encoding="utf-8")
        # screenshots are drawn on and written by a worker so a click never waits for the disk
        self.jobs = queue.Queue(maxsize=60)
        self.writer = threading.Thread(target=self._write_loop, daemon=True)
        self.writer.start()
        safe = {k: v for k, v in cfg.items() if k not in ("glyphs", "rb_glyphs", "webhook", "wh_opts")}
        self.log("settings: " + json.dumps(safe, default=str))

    def log(self, msg):
        with self.lock:
            if self.logf.closed:
                return
            self.logf.write(f"{datetime.datetime.now().strftime('%H:%M:%S.%f')[:-3]}  {msg}\n")
            self.logf.flush()

    def shot(self, bgr, win, label, mark=None):
        """Save a window screenshot. mark = (x, y) in window coords gets a crosshair (the click spot).
        Only the copy happens here; drawing and the JPEG write happen on the writer thread."""
        if bgr is None:
            return
        try:
            self.jobs.put_nowait((bgr.copy(), win, label, mark))
        except queue.Full:            # disk can't keep up - drop this one rather than slow the macro
            pass

    def _write_loop(self):
        while True:
            job = self.jobs.get()
            if job is None:
                return
            try:
                self._write(*job)
            except Exception:  # noqa - debugging must never break the macro
                pass

    def _write(self, img, win, label, mark):
        if mark:
            x, y = int(mark[0]), int(mark[1])
            cv2.circle(img, (x, y), 14, (255, 0, 255), 2)
            cv2.line(img, (x - 22, y), (x + 22, y), (255, 0, 255), 1)
            cv2.line(img, (x, y - 22), (x, y + 22), (255, 0, 255), 1)
        cv2.putText(img, f"{win}  {label}", (8, img.shape[0] - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                    (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(img, f"{win}  {label}", (8, img.shape[0] - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                    (255, 255, 255), 1, cv2.LINE_AA)
        with self.lock:
            self.n += 1
            name = f"{self.n:05d}_{win}_{''.join(c if c.isalnum() else '_' for c in label)[:40]}.jpg"
            self.files.append(name)
            while len(self.files) > DEBUG_MAX_SHOTS:
                try:
                    os.remove(os.path.join(self.dir, self.files.popleft()))
                except OSError:
                    pass
        cv2.imwrite(os.path.join(self.dir, name), img, [cv2.IMWRITE_JPEG_QUALITY, 72])
        self.log(f"[{win}] screenshot {name}")

    def close(self):
        try:
            self.jobs.put(None, timeout=2)    # let the writer finish what's queued, then stop
        except queue.Full:
            pass
        if self.writer.is_alive() and self.writer is not threading.current_thread():
            self.writer.join(timeout=5)
        with self.lock:
            if not self.logf.closed:
                self.logf.close()


class Engine:
    """Plays one game window (or the whole screen). All coordinates inside are relative to
    that window; they're only turned into screen coordinates when clicking."""

    def __init__(self, app, cfg, grab, hwnd=None, label=""):
        self.q = app.q
        self.stop_event = app.stop_event
        self.cfg = cfg
        self.grab = grab
        self.hwnd = hwnd
        self.label = label                      # "[W1] " etc. when playing several windows
        self.region = client_rect(hwnd) if hwnd else None
        self.tpls, self.last_box, self.last_full = {}, {}, {}
        self.debug_dir = os.path.join(BASE_DIR, "debug")
        self.auto_last_click = self.auto_checked = 0.0
        self.upg_t = 0.0
        self.upgrading, self.upg_since, self.upg_resume = False, 0.0, 0.0
        self.potion_cooldown = {}
        self.warned = set()
        # rebirth loop state
        self.n = self.fails = 0
        self.next_potion = 0.0
        # potion loop state
        self.last_visible, self.last_open = time.time(), 0.0
        self.shop_warned = self.idle_logged = False
        # webhook
        self.rep = getattr(app, "reporter", None)
        self.dbg = getattr(app, "debug_rec", None)
        self.cur_stage, self.snap_t, self.last_hud = "", 0.0, None
        self.win = self.label.strip(" []") or "Roblox"
        self.last_miss = (None, None)
        # cash
        self.cash, self.cash_t, self.cash_seen, self.cash_warned = None, 0.0, time.time(), False
        self.batching, self.batch_start, self.batch_n = False, 0.0, 0
        self.ok_cycles = 0
        # rebirth count (read from the Progress panel header)
        self.rb, self.rb_read, self.rb_first, self.batch_rb, self.rb_after_miss = None, None, None, None, 0
        self.rb_read_miss = 0     # Progress-panel reads in a row that saw no rebirth count
        self.last_e = 0.0

    # ---------- basics
    def log(self, msg):
        if self.label and msg.startswith("  "):
            msg = "  " + self.label + msg[2:]
        elif self.label:
            msg = self.label + msg
        self.q.put(("log", msg))

    def refresh_region(self):
        """Re-read where the window is (it may have moved). False if it's gone or minimised."""
        if not self.hwnd:
            return True
        r = client_rect(self.hwnd)
        if r:
            self.region = r
        return r is not None

    def focus(self):
        """Bring this game window to the front before clicking in it, by clicking its title bar."""
        if not self.hwnd or _user32.GetForegroundWindow() == self.hwnd:
            return
        wr = wintypes.RECT()
        _user32.GetWindowRect(self.hwnd, ctypes.byref(wr))
        if self.region[1] - wr.top >= 12:   # has a title bar
            _abs_move((wr.left + wr.right) // 2, (wr.top + self.region[1]) // 2)
            self.sleep(0.03)
            _send(_LDOWN)
            self.sleep(0.03)
            _send(_LUP)
        else:
            _user32.SetForegroundWindow(self.hwnd)
        end = time.time() + 0.6
        while _user32.GetForegroundWindow() != self.hwnd and time.time() < end:
            self.sleep(0.02)
        self.sleep(0.05)

    def to_screen(self, x, y):
        if self.region:
            return x + self.region[0], y + self.region[1]
        return x, y

    def warn_once(self, key, msg):
        if key not in self.warned:
            self.warned.add(key)
            self.log(msg)

    def stage(self, key, text):
        self.cur_stage = text
        self.q.put(("stage", (key, self.label + text)))
        self.post(status=text)

    def post(self, **info):
        """Live per-account info for the GUI (cash, status, counters)."""
        self.q.put(("acct", (self.win, info)))

    # ---------- keyboard / cash
    def debug_shot(self, label, mark=None, bgr=None):
        if self.dbg:
            try:
                self.dbg.shot(bgr if bgr is not None else self.shot()[1], self.win, label, mark)
            except Exception:  # noqa - debugging must never break the macro
                pass

    def maybe_snapshot(self):
        """Routine screenshot every DEBUG_SNAP_EVERY seconds while debug recording is on."""
        if self.dbg and time.time() - self.snap_t >= DEBUG_SNAP_EVERY:
            self.snap_t = time.time()
            self.debug_shot("snapshot " + (self.cur_stage or "idle"))

    def press_e(self):
        self.debug_shot("press E")
        self.focus()
        if IS_WIN:
            _key_tap(SCAN_E)
        else:
            pyautogui.press("e")
        self.last_e = time.time()

    def _read_cash(self):
        if self.region:
            x, y, w, h = self.region
        else:
            x, y = 0, 0
            w, h = pyautogui.size()
        x0, y0, x1, y1 = cash_roi(w, h)
        bgr = self.grab((x + x0, y + y0, x1 - x0, y1 - y0))
        v, text = read_cash(np.ascontiguousarray(bgr[:, :, ::-1]), self.cfg["glyphs"], self.win)
        if v is None and self.dbg:
            self.dbg.log(f"[{self.win}] cash read failed - saw '{text}'")
            if time.time() - getattr(self, "cash_fail_shot", 0) > 30:
                self.cash_fail_shot = time.time()
                self.debug_shot("cash unreadable")
        return v

    def _read_rebirths(self):
        if self.region:
            x, y, w, h = self.region
        else:
            x, y = 0, 0
            w, h = pyautogui.size()
        x0, y0, x1, y1 = rebirth_roi(w, h)
        bgr = self.grab((x + x0, y + y0, x1 - x0, y1 - y0))
        return read_rebirth(np.ascontiguousarray(bgr[:, :, ::-1]), self.cfg.get("rb_glyphs"))

    def read_rebirths(self, timeout=1.0, changed=False):
        """The rebirth count from the open Progress panel (two reads must agree; it never goes down).
        With changed=True, wait for a value different from the last one. None if not seen in time."""
        if not self.cfg.get("rb_glyphs"):
            return None
        end, last = time.time() + timeout, None
        while True:
            v = self._read_rebirths()
            ok = (v is not None and (self.rb_read is None or v >= self.rb_read)
                  and not (changed and v == self.rb_read))
            if ok and v == last:
                return v
            last = v if ok else None
            if time.time() >= end:
                return None
            self.sleep(0.1)

    def set_rebirths(self, v, guessed=False):
        """guessed=True: last read + 10 after a rebirth the header hadn't shown yet (the next read fixes it)."""
        if v is None:
            return
        if not guessed:
            self.rb_read = v
        if v == self.rb:
            return
        old, self.rb = self.rb, v
        if self.rb_first is None:
            self.rb_first = v
        self.post(rb=v, rb_gain=v - self.rb_first)
        if self.rep:
            self.rep.rebirth_count(self.win, v)
        self.log(f"  rebirth count {old:,} -> {v:,}" if old is not None else f"  rebirth count: {v:,}")

    def fresh_cash(self, timeout=2.5):
        """A cash reading taken now (never the cached one) - used right after rebirths, when a
        stale value could start a rebirth that can't be afforded. None if it can't be read."""
        end = time.time() + timeout
        while time.time() < end:
            seen = self.cash_seen
            self.update_cash(force=True)
            if self.cash_seen != seen:
                return self.cash
            self.sleep(0.15)
        return None

    def update_cash(self, force=False):
        """Read the cash (top-left HUD) at most once a second unless forced. Two reads must agree.
        Returns the latest trusted value, or None if it couldn't be read recently."""
        now = time.time()
        if force or now - self.cash_t >= 1.0:
            self.cash_t = now
            a = self._read_cash()
            b = None
            if a is not None:
                time.sleep(0.04)
                b = self._read_cash()
            if a is not None and b is not None and abs(a - b) <= a * 0.002:
                self.cash, self.cash_seen, self.cash_warned = a, now, False
                self.post(cash=a)
                if self.rep:
                    self.rep.cash(self.win, a)
            elif now - self.cash_seen > 30 and not self.cash_warned:
                self.cash_warned = True
                self.log("  [!] can't read the cash (top left) for 30s - check Settings > Cash reader")
        return self.cash if now - self.cash_seen < 5 else None

    @property
    def target(self):
        """This account's 'start rebirthing at' (its own if set, else the shared one)."""
        return self.cfg.get("targets", {}).get(self.win, self.cfg["target"])

    def affordable(self, c):
        return c is not None and c - self.cfg["reserve"] >= self.cfg["x10_cost"]

    def end_batch(self, end_cash):
        if not self.batching:
            return
        self.batching = False
        n = self.batch_n
        if n:
            self.log(f"  rebirthed x10 {n} time{'s' if n != 1 else ''} ({n * 10} rebirths) - "
                     f"{fmt_cash(self.batch_start)} -> {fmt_cash(end_cash)}")
            if self.rep:
                self.rep.rebirth_batch(self.win, n, self.batch_start, end_cash, self.batch_rb, self.rb)
        self.batch_rb = None

    def sleep(self, t):
        if self.stop_event.wait(t):
            raise Stopped

    @staticmethod
    def has(key):
        return os.path.exists(img_path(key))

    def tpl(self, key):
        if key not in self.tpls:
            self.tpls[key] = cv2.imread(img_path(key))
        return self.tpls[key]

    def shot(self):
        bgr = self.grab(self.region)
        return bgr[:, :, ::-1], bgr  # rgb is just a view, no copy

    def find(self, key, bgr, conf=None, edge_conf=None, max_diff=None):
        """Search near where the button was last seen first (very fast); fall back to
        the whole screen, but only every FULL_SCAN_EVERY seconds while it's missing."""
        conf = self.cfg["conf"] if conf is None else conf
        edge_conf = self.cfg["edge_conf"] if edge_conf is None else edge_conf
        t = self.tpl(key)
        score = 0.0
        lb = self.last_box.get(key)
        if lb:
            x, y, w, h = lb
            x0, y0 = max(x - ROI_MARGIN, 0), max(y - ROI_MARGIN, 0)
            x1 = min(x + w + ROI_MARGIN, bgr.shape[1])
            y1 = min(y + h + ROI_MARGIN, bgr.shape[0])
            box, score, method = best_match(bgr[y0:y1, x0:x1], t, conf, edge_conf, max_diff)
            if box:
                return (box[0] + x0, box[1] + y0, box[2], box[3]), score, method
            if time.time() - self.last_full.get(key, 0.0) < FULL_SCAN_EVERY:
                return None, score, "none"
        self.last_full[key] = time.time()
        box, fscore, method = best_match(bgr, t, conf, edge_conf, max_diff)
        if box:
            self.last_box[key] = box
        return box, max(score, fscore), method

    def seen(self, key, bgr, **kw):
        return self.find(key, bgr, **kw)[0]

    def potion_seen(self, key, bgr):
        """Strict colour-only match for potion cards and 'My potions' slots."""
        return self.find(key, bgr, conf=max(self.cfg["conf"], POTION_CONF), edge_conf=2.0,
                         max_diff=POTION_DIFF)[0]

    def poll(self, check, timeout):
        """Keep looking at the screen until check(rgb, bgr) is true or time runs out."""
        end = time.time() + timeout
        while True:
            if self.stop_event.is_set():
                raise Stopped
            rgb, bgr = self.shot()
            if check(rgb, bgr):
                return True
            if time.time() >= end:
                return False
            time.sleep(POLL_SLEEP)

    def locate(self, keys, timeout, log_miss=True):
        if isinstance(keys, str):
            keys = [keys]
        end = time.time() + timeout
        best, last = 0.0, None
        while True:
            if self.stop_event.is_set():
                raise Stopped
            rgb, bgr = self.shot()
            last = rgb
            for k in keys:
                box, score, _ = self.find(k, bgr)
                best = max(best, score)
                if box:
                    return k, box
            if time.time() >= end:
                break
            time.sleep(POLL_SLEEP)
        if log_miss:
            os.makedirs(self.debug_dir, exist_ok=True)
            miss_path = os.path.join(self.debug_dir, f"{self.label.strip(' []')}{keys[0]}_miss.png")
            Image.fromarray(np.ascontiguousarray(last)).save(miss_path)
            self.debug_shot(f"MISS {keys[0]} best {best:.2f}", bgr=np.ascontiguousarray(last[:, :, ::-1]))
            self.last_miss = (keys[0], miss_path)
            self.log(f"  [!] couldn't find {keys[0]} (best score {best:.2f}) - screenshot saved to debug/{keys[0]}_miss.png")
        return None, None

    def click_at(self, x, y):
        c = self.cfg
        self.debug_shot("click " + (self.cur_stage or "?"), (x, y))
        self.focus()
        x, y = self.to_screen(x, y)
        if IS_WIN and c["method"] == "SendInput":
            # real mouse-move events so Roblox actually registers the cursor position
            _abs_move(x - 12, y - 8)
            self.sleep(0.015)
            _abs_move(x, y)
            self.sleep(c["hover"])
            _send(_MOVE, 1, 0)      # tiny wiggle on the button
            self.sleep(0.01)
            _send(_MOVE, -1, 0)
            self.sleep(0.01)
            _send(_LDOWN)
            self.sleep(c["hold"])
            _send(_LUP)
        else:
            pyautogui.moveTo(x - 8, y - 4, duration=0)
            pyautogui.moveTo(x, y, duration=0.03)
            self.sleep(c["hover"])
            pyautogui.mouseDown()
            self.sleep(c["hold"])
            pyautogui.mouseUp()

    def click_box(self, box):
        self.click_at(*center(box))
        self.sleep(self.cfg["step_delay"])

    def park_mouse(self, box):
        """Move the cursor off the button so hover shading can't fool the colour check."""
        x, y, w, h = box
        px, py = self.to_screen(max(x - 40, 0), y + h // 2)
        if IS_WIN and self.cfg["method"] == "SendInput":
            _abs_move(px, py)
        else:
            pyautogui.moveTo(px, py, duration=0.05)

    # ---------- rebirth loop
    def step(self, key, text, find_keys, verify, pre_done=None, tries=3):
        """Find the button, click it, and check it actually did something. Retries a few times."""
        self.stage(key, text)
        for attempt in range(1, tries + 1):
            _, box = self.locate(find_keys, self.cfg["timeout"])
            if not box:
                return None
            if pre_done and pre_done(box):
                self.log(f"  {key}: already done")
                return box
            self.click_box(box)
            if verify(box):
                self.log(f"  {key}: clicked OK")
                return box
            self.log(f"  {key}: no change after click (try {attempt}/{tries})")
        return None

    def is_color(self, box, kind, at_least=0.3):
        rgb, _ = self.shot()
        return color_fraction(rgb, box, kind) >= at_least

    def auto_state(self, rgb=None, bgr=None):
        """Returns ('on'|'off', box) if the auto-roll button is clearly visible, else None.
        Colour matching only (outline matching could mistake ON for OFF). 'off' needs the
        button to be clearly dark grey, so a half-faded frame mid-animation never counts."""
        if rgb is None:
            rgb, bgr = self.shot()
        if self.has("auto_on"):
            box = self.seen("auto_on", bgr, conf=self.cfg["conf"], edge_conf=2.0)
            if box and color_fraction(rgb, box, "green") >= 0.5:
                return "on", box
        box = self.seen("auto_off", bgr, conf=0.7, edge_conf=2.0)
        if box and color_fraction(rgb, box, "green") < 0.05 and dark_fraction(rgb, box) >= 0.5:
            return "off", box
        return None

    def ensure_auto(self):
        """Click auto roll ONCE, and only if it clearly says OFF."""
        if not self.has("auto_off"):
            return
        if time.time() - self.auto_last_click < AUTO_COOLDOWN:
            return
        # must read OFF on two screenshots in a row before we touch it
        st = self.auto_state()
        if st is None or st[0] != "off":
            return
        self.sleep(0.15)
        st = self.auto_state()
        if st is None or st[0] != "off":
            return

        self.stage("auto_off", "Auto roll is OFF - turning on")
        self.log("  auto roll is OFF - clicking it once")
        self.click_box(st[1])
        self.auto_last_click = time.time()
        self.park_mouse(st[1])

        if self.poll(lambda rgb, bgr: (self.auto_state(rgb, bgr) or ("?",))[0] == "on", max(self.cfg["verify"], 3.0)):
            self.log("  auto roll is ON")
        else:
            self.log("  [!] auto roll didn't show ON yet - will check again later (no second click)")

    def buy_upgrades(self):
        """Upgrades -> Buy everything I can -> Sure?   Returns True if it went through."""
        vt = self.cfg["verify"]
        poll, seen = self.poll, self.seen

        # 5. Upgrades  (verified when the Buy button shows up)
        if not self.step("upgrades", "Upgrades", "upgrades",
                         lambda b: poll(lambda rgb, bgr: bool(seen("buy_all", bgr)), vt),
                         pre_done=lambda b: bool(seen("buy_all", self.shot()[1]))):
            return False

        # 6+7. Buy everything -> Sure?  One click only buys some of them, so repeat while the HUD
        # still says "Buy:" (an upgrade is affordable).
        for n in range(1, UPGRADE_CLICKS + 1):
            if not self.buy_all_once():
                return n > 1
            if self.hud_state(wait=0.8) != "buy":
                break
            self.log(f"  HUD still says Buy: - Buy everything again ({n + 1})")
        self.upg_t = time.time()
        return True

    def buy_all_once(self):
        """Buy everything I can -> Sure?  (the Upgrades panel must be open)."""
        vt = self.cfg["verify"]
        poll, seen = self.poll, self.seen
        has_sure = self.has("buy_confirm")
        keys = ["buy_all", "buy_confirm"] if has_sure else ["buy_all"]
        bbox = self.step("buy_all", "Buy everything", keys,
                         lambda b: poll(lambda rgb, bgr: bool(seen("buy_confirm", bgr)), vt) if has_sure else True,
                         pre_done=(lambda b: bool(seen("buy_confirm", self.shot()[1]))) if has_sure else None)
        if not bbox:
            return False

        # 7. Sure?  (verified when the "Sure?" button goes away)
        self.stage("buy_confirm", "Sure?")
        done = False
        for attempt in (1, 2):
            _, sbox = self.locate("buy_confirm", 1.0, log_miss=False) if has_sure else (None, None)
            self.click_box(sbox or bbox)
            if not has_sure or poll(lambda rgb, bgr: not seen("buy_confirm", bgr), 2.0):
                done = True
                break
            self.log(f"  'Sure?' still showing (try {attempt}/2)")
        if not done:
            return False
        self.log("  bought everything")
        return True

    def hud_state(self, wait=0.0):
        """What the HUD under the cash says: 'ready' (Rebirth is ready!), 'buy' (an upgrade is
        affordable), 'next' (neither) - or None if those pictures aren't captured."""
        if not (self.has("hud_ready") or self.has("hud_buy")):
            return None
        if self.region:
            x, y, w, h = self.region
        else:
            x, y = 0, 0
            w, h = pyautogui.size()
        if wait:
            self.sleep(wait)                       # let the HUD catch up after a purchase
        bgr = self.grab((x, y, max(int(w * 0.32), 1), max(int(h * 0.35), 1)))
        roi = cv2.GaussianBlur(bgr, (3, 3), 0)     # blur: the tiny text shifts by a pixel now and then
        state = "next"
        for key, st in (("hud_ready", "ready"), ("hud_buy", "buy")):
            if not self.has(key):
                continue
            bk = key + "_blur"
            if bk not in self.tpls:
                self.tpls[bk] = cv2.GaussianBlur(self.tpl(key), (3, 3), 0)
            t = self.tpls[bk]
            if t.shape[0] <= roi.shape[0] and t.shape[1] <= roi.shape[1] and                     cv2.minMaxLoc(cv2.matchTemplate(roi, t, cv2.TM_CCOEFF_NORMED))[1] >= HUD_CONF:
                state = st
                break
        if self.dbg and state != self.last_hud:
            self.dbg.log(f"[{self.win}] HUD now says: {state}")
        self.last_hud = state
        return state

    def start_upgrading(self):
        """Stay on the Upgrades panel and buy as soon as the cash allows (after rebirths)."""
        if not self.upgrading:
            self.log("  upgrades left to buy - staying on the Upgrades panel until they're all bought")
        self.upgrading, self.upg_since = True, time.time()

    def upgrade_tick(self):
        """One look while focusing on upgrades. Buys the moment the HUD says 'Buy:'."""
        hud = self.hud_state()
        now = time.time()
        if hud in ("ready", None):
            self.log("  all upgrades bought (Rebirth is ready!) - back to the shop")
            self.upgrading = False
            self.reopen_shop()
            return True
        if self.cfg["potions"] and now - self.upg_since > UPGRADE_FOCUS:
            self.upgrading = False                       # quick shop visit so restocks aren't missed
            self.upg_resume = now + SHOP_VISIT
            self.reopen_shop()
            return True
        if hud == "buy":
            self.upg_t = now
            if not self.buy_upgrades():                  # opens the panel only if it isn't open already
                self.log("  [!] couldn't buy the upgrades - trying again in a moment")
            return True
        self.post(status="Upgrading - waiting for cash for the next one")
        return False

    def cycle(self):
        vt = self.cfg["verify"]
        poll, seen = self.poll, self.seen
        has_confirm = self.has("confirm")
        has_sure = self.has("buy_confirm")

        self.ensure_auto()
        # 1. Progress  (verified when the x10 button shows up)
        if not self.step("progress", "Progress", "progress",
                         lambda b: poll(lambda rgb, bgr: bool(seen("x10", bgr)), vt)):
            return False
        # the count is only for the stats/webhook: once it can't be read, stop waiting 0.8s for it every cycle
        if self.rb_read_miss < RB_MISS_LIMIT or self.n % RB_RETRY_EVERY == 0:
            v = self.read_rebirths(0.8)
            if v is None:
                self.rb_read_miss += 1
                if self.rb_read_miss == RB_MISS_LIMIT:
                    self.log(f"  [!] can't read the rebirth count - only checking it every {RB_RETRY_EVERY}th cycle now")
            else:
                self.rb_read_miss = 0
            self.set_rebirths(v)
        if self.batching and self.batch_rb is None:
            self.batch_rb = self.rb

        # 2. x10  (verified when the button turns orange / selected)
        if not self.step("x10", "x10", "x10",
                         lambda b: poll(lambda rgb, bgr: color_fraction(rgb, b, "orange") >= 0.3, vt),
                         pre_done=lambda b: self.is_color(b, "orange")):
            return False

        # 3. Rebirth  (verified when it turns red / shows CONFIRM)
        def armed(rgb, bgr, b):
            return color_fraction(rgb, b, "red") >= 0.3 or (has_confirm and bool(seen("confirm", bgr)))
        keys = ["rebirth", "confirm"] if has_confirm else ["rebirth"]
        rbox = self.step("rebirth", "Rebirth", keys,
                         lambda b: poll(lambda rgb, bgr: armed(rgb, bgr, b), vt),
                         pre_done=lambda b: self.is_color(b, "red"))
        if not rbox:
            return False

        # 4. Confirm  (verified when the red button goes away)
        self.stage("confirm", "Confirm")
        done = False
        for attempt in (1, 2):
            _, cbox = self.locate("confirm", 1.0, log_miss=False) if has_confirm else (None, None)
            self.click_box(cbox or rbox)
            if poll(lambda rgb, bgr: color_fraction(rgb, rbox, "red") < 0.1, 2.0):
                done = True
                break
            self.log(f"  confirm: button still red (try {attempt}/2)")
        if not done:
            return False
        self.log("  rebirth confirmed")
        if self.rb is not None:
            v = self.read_rebirths(1.0, changed=True) if self.rb_after_miss < 3 else None
            if v is not None:                             # the header updated to the new count
                self.rb_after_miss = 0
                self.set_rebirths(v)
            else:                                         # not shown yet - x10 is always +10
                self.rb_after_miss += 1
                self.set_rebirths(self.rb + 10, guessed=True)
        self.sleep(self.cfg["rebirth_delay"])
        self.ensure_auto()

        if not self.buy_upgrades():
            return False
        self.ensure_auto()
        return True

    def rebirth_tick(self):
        """Rebirth mode: one rebirth cycle (or a short wait for cash). False once 3 cycles in a row failed."""
        if self.cfg["potions_in_rebirth"] and self.cfg["potions"] and time.time() >= self.next_potion:
            self.potion_break()
            self.next_potion = time.time() + self.cfg["potion_every"]
        if self.cfg["use_cash"]:
            c = self.update_cash(force=True)
            if c is not None:
                if not self.batching and c >= self.target and self.affordable(c):
                    self.batching, self.batch_start, self.batch_n = True, c, 0
                if not self.batching or not self.affordable(c):
                    self.end_batch(c)
                    self.stage("cash", f"Waiting for cash  {fmt_cash(c)} / {fmt_cash(self.target)}")
                    if self.hud_state() == "buy":
                        self.log("  upgrades left to buy (HUD says Buy:) - buying them")
                        self.buy_upgrades()
                    self.ensure_auto()
                    self.sleep(1.0)
                    return True
        return self.run_cycle() != "stop"

    def both_tick(self):
        """Both mode: watch the shop; once the cash reaches the target, rebirth x10 until it
        can't afford another, then press E to reopen the shop. None = stop this window."""
        if time.time() - self.auto_checked > 3:
            self.auto_checked = time.time()
            self.ensure_auto()
        if self.upgrading:
            self.update_cash()
            return self.upgrade_tick()
        busy = self.potion_tick() if self.cfg["potions"] else False
        c = self.update_cash()
        hud = self.hud_state()
        if hud == "buy" and time.time() >= self.upg_resume:
            self.start_upgrading()
            return self.upgrade_tick()
        if c is None:
            return busy
        if c < self.target or not self.affordable(c) or hud == "next":
            self.post(status=f"Waiting for cash  {fmt_cash(c)} / {fmt_cash(self.target)}")
            return busy
        self.log(f"Cash {fmt_cash(c)} reached {fmt_cash(self.target)} - rebirthing x10 while affordable")
        self.batching, self.batch_start, self.batch_n = True, c, 0
        while True:
            if self.run_cycle() == "stop":
                self.end_batch(self.cash or 0)
                return None
            c = self.fresh_cash()
            hud = self.hud_state()
            if not self.affordable(c) or hud == "next":
                break
            if hud == "buy":                              # some upgrades still missing - buy them first
                self.buy_upgrades()
        self.end_batch(c if c is not None else (self.cash or 0))
        if hud in ("buy", "next"):                       # upgrades not all bought yet - keep at them
            self.start_upgrading()
            return True
        self.reopen_shop()
        return True

    def reopen_shop(self):
        keys = self.cfg["potions"]
        if not keys:
            return
        self.stage("shop", "Reopening the shop (E)")
        for _ in range(3):
            self.press_e()
            if self.poll(lambda r, b: any(self.potion_seen("potion_" + k, b) for k in keys), 2.5):
                self.last_visible = time.time()
                return
        self.log("  [!] shop didn't open after pressing E - stand next to Merlin's shop")

    def run_cycle(self):
        """One rebirth cycle with failure bookkeeping. Returns 'ok', 'fail' or 'stop'."""
        before = self.cash if self.cfg["use_cash"] and time.time() - self.cash_seen < 3 else None
        self.n += 1
        self.log(f"Cycle {self.n}")
        t0 = time.time()
        self.last_miss = (None, None)
        if self.cycle():
            took = time.time() - t0
            self.log(f"  cycle took {took:.2f}s")
            self.fails = 0
            self.ok_cycles += 1
            if self.batching:
                self.batch_n += 1
            self.post(rebirths=self.ok_cycles * 10)
            if self.rep:
                self.rep.cycle_ok(self.win, took)
            if before is not None:                     # learn what the upgrades cost per cycle
                after = self.fresh_cash(1.0)
                if after is not None:
                    upg = before - after - self.cfg["x10_cost"]
                    if 0 <= upg <= self.cfg["x10_cost"]:
                        self.q.put(("upcost", upg))
            return "ok"
        self.fails += 1
        key, shot = self.last_miss
        stuck = STAGE_LABELS.get(key, key)
        if self.fails >= 3:
            self.log("Stopping: 3 cycles in a row failed. Check the images in the debug folder.")
            self.post(status="Stopped - 3 failed cycles", state="stuck")
            if self.rep:
                self.rep.window_stopped(self.win, self.n, stuck, shot)
            return "stop"
        if self.rep:
            self.rep.cycle_failed(self.win, self.n, stuck, shot)
        self.sleep(1.5)
        return "fail"

    # ---------- potions
    def buy_pass(self, keys):
        """One look at the shop: buy every selected potion that has a green Buy button.
        Returns (potions bought, how many selected potions were visible)."""
        rgb, bgr = self.shot()
        bought = visible = 0
        for key in keys:
            name, tkey = POTION_NAMES[key], "potion_" + key
            box = self.potion_seen(tkey, bgr)
            if not box:
                continue
            visible += 1
            if time.time() < self.potion_cooldown.get(key, 0.0):
                continue
            for _ in range(MAX_BUYS):
                btn = find_buy_button(rgb, box)
                if not btn:
                    break
                bx, by, top = btn
                self.stage(tkey, f"Buying {name}")
                before = card_sig(rgb, box, top)
                self.click_at(bx, by)
                if self.has("potion_confirm"):
                    _, cb = self.locate("potion_confirm", 0.6, log_miss=False)
                    if cb:
                        self.click_at(*center(cb))
                ok = self.poll(lambda r, _b: sig_changed(card_sig(r, box, top), before), self.cfg["verify"])
                rgb, bgr = self.shot()
                if not ok:
                    self.potion_cooldown[key] = time.time() + 30
                    self.log(f"  [!] {name}: nothing changed after clicking buy (not enough cash?) - retrying in 30s")
                    if self.rep:
                        self.rep.buy_failed()
                    break
                bought += 1
                self.bought_total = getattr(self, "bought_total", 0) + 1
                self.post(potions=self.bought_total)
                self.log(f"  bought {name}")
                if self.rep:
                    self.rep.bought_one(self.win, key)
                box = self.potion_seen(tkey, bgr)
                if not box:
                    break
        return bought, visible

    def drink_pass(self, keys, budget):
        """Press Drink on every selected potion you own until its 'My potions' slot is gone
        (or `budget` seconds run out, so restocks still get bought). Returns how many were drunk."""
        if not self.cfg["drink"]:
            return 0
        end = time.time() + budget
        total = 0
        for key in keys:
            if time.time() >= end:
                break
            name, dkey = POTION_NAMES[key], "drink_" + key
            if not self.has(dkey):
                continue
            n, slow, finished = 0, 0, False
            while time.time() < end:
                rgb, bgr = self.shot()
                box = self.potion_seen(dkey, bgr)
                btn = find_drink_button(rgb, box) if box else None
                if not btn:
                    finished = True
                    break
                if n == 0:
                    self.stage(dkey, f"Drinking {name}")
                before = slot_sig(rgb, box)
                self.click_at(*btn)
                n += 1

                def updated(r, b, box=box, before=before):
                    nb = self.potion_seen(dkey, b)
                    return nb is None or nb[:2] != box[:2] or sig_changed(slot_sig(r, nb), before)

                # Wait for the count to drop before the next drink. Big stacks ("x1.30K") don't
                # visibly change per drink, so after 2 timeouts in a row switch to a short wait.
                if self.poll(updated, DRINK_FAST if slow >= 2 else DRINK_WAIT):
                    slow = 0
                else:
                    slow += 1
            if n:
                total += n
                self.log(f"  drank {n}x {name}" + (" - none left" if finished else " - more left, continuing"))
                if self.rep:
                    self.rep.drank(self.win, key, n)
        return total

    def potion_tick(self):
        """One look at the shop: buy what's in stock, drink for a few seconds.
        Returns True if anything was bought or drunk."""
        keys = self.cfg["potions"]
        self.stage("potions", "Watching shop")
        bought, visible = self.buy_pass(keys)
        drunk = self.drink_pass(keys, DRINK_BUDGET)
        now = time.time()
        if visible:
            self.last_visible, self.shop_warned = now, False
            if bought or drunk:
                self.idle_logged = False
            elif not self.idle_logged:
                self.log("  nothing to buy or drink right now - waiting for restock")
                self.idle_logged = True
        elif now - self.last_visible > 2:
            if self.has("shop_open") and now - self.last_open > 5:
                self.last_open = now
                _, box = self.locate("shop_open", 0.5, log_miss=False)
                if box:
                    self.log("  shop is closed - opening it")
                    self.click_box(box)
            elif self.cfg["shop_key"] and now - self.last_e > 4:
                self.log("  shop is closed - pressing E")
                self.press_e()
            elif not self.cfg["shop_key"] and not self.shop_warned:
                self.log("  [!] can't see any selected potion - open Merlin's shop")
                self.shop_warned = True
        return bool(bought or drunk)

    def potion_break(self):
        """During the rebirth loop: open the shop, buy what's in stock, close it again."""
        keys = self.cfg["potions"]
        if not self.has("shop_open"):
            self.warn_once("no_open", "  [!] potion check skipped: capture the 'Open shop' button first (Potions tab)")
            return
        self.stage("shop_open", "Opening potion shop")
        _, box = self.locate("shop_open", 2.0)
        if not box:
            return
        self.click_box(box)
        has_close = self.has("shop_close")

        def shop_up(rgb, bgr):
            if any(self.potion_seen("potion_" + k, bgr) for k in keys):
                return True
            return has_close and bool(self.seen("shop_close", bgr))

        if not self.poll(shop_up, 3.0):
            self.log("  [!] potion shop didn't open")
            return
        bought, _ = self.buy_pass(keys)
        drunk = self.drink_pass(keys, DRINK_BUDGET_REBIRTH)
        self.log(f"  potion check done - bought {bought}, drank {drunk}")
        if not has_close:
            self.warn_once("no_close", "  [!] capture the shop's Close (X) button so the macro can close it")
            return
        self.stage("shop_close", "Closing potion shop")
        for _ in range(2):
            _, cb = self.locate("shop_close", 1.5, log_miss=False)
            if not cb:
                break
            self.click_box(cb)
            if self.poll(lambda r, b: not self.seen("shop_close", b), 1.5):
                break


# ---------------------------------------------------------------- controller (the glass UI's engine)
MODE_HELP = {
    "rebirth": "Rebirths x10 over and over. With the cash rules on (Rebirth page) it waits until you can afford it.",
    "potions": "Watches Merlin's shop, buys the potions you picked and drinks them. Presses E if the shop closes.",
    "both": "Watches the shop and buys potions. When your cash hits the target it rebirths x10 until it can't "
            "afford another, then presses E to reopen the shop. Stand next to Merlin.",
}
MODE_LABELS = {"rebirth": "Rebirth", "potions": "Potions", "both": "Both"}
LAYOUT_LABELS = {"single": "One Roblox", "dual": "Two side by side", "triple": "Three side by side"}
LUCK_PER_X10 = 2.5            # +0.25 luck per rebirth (x2061 -> x2063.5 per x10)
F_UI_B = "Segoe UI Semibold"
CALC_KEYS = ("n", "reb", "spent", "left", "luck", "need")


class App:
    """Settings, Roblox window monitor, button captures and the macro worker. It has no window of its
    own: glass_ui.py shows everything. `root` is a hidden tk root - tk variables, timers and the
    full-screen capture overlay run on it. glass_ui sets hide_ui / show_ui so the page gets out of
    the game's way while capturing and running."""

    def __init__(self, root):
        self.root = root
        self.hide_ui = lambda: None
        self.show_ui = lambda: None

        self.q = queue.Queue()
        self.stop_event = threading.Event()
        self.worker = None
        self.run_hwnds = None          # while running: the Roblox windows the run started with
        self.closing = False
        self.lit = None              # the button the macro is on right now (highlighted in the UI)
        self.running_mode = None
        self.accounts = {}           # name -> {"hwnd","cash","raw","status","state","rebirths","potions","small"}
        self.income = {}             # name -> [(t, cash)] for a live $/hour estimate
        self.logs = collections.deque(maxlen=500)
        self.log_n = 0
        self._save_job = None
        self.calc = {k: "—" for k in CALC_KEYS}
        self.calc_note = ""
        self.calc_back = "—"
        self.glyph_info = ""
        self.cash_reader_text = "Looking for Roblox windows..."
        self.debug_info = ""

        self.vars = {k: tk.StringVar(value=d) for k, _, d in SETTINGS}
        self.click_method = tk.StringVar(value="SendInput" if IS_WIN else "pyautogui")
        self.potion_vars = {k: tk.BooleanVar(value=False) for k, _, _ in POTIONS}
        self.potions_in_rebirth = tk.BooleanVar(value=False)
        self.drink_after = tk.BooleanVar(value=True)
        self.shop_key = tk.BooleanVar(value=True)
        self.ref_sizes = {"dual": list(REF_SIZE), "single": None, "triple": None}   # window size each layout's pictures fit
        self.layout = tk.StringVar(value="dual")
        self.mode = tk.StringVar(value="both")
        self.use_cash = tk.BooleanVar(value=True)
        self.target = tk.StringVar(value="500B")
        self.acct_targets = {n: tk.StringVar(value="") for n in ("W1", "W2")}   # blank = use self.target
        self.reserve = tk.StringVar(value="0")
        self.x10_cost = tk.StringVar(value="57.8B")
        self.upcost = tk.StringVar(value="3B")
        self.calc_cash = tk.StringVar(value="744B")
        self.calc_luck = tk.StringVar(value="2061")
        self.calc_earn = tk.StringVar(value="")
        self.calc_n = tk.StringVar(value="10")
        self.teach_text = tk.StringVar(value="")
        self.reporter = None
        self.debug_rec = None
        self.debug_on = tk.BooleanVar(value=True)
        self.wh_url = tk.StringVar(value="")
        self.wh_ping = tk.StringVar(value="")
        self.wh_every = tk.StringVar(value="10")
        self.wh_buys = tk.BooleanVar(value=True)
        self.wh_progress = tk.BooleanVar(value=True)
        self.wh_alerts = tk.BooleanVar(value=True)
        self.stage_var = tk.StringVar(value="Idle")
        self.glyphs = load_glyphs()
        self.rb_glyphs = load_glyphs(REBIRTH_GLYPH_DIR)
        self._load_settings()
        set_layout(self.layout.get())

        self._calc()
        self._update_glyph_info()
        self._update_debug_info()

        watch = (list(self.potion_vars.values()) + list(self.vars.values()) +
                 [self.potions_in_rebirth, self.drink_after, self.shop_key, self.use_cash, self.target, self.debug_on,
                  *self.acct_targets.values(), self.click_method,
                  self.reserve, self.x10_cost, self.upcost, self.calc_luck, self.wh_url, self.wh_ping,
                  self.wh_every, self.wh_buys, self.wh_progress, self.wh_alerts])
        for v in watch:
            v.trace_add("write", lambda *a: self._save_soon())
        for v in (self.calc_cash, self.calc_luck, self.calc_earn, self.calc_n, self.reserve, self.x10_cost,
                  self.upcost):
            v.trace_add("write", lambda *a: self._calc())

        keyboard.add_hotkey(STOP_KEY, lambda: self.q.put(("cmd", "stop")))
        keyboard.add_hotkey(START_KEY, lambda: self.q.put(("cmd", "start")))
        threading.Thread(target=self._monitor, daemon=True).start()
        root.after(100, self._poll)

    # ---------- settings file
    def _load_settings(self):
        try:
            with open(SETTINGS_FILE, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return
        for k, v in data.get("settings", {}).items():
            if k in self.vars:
                self.vars[k].set(str(v))
        for k, v in data.get("potions", {}).items():
            if k in self.potion_vars:
                self.potion_vars[k].set(bool(v))
        if data.get("click_method") in ("SendInput", "pyautogui"):
            self.click_method.set(data["click_method"])
        self.potions_in_rebirth.set(bool(data.get("potions_in_rebirth", False)))
        self.drink_after.set(bool(data.get("drink_after", True)))
        self.shop_key.set(bool(data.get("shop_key", True)))
        self.debug_on.set(bool(data.get("debug", True)))
        if isinstance(data.get("ref_size"), list) and len(data["ref_size"]) == 2:
            self.ref_sizes["dual"] = [int(v) for v in data["ref_size"]]
        for lay in ("single", "triple"):
            ref = data.get("ref_size_" + lay)
            if isinstance(ref, list) and len(ref) == 2:
                self.ref_sizes[lay] = [int(v) for v in ref]
        wh = data.get("webhook", {})
        self.wh_url.set(str(wh.get("url", "")))
        self.wh_ping.set(str(wh.get("ping", "")))
        self.wh_every.set(str(wh.get("every", "10")))
        self.wh_buys.set(bool(wh.get("buys", True)))
        self.wh_progress.set(bool(wh.get("progress", True)))
        self.wh_alerts.set(bool(wh.get("alerts", True)))
        if data.get("layout") in LAYOUT_DIRS:
            self.layout.set(data["layout"])
        if data.get("mode") in MODE_LABELS:
            self.mode.set(data["mode"])
        cash = data.get("cash", {})
        self.use_cash.set(bool(cash.get("use", True)))
        for n, v in cash.get("targets", {}).items():
            if n in self.acct_targets:
                self.acct_targets[n].set(str(v))
        for var, key in ((self.target, "target"), (self.reserve, "reserve"), (self.x10_cost, "x10_cost"),
                         (self.upcost, "upgrades"), (self.calc_luck, "luck")):
            if key in cash:
                var.set(str(cash[key]))

    def _save_soon(self):
        if self._save_job:
            self.root.after_cancel(self._save_job)
        self._save_job = self.root.after(600, self._save_settings)

    def _save_settings(self):
        self._save_job = None
        data = {
            "settings": {k: v.get() for k, v in self.vars.items()},
            "potions": {k: v.get() for k, v in self.potion_vars.items()},
            "click_method": self.click_method.get(),
            "potions_in_rebirth": self.potions_in_rebirth.get(),
            "drink_after": self.drink_after.get(),
            "shop_key": self.shop_key.get(),
            "debug": self.debug_on.get(),
            "ref_size": self.ref_sizes["dual"],
            "ref_size_single": self.ref_sizes["single"],
            "ref_size_triple": self.ref_sizes["triple"],
            "layout": self.layout.get(),
            "mode": self.mode.get(),
            "cash": {"use": self.use_cash.get(), "target": self.target.get(),
                     "targets": {n: v.get().strip() for n, v in self.acct_targets.items()}, "reserve": self.reserve.get(),
                     "x10_cost": self.x10_cost.get(), "upgrades": self.upcost.get(), "luck": self.calc_luck.get()},
            "webhook": {"url": self.wh_url.get().strip(), "ping": self.wh_ping.get().strip(),
                        "every": self.wh_every.get(), "buys": self.wh_buys.get(),
                        "progress": self.wh_progress.get(), "alerts": self.wh_alerts.get()},
        }
        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except OSError:
            pass

    # ---------- layout / mode / debug folder
    def open_debug(self):
        os.makedirs(DEBUG_ROOT, exist_ok=True)
        target = self.debug_rec.dir if self.debug_rec else DEBUG_ROOT
        try:
            os.startfile(target)
        except (OSError, AttributeError):
            self.log_msg(f"Debug folder: {target}")

    def _update_debug_info(self):
        try:
            runs = [d for d in os.listdir(DEBUG_ROOT) if os.path.isdir(os.path.join(DEBUG_ROOT, d))]
            size = sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fs in os.walk(DEBUG_ROOT) for f in fs)
            self.debug_info = f"{len(runs)} recorded run{'s' if len(runs) != 1 else ''}  ·  {size / 1e6:.0f} MB"
        except OSError:
            self.debug_info = "no runs recorded yet"

    def _set_layout(self, lay):
        if lay == self.layout.get() or lay not in LAYOUT_DIRS:
            return
        if self._busy():
            self.log_msg("Stop the macro before switching layout.")
            return
        self.layout.set(lay)
        set_layout(lay)
        self._save_settings()
        where = os.path.relpath(LAYOUT_DIRS[lay], BASE_DIR)
        self.log_msg(f"Layout: {LAYOUT_NAMES[lay]} - using the pictures in the {where} folder. "
                     "Captures now save there too.")

    def arrange_windows(self, hwnds):
        """Put the picked Roblox windows side by side (or one full screen) and switch the layout."""
        if self._busy():
            self.log_msg("Stop the macro before arranging windows.")
            return
        hwnds = [int(h) for h in hwnds][:3]
        if not hwnds:
            return
        rects = arrange_roblox(hwnds, self.log_msg)
        lay = {1: "single", 2: "dual", 3: "triple"}[len(hwnds)]
        if lay != self.layout.get():
            self._set_layout(lay)
        ref = self.ref_sizes.get(lay)
        got = next((r for r in rects if r), None)
        if ref and got and (abs(got[2] - ref[0]) > 2 or abs(got[3] - ref[1]) > 2):
            self.log_msg(f"[!] The windows are now {got[2]}x{got[3]} but your '{LAYOUT_LABELS[lay]}' pictures "
                         f"came from {ref[0]}x{ref[1]} windows - test them, and capture again any that aren't found.")
        elif lay == "triple" and not ref:
            self.log_msg("Three side by side starts with your two-side-by-side pictures. Test them on the "
                         "Rebirth and Potions pages - any that aren't found, capture again (saved to images/three).")

    def _set_mode(self, mode):
        if mode not in MODE_LABELS:
            return
        if self._busy():
            self.log_msg("Stop the macro before switching mode.")
            return
        self.mode.set(mode)
        self._save_settings()

    # ---------- calculator
    def _calc(self, *_):
        cash = parse_amount(self.calc_cash.get())
        res = parse_amount(self.reserve.get()) or 0.0
        cost = parse_amount(self.x10_cost.get())
        up = parse_amount(self.upcost.get()) or 0.0
        try:
            luck = float(self.calc_luck.get().strip().lstrip("xX") or 0)
        except ValueError:
            luck = 0.0
        earn = parse_amount(self.calc_earn.get())
        live = False
        if earn is None:
            rates = [r for r in (self._income_rate(n) for n in self.accounts) if r]
            if rates:
                earn, live = sum(rates) / len(rates), True
        if cash is None or not cost:
            self.calc = {k: "—" for k in CALC_KEYS}
            self.calc_note = "Enter your cash and the x10 cost (e.g. 744B and 57.8B)."
            self.calc_back = "—"
            return
        step = cost + up
        n = int((cash - res - cost) // step) + 1 if cash - res >= cost else 0
        left = cash - n * step
        need = max(res + cost - left, 0.0)
        self.calc = {"n": f"{n:,}", "reb": f"{n * 10:,}", "spent": fmt_cash(n * step),
                     "left": fmt_cash(max(left, 0)),
                     "luck": f"x{luck + n * LUCK_PER_X10:,.1f}".replace(".0", "") if luck else "—",
                     "need": f"+{fmt_cash(need)}"}
        note = (f"Each x10 = {fmt_cash(cost)} rebirth + about {fmt_cash(up)} of upgrades.  "
                f"Luck goes up {LUCK_PER_X10:g} per x10.")
        if earn:
            note += (f"\nAt {fmt_cash(earn)}/hour{' (live estimate)' if live else ''} the next x10 is about "
                     f"{_dur(need / earn * 3600)} away.")
        self.calc_note = note
        try:
            want = max(int(float(self.calc_n.get())), 1)
            self.calc_back = fmt_cash(res + cost + (want - 1) * step)
        except ValueError:
            self.calc_back = "—"

    def _income_rate(self, name):
        """$/hour from rises in the cash over the last 10 minutes (rebirth drops are ignored)."""
        pts = self.income.get(name, [])
        if len(pts) < 2 or pts[-1][0] - pts[0][0] < 20:
            return None
        gain = sum(max(b[1] - a[1], 0) for a, b in zip(pts, pts[1:]))
        return gain / (pts[-1][0] - pts[0][0]) * 3600

    def _note_cash(self, name, v):
        pts = self.income.setdefault(name, [])
        now = time.time()
        pts.append((now, v))
        while pts and now - pts[0][0] > 600:
            pts.pop(0)

    # ---------- accounts
    def _monitor(self):
        """Every ~1.5s: find Roblox windows, read their cash, make thumbnails."""
        grab, _ = make_grabber()
        while not self.closing:
            try:
                wins = roblox_windows()
                pinned = self.run_hwnds if self._busy() else None
                if pinned:
                    wins = [(h, client_rect(h)) for h in pinned]       # keep the slots so W numbers stay put
                multi = len(wins) > 1 or bool(pinned and len(pinned) > 1)
                out = []
                for i, (hwnd, rect) in enumerate(wins[:4]):
                    if rect is None:                       # minimised/closed mid-run
                        continue
                    x, y, w, h = rect
                    bgr = grab((x, y, w, h))
                    rx0, ry0, rx1, ry1 = cash_roi(w, h)
                    v, text = read_cash(np.ascontiguousarray(bgr[ry0:ry1, rx0:rx1, ::-1]), self.glyphs,
                                        f"W{i + 1}" if multi else "Roblox")
                    small = cv2.resize(bgr, (max(w // 6, 1), max(h // 6, 1)), interpolation=cv2.INTER_AREA)
                    bx0, by0, bx1, by1 = rebirth_roi(w, h)
                    rb = read_rebirth(np.ascontiguousarray(bgr[by0:by1, bx0:bx1, ::-1]), self.rb_glyphs)
                    out.append((f"W{i + 1}" if multi else "Roblox", hwnd, v, text, small, rb))
                self.q.put(("monitor", out))
            except Exception:  # noqa - a window closing mid-grab etc.
                pass
            time.sleep(1.5)

    def _on_monitor(self, found):
        names = [f[0] for f in found]
        for name in list(self.accounts):
            if name not in names:
                self.accounts.pop(name)
        running = self._busy()
        for name, hwnd, cash, raw, small, rb in found:
            a = self.accounts.setdefault(name, {"status": "Idle", "state": "idle", "rebirths": 0, "potions": 0})
            a.update(hwnd=hwnd, raw=raw, small=small, cash_now=cash)
            if rb is not None and not running and rb >= a.get("rb", 0):
                a["rb"] = rb                          # only when idle - while running the macro reports it
            if cash is not None:
                a["cash"], a["cash_t"] = cash, time.time()
                self._note_cash(name, cash)
            if not running:
                a["state"] = "idle"
        self._update_cash_reader()
        self._update_glyph_info()

    def _on_acct(self, name, info):
        a = self.accounts.setdefault(name, {"status": "", "state": "run", "rebirths": 0, "potions": 0})
        a.update(info)
        if "cash" in info:
            a["cash_t"] = time.time()
            self._note_cash(name, info["cash"])
        if "status" in info and "state" not in info:
            a["state"] = "wait" if info["status"].startswith("Waiting") else "run"

    def _focus_account(self, name):
        a = self.accounts.get(name)
        if a and IS_WIN and a.get("hwnd"):
            _user32.SetForegroundWindow(a["hwnd"])

    def _use_cash(self, name):
        a = self.accounts.get(name, {})
        if a.get("cash") is not None:
            self.calc_cash.set(fmt_cash(a["cash"]).lstrip("$"))

    # ---------- cash reader
    def _update_glyph_info(self):
        allg = _merge_db(self.glyphs, CASH.auto)
        known = sorted(allg)
        digits = [d for d in "0123456789" if d not in allg]
        txt = "Knows:  " + " ".join(k for k in known if k != "$") + "   ($ and . too)"
        n_auto = sum(len(v) for v in CASH.auto.values())
        txt += f"\nLearns new window sizes and suffixes by itself ({n_auto} learned so far, in images/glyphs_auto)."
        if digits:
            txt += f"\nMissing digits: {' '.join(digits)} - teach them when they show up."
        self.glyph_info = txt

    def _update_cash_reader(self):
        if not self.accounts:
            self.cash_reader_text = "No visible Roblox window. " + skipped_roblox_note()
            return
        parts = []
        for n in sorted(self.accounts):
            a = self.accounts[n]
            v = a.get("cash_now")
            parts.append(f"{n}:  {fmt_cash(v)}" if v is not None else f"{n}:  can't read  (sees '{a.get('raw', '')}')")
        self.cash_reader_text = "Reading now  →  " + "      ".join(parts)

    def teach_cash(self):
        label = self.teach_text.get().strip()
        if parse_amount(label) is None:
            self.log_msg("[!] Type the cash exactly as W1 shows it, e.g. $1.05T")
            return
        wins = roblox_windows()
        if not wins:
            self.log_msg("[!] No visible Roblox window. " + skipped_roblox_note())
            return
        _, (x, y, w, h) = wins[0]
        grab, _ = make_grabber()
        rx0, ry0, rx1, ry1 = cash_roi(w, h)
        bgr = grab((x + rx0, y + ry0, rx1 - rx0, ry1 - ry0))
        ok, msg = teach_glyphs(np.ascontiguousarray(bgr[:, :, ::-1]), label)
        self.log_msg(("Cash reader: " if ok else "[!] Cash reader: ") + msg)
        if ok:
            self.glyphs = load_glyphs()
            self._update_glyph_info()
            self.teach_text.set("")

    # ---------- log
    def log_msg(self, msg):
        if self.debug_rec:
            self.debug_rec.log(msg)
        self.logs.append((self.log_n, msg))
        self.log_n += 1

    def highlight(self, key):
        self.lit = key

    # ---------- queue from worker/hotkey threads
    def _poll(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    self.log_msg(val)
                elif kind == "stage":
                    self.stage_var.set(val[1])
                    self.highlight(val[0])
                elif kind == "acct":
                    self._on_acct(*val)
                elif kind == "monitor":
                    self._on_monitor(val)
                elif kind == "upcost":
                    cur = parse_amount(self.upcost.get())
                    new = val if cur is None else cur * 0.7 + val * 0.3
                    self.upcost.set(fmt_cash(new).lstrip("$"))
                elif kind == "done":
                    self.running_mode = None
                    if self.debug_rec:
                        self.debug_rec.close()
                        self._update_debug_info()
                    self.show_ui()
                    self.stage_var.set("Stopped")
                    self.highlight(None)
                    for a in self.accounts.values():
                        a["state"], a["status"] = "idle", "Idle"
                elif kind == "cmd":
                    if callable(val):                       # from the glass UI
                        val()
                    elif val == "stop":
                        self.stop()
                    elif val == "start":
                        self.start()
        except queue.Empty:
            pass
        if not self.closing:
            self.root.after(100, self._poll)

    # ---------- capturing
    def _busy(self):
        return self.worker is not None and self.worker.is_alive()

    def start_capture(self, key):
        if self._busy():
            self.log_msg("Stop the macro before capturing.")
            return
        try:
            delay = int(float(self.vars["capture_delay"].get()))
        except ValueError:
            delay = 3
        self.log_msg(f"Capturing {key} in {delay}s - get the button on screen in the game.")
        self._countdown(key, delay)

    def _countdown(self, key, n):
        if n > 0:
            self.stage_var.set(f"Capturing '{key}' in {n}...")
            self.root.after(1000, lambda: self._countdown(key, n - 1))
        else:
            self.stage_var.set("Idle")
            self.hide_ui()
            self.root.after(450, lambda: self._grab(key))

    def _grab(self, key):
        shot = pyautogui.screenshot()
        top = tk.Toplevel(self.root)
        top.attributes("-fullscreen", True)
        top.attributes("-topmost", True)
        top.config(cursor="crosshair")
        w, h = shot.size
        canvas = tk.Canvas(top, width=w, height=h, highlightthickness=0, bg=BG)
        canvas.pack(fill="both", expand=True)
        photo = ImageTk.PhotoImage(shot)
        canvas.photo = photo
        canvas.create_image(0, 0, anchor="nw", image=photo)
        canvas.create_rectangle(w // 2 - 260, 10, w // 2 + 260, 46, fill=BG, outline=PURPLE)
        canvas.create_text(w // 2, 28, fill=TEXT, font=(F_UI_B, 13),
                           text=f"Drag a box over:  {key}      (Esc to cancel)")

        state = {"x0": 0, "y0": 0, "rect": None}

        def finish(cropped=None, where=None):
            top.destroy()
            self.show_ui()
            if cropped is not None:
                cropped.save(save_path(key))
                self.log_msg(f"Saved {key}.png ({cropped.size[0]}x{cropped.size[1]})")
                self._note_capture_window(where)
            else:
                self.log_msg(f"Capture of {key} cancelled.")

        def on_press(e):
            state["x0"], state["y0"] = e.x, e.y
            if state["rect"]:
                canvas.delete(state["rect"])
            state["rect"] = canvas.create_rectangle(e.x, e.y, e.x, e.y, outline=PURPLE_HI, width=2)

        def on_drag(e):
            canvas.coords(state["rect"], state["x0"], state["y0"], e.x, e.y)

        def on_release(e):
            x0, x1 = sorted((state["x0"], e.x))
            y0, y1 = sorted((state["y0"], e.y))
            if x1 - x0 < 5 or y1 - y0 < 5:
                canvas.delete(state["rect"])
                return
            finish(shot.crop((x0, y0, x1, y1)), ((x0 + x1) // 2, (y0 + y1) // 2))

        canvas.bind("<ButtonPress-1>", on_press)
        canvas.bind("<B1-Motion>", on_drag)
        canvas.bind("<ButtonRelease-1>", on_release)
        top.bind("<Escape>", lambda e: finish(None))
        top.focus_force()

    def _note_capture_window(self, where):
        """Remember the size of the Roblox window a picture came from - pictures only match
        windows of the same size, because the game scales its menus with the window."""
        if not where:
            return
        for _, (x, y, w, h) in roblox_windows():
            if x <= where[0] < x + w and y <= where[1] < y + h:
                lay = self.layout.get()
                ref = self.ref_sizes[lay]
                sw = _user32.GetSystemMetrics(0) if IS_WIN else 99999
                n = LAYOUT_COUNT[lay]
                if n > 1 and w > sw // n + 20:
                    self.log_msg(f"[!] That came from a {w}x{h} window - too big for '{LAYOUT_LABELS[lay]}'. "
                                 "Use Arrange windows on Home to lay them out, then capture again.")
                elif ref is None:
                    self.ref_sizes[lay] = [w, h]          # first picture for this layout sets its size
                    self._save_settings()
                elif abs(w - ref[0]) > 2 or abs(h - ref[1]) > 2:
                    self.log_msg(f"[!] This window is {w}x{h} but your other '{LAYOUT_NAMES[lay]}' pictures "
                                 f"came from a {ref[0]}x{ref[1]} window - this one won't match. Resize Roblox "
                                 "to that size and capture again.")
                return

    # ---------- testing a single button
    def test_find(self, key, slot_key=None):
        keys = [k for k in (key, slot_key) if k and os.path.exists(img_path(k))]
        if not keys:
            self.log_msg(f"No image captured for {key} yet.")
            return
        self.log_msg(f"Testing {' + '.join(keys)} in 3s - put the game in the right state...")
        conf, edge_conf = self._num("conf", 0.8), self._num("edge_conf", 0.62)

        def run():
            time.sleep(3)
            grab, _ = make_grabber()
            wins = roblox_windows()
            if self.layout.get() == "single":
                wins = focused_roblox(wins)
            areas = [(f"[W{i + 1}] " if len(wins) > 1 else "", r) for i, (_, r) in enumerate(wins)] or [("", None)]
            for label, region in areas:
                bgr = grab(region)
                rgb = bgr[:, :, ::-1]
                for k in keys:
                    strict = k.startswith(("potion_", "drink_"))
                    tpl = cv2.imread(img_path(k))
                    if strict:
                        box, score, method = best_match(bgr, tpl, max(conf, POTION_CONF), 2.0, POTION_DIFF)
                    else:
                        box, score, method = best_match(bgr, tpl, conf, edge_conf)
                    if not box:
                        self.q.put(("log", f"  {label}NOT found {k} (best score {score:.2f})"))
                        continue
                    msg = f"  {label}FOUND {k} via {method} (score {score:.2f})"
                    if k.startswith("potion_"):
                        btn = find_buy_button(rgb, box)
                        msg += " - in stock" if btn else " - sold out / no green buy button"
                    elif k.startswith("drink_"):
                        btn = find_drink_button(rgb, box)
                        msg += " - Drink button found" if btn else " - [!] no Drink button below it"
                    self.q.put(("log", msg))

        threading.Thread(target=run, daemon=True).start()

    def test_webhook(self):
        url = self.wh_url.get().strip()
        if not valid_webhook(url):
            self.log_msg("[!] That doesn't look like a Discord webhook URL (https://discord.com/api/webhooks/...).")
            return
        self._save_settings()
        self.log_msg("Sending a test message to the webhook...")
        threading.Thread(target=send_test_webhook,
                         args=(url, self.wh_ping.get(), lambda m: self.q.put(("log", m))), daemon=True).start()

    # ---------- running
    @staticmethod
    def _float(var, default):
        try:
            return float(var.get())
        except ValueError:
            return default

    def _num(self, key, default):
        try:
            return float(self.vars[key].get())
        except ValueError:
            return default

    def _cfg(self):
        selected = [k for k, _, _ in POTIONS if self.potion_vars[k].get()]
        return {
            "conf": self._num("conf", 0.8),
            "edge_conf": self._num("edge_conf", 0.62),
            "step_delay": self._num("step_delay", 0.0),
            "rebirth_delay": self._num("rebirth_delay", 0.0),
            "timeout": self._num("timeout", 5),
            "hover": self._num("hover", 0.03),
            "hold": self._num("hold", 0.03),
            "verify": self._num("verify", 1.5),
            "potion_every": max(self._num("potion_every", 120), 5),
            "potion_scan": max(self._num("potion_scan", 0.3), 0.05),
            "method": self.click_method.get(),
            "potions": [k for k in selected if os.path.exists(img_path("potion_" + k))],
            "potions_in_rebirth": self.potions_in_rebirth.get(),
            "drink": self.drink_after.get(),
            "shop_key": self.shop_key.get(),
            "layout": self.layout.get(),
            "ref_size": self.ref_sizes[self.layout.get()],
            "fit_windows": self.layout.get() in ("dual", "triple"),
            "use_cash": self.use_cash.get(),
            "target": parse_amount(self.target.get()) or 0.0,
            "targets": {n: parse_amount(v.get()) for n, v in self.acct_targets.items()
                        if v.get().strip() and parse_amount(v.get()) is not None},
            "reserve": parse_amount(self.reserve.get()) or 0.0,
            "x10_cost": parse_amount(self.x10_cost.get()) or 0.0,
            "glyphs": dict(self.glyphs),
            "rb_glyphs": dict(self.rb_glyphs),
            "debug": self.debug_on.get(),
            "webhook": self.wh_url.get().strip(),
            "wh_opts": {"buys": self.wh_buys.get(), "progress": self.wh_progress.get(),
                        "alerts": self.wh_alerts.get(), "every": max(self._float(self.wh_every, 10), 1),
                        "ping": self.wh_ping.get()},
        }, selected

    def _missing_potion_images(self, selected):
        missing = [POTION_NAMES[k] for k in selected if not os.path.exists(img_path("potion_" + k))]
        if missing:
            self.log_msg("[!] skipping (no image captured): " + ", ".join(missing))

    def start(self):
        if self._busy():
            return
        mode = self.mode.get()
        cfg, selected = self._cfg()
        if mode in ("rebirth", "both"):
            missing = [label for key, label, req in STAGES if req and not os.path.exists(img_path(key))]
            if missing:
                self.log_msg("Capture these first (Rebirth page): " + ", ".join(missing))
                return
        if mode == "both" or (mode == "rebirth" and cfg["use_cash"]):
            bad = [n for n, v in self.acct_targets.items() if v.get().strip() and parse_amount(v.get()) is None]
            if bad:
                self.log_msg(f"[!] Can't read the target for {', '.join(bad)} - use something like 500B or 1.2T.")
                return
            if not cfg["x10_cost"] or parse_amount(self.target.get()) is None:
                self.log_msg("[!] Fill in 'Start rebirthing at' and 'x10 rebirth cost' on the Rebirth page.")
                return
            if any(d not in self.glyphs for d in "0123456789$"):
                self.log_msg("[!] The cash reader doesn't know every digit yet - it can't rebirth until it can "
                             "read the cash. Teach missing digits in Settings > Cash reader.")
        if mode == "potions" or mode == "both":
            if selected:
                self._missing_potion_images(selected)
            if mode == "potions" and not cfg["potions"]:
                self.log_msg("Toggle on (and capture) at least one potion on the Potions page first.")
                return
            if mode == "both" and not cfg["potions"]:
                self.log_msg("[!] No potions selected - Both mode will only rebirth when the cash allows.")
        elif cfg["potions_in_rebirth"]:
            self._missing_potion_images(selected)
        self._save_settings()
        self.stop_event.clear()
        self.running_mode = MODE_NAMES[mode]
        self.log_msg(f"Starting {MODE_NAMES[mode].lower()} in 3s - switch to the game. {STOP_KEY.upper()} stops.")
        self.worker = threading.Thread(target=self._work, args=(mode, cfg), daemon=True)
        self.worker.start()
        # the macro reads the screen, so get the UI off the game (it comes back when stopped)
        self.root.after(300, self.hide_ui)

    def _work(self, mode, cfg):
        log = lambda m: self.q.put(("log", m))
        rep, reason = None, "Stopped by you"
        self.reporter = None
        self.debug_rec = None
        if cfg["debug"]:
            try:
                self.debug_rec = DebugRec(mode, cfg)
                log(f"Debug recording on - saving to {os.path.relpath(self.debug_rec.dir, BASE_DIR)}")
            except OSError as e:
                log(f"  [!] couldn't start debug recording: {e!r}")
        if valid_webhook(cfg["webhook"]):
            rep = self.reporter = Reporter(cfg["webhook"], cfg["wh_opts"], log)
        elif cfg["webhook"]:
            log("  [!] webhook URL doesn't look right - not sending to Discord")
        try:
            grab, grab_name = make_grabber()
            single = cfg["layout"] == "single"
            wins = roblox_windows()
            if single:
                log("Click into the Roblox window you want to use...")
                if self.stop_event.wait(3):
                    raise Stopped
                wins = focused_roblox(roblox_windows())
            elif wins and cfg["fit_windows"] and cfg["ref_size"] and fit_windows(wins, *cfg["ref_size"], log):
                time.sleep(1.0)                                # let the game re-layout its menus
                wins = roblox_windows()
            self.run_hwnds = None
            if not wins:
                log(f"No visible Roblox window - using the whole screen. (screenshots via {grab_name})")
                if skipped_roblox_note():
                    log("  " + skipped_roblox_note())
                engines = [Engine(self, cfg, grab)]
            else:
                multi = len(wins) > 1
                engines = [Engine(self, cfg, grab, h, f"[W{i + 1}] " if multi else "")
                           for i, (h, _) in enumerate(wins)]
                self.run_hwnds = [h for h, _ in wins]
                if skipped_roblox_note():
                    log("  " + skipped_roblox_note())
                log(f"Layout: {LAYOUT_NAMES[cfg['layout']]}. Found {len(wins)} Roblox window{'s' if multi else ''}"
                    + (" - taking turns between them (W1 = leftmost)" if multi else "")
                    + f". (screenshots via {grab_name})")
                rw, rh = cfg["ref_size"] or (0, 0)
                for i, (_, (x, y, w, h)) in enumerate(wins):
                    if rw and (abs(w - rw) > 2 or abs(h - rh) > 2):
                        log(f"  [!] {'W%d' % (i + 1) if multi else 'The Roblox window'} is {w}x{h} but the pictures "
                            f"are for a {rw}x{rh} window - buttons may not be found there. "
                            "Make all Roblox windows the same size.")
                rects = [r for _, r in wins]
                for i in range(len(rects)):
                    for j in range(i + 1, len(rects)):
                        a, b = rects[i], rects[j]
                        if a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]:
                            log(f"  [!] Roblox windows W{i + 1} and W{j + 1} overlap - put them side by side, "
                                "the macro can only see what's on screen")
            if rep:
                labels = [e.win for e in engines] if wins else []
                watch = cfg["potions"] if (mode in ("potions", "both") or cfg["potions_in_rebirth"]) else []
                rep.start(mode, cfg["layout"], labels, watch)
            if mode in ("potions", "both") and cfg["potions"]:
                keys = cfg["potions"]
                log("Watching the shop for: " + ", ".join(POTION_NAMES[k] for k in keys))
                no_slot = [POTION_NAMES[k] for k in keys if not os.path.exists(img_path("drink_" + k))]
                if cfg["drink"] and no_slot:
                    log("  [!] can't drink (no Slot captured yet): " + ", ".join(no_slot))
            if mode == "both" or (mode == "rebirth" and cfg["use_cash"]):
                per = "".join(f", {n} from {fmt_cash(v)}" for n, v in sorted(cfg["targets"].items()))
                log(f"Cash rules: rebirth x10 from {fmt_cash(cfg['target'])}{per}, keep {fmt_cash(cfg['reserve'])}, "
                    f"x10 costs {fmt_cash(cfg['x10_cost'])}")
            if not single:
                engines[0].sleep(3)
            active = list(engines)
            while active:
                busy = ran = False
                for e in list(active):
                    if not e.refresh_region():
                        if e.hwnd and not _user32.IsWindow(e.hwnd):
                            e.log("window closed - dropping it")
                            active.remove(e)
                        continue  # minimised: skip it this round
                    ran = True
                    e.maybe_snapshot()
                    if mode == "rebirth":
                        if not e.rebirth_tick():
                            active.remove(e)
                    elif mode == "both":
                        res = e.both_tick()
                        if res is None:
                            active.remove(e)
                        busy |= bool(res)
                    else:
                        busy |= e.potion_tick()
                    if not active:
                        reason = "Every window stopped after 3 failed cycles in a row"
                if not ran:
                    engines[0].sleep(0.5)       # every window minimised - wait for one to come back
                elif mode != "rebirth" and not busy:
                    engines[0].sleep(cfg["potion_scan"])
        except Stopped:
            pass
        except pyautogui.FailSafeException:
            reason = "Failsafe (mouse moved to a screen corner)"
            self.q.put(("log", "Failsafe triggered (mouse in corner)."))
        except Exception as e:  # noqa
            reason = f"Crashed: {e!r}"
            self.q.put(("log", f"Error: {e!r}"))
            if self.debug_rec:
                self.debug_rec.log("CRASH: " + traceback.format_exc())
            if rep:
                rep.crashed(traceback.format_exc())
        finally:
            if rep:
                rep.finish(reason)
            if self.debug_rec:
                self.debug_rec.log(f"session ended: {reason}")
            self.q.put(("done", None))

    def stop(self):
        if self._busy():
            self.stop_event.set()

    def _on_close(self):
        self.closing = True
        self.stop_event.set()
        if self.worker and self.worker.is_alive():
            self.worker.join(timeout=2)
        if self.reporter and self.reporter.thread.is_alive():
            self.reporter.thread.join(timeout=4)   # let the end-of-session summary go out
        self._save_settings()
        try:
            keyboard.unhook_all()
        except Exception:
            pass
        self.root.destroy()


if __name__ == "__main__":
    try:
        import glass_ui
    except ImportError as e:
        sys.exit(f"Missing a package ({e}). Double-click 'Start Macro.bat' - it installs everything.")
    glass_ui.main()
