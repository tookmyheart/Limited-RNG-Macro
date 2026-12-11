"""Glass UI for the rebirth macro - the only window it has.

rebirth_macro.App does the work (settings, Roblox window monitor, captures, the macro itself) on a
hidden tk root in its own thread. This web window (pywebview) is its face: the page reads a snapshot
of the App's state a few times a second and sends changes back as commands that run on the App's
own thread.

Run:  double-click 'Start Macro.bat'   (or: py glass_ui.py)
"""
import base64
import json
import os
import threading
import time
import tkinter as tk

import cv2
import webview

import rebirth_macro as rm

HERE = os.path.dirname(os.path.abspath(__file__))

SIMPLE_VARS = ["layout", "mode", "use_cash", "target", "reserve", "x10_cost", "upcost", "calc_cash", "calc_luck",
               "calc_earn", "calc_n", "debug_on", "wh_url", "wh_ping", "wh_every", "wh_buys", "wh_progress",
               "wh_alerts", "shop_key", "drink_after", "potions_in_rebirth", "click_method", "teach_text"]


def picture_keys():
    """Every button picture the UI shows, with what it is."""
    keys = [k for k, _, _ in rm.STAGES]
    for k, _, _ in rm.POTIONS:
        keys += ["potion_" + k, "drink_" + k]
    keys += [k for k, _, _ in rm.SHOP_BUTTONS]
    return keys


class Api:
    """Everything the page can call (pywebview exposes public methods; internals start with _)."""

    def __init__(self):
        self._app = None
        self._win = None
        self._ready = threading.Event()
        self._state = {}
        self._thumbs = {}
        self._was_running = False

    # ---------------------------------------------------------------- App thread (tk)
    def _run_tk(self):
        root = tk.Tk()
        root.withdraw()
        app = rm.App(root)
        app.hide_ui = lambda: self._win and self._win.minimize()   # off the game while capturing / running
        app.show_ui = lambda: self._win and self._win.restore()
        self._app = app
        self._update_note()
        self._snap()
        self._ready.set()
        root.mainloop()

    def _update_note(self):
        """Say in the log when Start Macro.bat just updated the macro (see updater.py)."""
        path = os.path.join(HERE, "update_state.json")
        try:
            with open(path, encoding="utf-8") as f:
                st = json.load(f)
        except (OSError, ValueError):
            return
        note = st.get("note")
        if not note:
            return
        self._app.log_msg(f"Updated to the newest version ({st.get('sha', '')[:7]}) - {note.get('changed', 0)} file(s) changed.")
        if note.get("kept"):
            self._app.log_msg(f"  Kept {len(note['kept'])} of your own picture(s) instead of the downloaded ones.")
        st.pop("note")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(st, f, indent=1)

    def _var(self, name):
        a = self._app
        group, _, key = name.partition(".")
        if key:
            return {"pot": a.potion_vars, "acct": a.acct_targets, "set": a.vars}[group][key]
        return getattr(a, name)

    def _thumb(self, name, small):
        if small is None:
            return None
        k = (name, id(small))
        if k not in self._thumbs:
            ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 80])
            self._thumbs = {kk: v for kk, v in self._thumbs.items() if kk[0] != name}
            self._thumbs[k] = "data:image/jpeg;base64," + base64.b64encode(buf).decode() if ok else None
        return self._thumbs[k]

    @staticmethod
    def _pic_version(key):
        """Changes whenever a picture is captured again or the layout switches folders."""
        p = rm.img_path(key)
        try:
            return f"{p}|{os.path.getmtime(p)}"
        except OSError:
            return None

    def _snap(self):
        """Every 250 ms on the App thread: copy what the page shows into plain Python data."""
        a = self._app
        try:
            v = {n: self._var(n).get() for n in SIMPLE_VARS}
            v.update({f"pot.{k}": x.get() for k, x in a.potion_vars.items()})
            v.update({f"acct.{k}": x.get() for k, x in a.acct_targets.items()})
            v.update({f"set.{k}": x.get() for k, x in a.vars.items()})
            now = time.time()
            accts = []
            for name in sorted(a.accounts):
                d = a.accounts[name]
                accts.append({
                    "name": name, "cash": d.get("cash"), "stale": d.get("cash") is not None
                    and now - d.get("cash_t", 0) > 6, "status": d.get("status") or "Idle",
                    "state": d.get("state", "idle"), "rb": d.get("rb"),
                    "gain": d.get("rb_gain") or d.get("rebirths", 0), "potions": d.get("potions", 0),
                    "rate": a._income_rate(name), "thumb": self._thumb(name, d.get("small"))})
            running = a._busy()
            self._was_running = running
            self._state = {
                "vars": v, "accounts": accts, "running": running, "stage": a.stage_var.get(), "lit": a.lit,
                "calc": dict(a.calc), "calc_note": a.calc_note, "calc_back": a.calc_back,
                "pics": {k: self._pic_version(k) for k in picture_keys()},
                "cash_reader": a.cash_reader_text, "glyph_info": a.glyph_info, "debug_info": a.debug_info,
                "log_n": a.log_n,
            }
        except Exception as e:  # noqa - never let the UI loop die
            self._state["error"] = repr(e)
        if not a.closing:
            a.root.after(250, self._snap)

    def _do(self, fn):
        """Run fn on the App thread."""
        if self._app:
            self._app.q.put(("cmd", fn))

    # ---------------------------------------------------------------- called by the page
    def meta(self):
        self._ready.wait(15)
        return {"potions": [list(p) for p in rm.POTIONS], "settings": [list(s) for s in rm.SETTINGS],
                "stages": [list(s) for s in rm.STAGES], "shop_buttons": [list(s) for s in rm.SHOP_BUTTONS],
                "modes": rm.MODE_HELP, "start_key": rm.START_KEY.upper(), "stop_key": rm.STOP_KEY.upper(),
                "keep_runs": rm.DEBUG_KEEP_SESSIONS}

    def state(self, since=0):
        s = dict(self._state)
        logs = list(self._app.logs) if self._app else []
        s["logs"] = [m for n, m in logs if n >= since]
        return s

    def picture(self, key):
        """A captured button picture as a data URL (None if it hasn't been captured)."""
        try:
            with open(rm.img_path(key), "rb") as f:
                return "data:image/png;base64," + base64.b64encode(f.read()).decode()
        except OSError:
            return None

    def set(self, name, value):
        if name == "layout":
            self._do(lambda: self._app._set_layout(value))
        elif name == "mode":
            self._do(lambda: self._app._set_mode(value))
        else:
            self._do(lambda: self._var(name).set(value))

    def start(self):
        self._do(self._app.start)

    def stop(self):
        self._do(self._app.stop)

    def focus(self, name):
        self._do(lambda: self._app._focus_account(name))

    def use_cash(self, name):
        self._do(lambda: self._app._use_cash(name))

    def capture(self, key):
        """Countdown, then drag a box over the button on a frozen screenshot."""
        if key in picture_keys():
            self._do(lambda: self._app.start_capture(key))

    def test(self, key, slot_key=None):
        """Look for a captured button on screen in 3 s and log whether it was found."""
        if key in picture_keys():
            self._do(lambda: self._app.test_find(key, slot_key or None))

    def teach(self, text):
        """Teach the cash reader: text is what W1's cash shows right now, e.g. $20.3T."""
        def run():
            self._app.teach_text.set(text)
            self._app.teach_cash()
        self._do(run)

    def clients(self):
        """Every Roblox window, for the Arrange windows picker (runs on the page's thread - it only
        looks at the windows, it doesn't touch the App)."""
        out = []
        for c in rm.roblox_clients(self._app.glyphs if self._app else None):
            thumb = None
            if c["small"] is not None:
                ok, buf = cv2.imencode(".jpg", c["small"], [cv2.IMWRITE_JPEG_QUALITY, 75])
                thumb = "data:image/jpeg;base64," + base64.b64encode(buf).decode() if ok else None
            out.append({"hwnd": c["hwnd"], "where": c["where"], "size": list(c["size"]),
                        "cash": c["cash"], "thumb": thumb})
        return out

    def arrange(self, hwnds):
        """Lay the picked Roblox windows out (1 = full screen, 2-3 = side by side, in that order)."""
        hwnds = [int(h) for h in (hwnds or [])][:3]
        if hwnds:
            self._do(lambda: self._app.arrange_windows(hwnds))

    def test_webhook(self):
        self._do(self._app.test_webhook)

    def open_debug(self):
        self._do(self._app.open_debug)


def main():
    api = Api()
    t = threading.Thread(target=api._run_tk, daemon=True)
    t.start()
    api._ready.wait(20)
    win = webview.create_window("Rebirth Macro", os.path.join(HERE, "ui", "index.html"), js_api=api,
                                width=1180, height=800, min_size=(940, 640), background_color="#000000")
    api._win = win

    def closed():
        if api._app:
            api._do(api._app._on_close)
        t.join(timeout=8)
    win.events.closed += closed
    webview.start(private_mode=False)


if __name__ == "__main__":
    try:
        main()
    except Exception:                       # pythonw has no console: say what went wrong
        import ctypes
        import traceback
        err = traceback.format_exc()
        with open(os.path.join(HERE, "error.log"), "w", encoding="utf-8") as f:
            f.write(err)
        ctypes.windll.user32.MessageBoxW(None, err[-1500:] + "\n\n(saved to error.log)", "Rebirth Macro", 0x10)
