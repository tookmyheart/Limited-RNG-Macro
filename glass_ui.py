"""Glass UI for the rebirth macro.

The original App (rebirth_macro.py) still does all the work - it runs hidden in its own thread and this
web window (pywebview) is just its face: it reads a snapshot of the App's state a few times a second and
sends changes back as commands that run on the App's own thread.

Run:  py glass_ui.py        (or py rebirth_macro.py - it opens this by default; --classic for the old window)
"""
import base64
import collections
import os
import threading
import time
import tkinter as tk

import cv2
import customtkinter as ctk
import webview

import rebirth_macro as rm

HERE = os.path.dirname(os.path.abspath(__file__))

SIMPLE_VARS = ["layout", "mode", "use_cash", "target", "reserve", "x10_cost", "upcost", "calc_cash", "calc_luck",
               "calc_earn", "calc_n", "debug_on", "wh_url", "wh_ping", "wh_every", "wh_buys", "wh_progress",
               "wh_alerts", "shop_key", "drink_after", "potions_in_rebirth", "click_method"]


class Api:
    """Everything the page can call (pywebview exposes public methods; internals start with _)."""

    def __init__(self):
        self._app = None
        self._win = None
        self._ready = threading.Event()
        self._state = {}
        self._logs = collections.deque(maxlen=500)
        self._log_n = 0
        self._thumbs = {}
        self._was_running = False

    # ---------------------------------------------------------------- App thread (tk)
    def _run_tk(self):
        root = ctk.CTk()
        root.withdraw()
        app = rm.App(root)
        self._app = app
        self._real_deiconify = root.deiconify
        root.protocol("WM_DELETE_WINDOW", root.withdraw)     # closing the classic window just hides it
        root.iconify = lambda: self._win and self._win.minimize()   # Start hides the UI from the game
        root.deiconify = lambda: self._win and self._win.restore()
        orig_log = app.log_msg

        def log_msg(msg):
            orig_log(msg)
            self._logs.append((self._log_n, msg))
            self._log_n += 1
        app.log_msg = log_msg
        self._snap()
        self._ready.set()
        root.mainloop()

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
            if self._was_running and not running and self._win:
                self._win.restore()                          # back on screen when the macro stops
            self._was_running = running
            self._state = {
                "vars": v, "accounts": accts, "running": running, "stage": a.stage_var.get(),
                "calc": {k: w.cget("text") for k, w in a.calc_tiles.items()},
                "calc_note": a.calc_note.cget("text"), "calc_back": a.calc_back.cget("text"),
                "images": [{"key": k, "label": lbl, "req": req, "ok": os.path.exists(rm.img_path(k))}
                           for k, lbl, req in rm.STAGES],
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
                "modes": rm.MODE_HELP, "start_key": rm.START_KEY.upper(), "stop_key": rm.STOP_KEY.upper()}

    def state(self, since=0):
        s = dict(self._state)
        s["logs"] = [m for n, m in list(self._logs) if n >= since]
        s["log_n"] = self._log_n
        return s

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

    def test_webhook(self):
        a = self._app
        url, ping = self._state["vars"]["wh_url"].strip(), self._state["vars"]["wh_ping"]
        if not url:
            self._do(lambda: a.log_msg("Paste a Discord webhook URL first."))
            return
        threading.Thread(target=rm.send_test_webhook,
                         args=(url, ping, lambda m: a.q.put(("log", m))), daemon=True).start()

    def classic(self):
        """The old window - for capturing button pictures and teaching the cash reader."""
        self._do(lambda: (self._real_deiconify(), self._app.root.lift()))

    def open_debug(self):
        os.makedirs(rm.DEBUG_ROOT, exist_ok=True)
        os.startfile(rm.DEBUG_ROOT)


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
    main()
