"""
awaken()  -  an ASCII-rendered awakening eye.

Run:      python awaken.py
Keys:     Space = pause   R = restart   Esc = quit
Still:    python awaken.py --still 5.6 out.png   (renders one moment to a PNG)

Needs:    pip install pygame-ce numpy     (plain "pygame" also works on Python 3.12 and older)
"""
import math
import os
import sys

import numpy as np

STILL = None
if len(sys.argv) >= 4 and sys.argv[1] == "--still":
    STILL = (float(sys.argv[2]), sys.argv[3])
    os.environ["SDL_VIDEODRIVER"] = "dummy"

import pygame  # noqa: E402

# ----------------------------------------------------------------- settings
CW, CH = 4, 7            # pixel size of one character cell
COLS, ROWS = 340, 124    # grid size (shrunk to fit the screen if needed)
LOOP = 10.4              # seconds per cycle
F = np.float32

# ----------------------------------------------------------------- helpers
def smooth(a, b, x):
    t = np.clip((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def sm(a, b, x):  # scalar smoothstep
    t = min(1.0, max(0.0, (x - a) / (b - a)))
    return t * t * (3 - 2 * t)


def hash2(x, y):
    h = np.sin(x * 127.1 + y * 311.7) * 43758.5453
    return h - np.floor(h)


_rng = np.random.default_rng(1337)
_PERM = np.concatenate([_rng.permutation(256)] * 2).astype(np.int32)
_VAL = _rng.random(256).astype(np.float32)


def vnoise(x, y):
    xf0, yf0 = np.floor(x), np.floor(y)
    xf, yf = (x - xf0).astype(np.float32), (y - yf0).astype(np.float32)
    xi, yi = xf0.astype(np.int32) & 255, yf0.astype(np.int32) & 255
    u, v = xf * xf * (3 - 2 * xf), yf * yf * (3 - 2 * yf)
    px0, px1 = _PERM[xi], _PERM[xi + 1]
    a = _VAL[_PERM[px0 + yi]]
    b = _VAL[_PERM[px1 + yi]]
    c = _VAL[_PERM[px0 + yi + 1]]
    d = _VAL[_PERM[px1 + yi + 1]]
    top = a + (b - a) * u
    return top + ((c + (d - c) * u) - top) * v


def fbm(x, y):
    return 0.55 * vnoise(x, y) + 0.3 * vnoise(x * 2.07 + 5.1, y * 2.07) + 0.15 * vnoise(x * 4.3, y * 4.3 + 9.7)


def wrap(a):
    return np.mod(a + np.pi, 2 * np.pi) - np.pi


def box_blur(a, rx, ry):
    """Separable box blur on (R, C, 3), three passes ~ gaussian."""
    for _ in range(3):
        if ry:
            p = np.pad(a, ((ry + 1, ry), (0, 0), (0, 0)), mode="edge")
            c = np.cumsum(p, axis=0)
            a = (c[2 * ry + 1:] - c[:-2 * ry - 1]) / (2 * ry + 1)
        if rx:
            p = np.pad(a, ((0, 0), (rx + 1, rx), (0, 0)), mode="edge")
            c = np.cumsum(p, axis=1)
            a = (c[:, 2 * rx + 1:] - c[:, :-2 * rx - 1]) / (2 * rx + 1)
    return a


def ease_out_back(x):
    c = 1.5
    return 1 + (c + 1) * (x - 1) ** 3 + c * (x - 1) ** 2


# ----------------------------------------------------------------- timeline
GAZE_KEYS = [(0.0, 0.0, 0.0), (2.2, 0.0, 0.0), (2.6, -0.06, 0.012), (3.4, 0.07, -0.01),
             (4.1, 0.0, 0.0), (5.6, 0.045, 0.012), (6.3, -0.035, 0.0), (7.0, 0.0, 0.0), (99, 0.0, 0.0)]


def gaze(t):
    for (t0, x0, y0), (t1, x1, y1) in zip(GAZE_KEYS, GAZE_KEYS[1:]):
        if t0 <= t < t1:
            k = sm(t1 - 0.16, t1, t)  # quick saccade at the end of each hold
            gx, gy = x0 + (x1 - x0) * k, y0 + (y1 - y0) * k
            break
    else:
        gx, gy = 0.0, 0.0
    tremor = 0.004
    return gx + tremor * math.sin(t * 37.0), gy + tremor * math.cos(t * 29.0)


def timeline(t):
    s = {}
    s["line"] = sm(0.0, 0.75, t)
    if t < 0.75:
        o = 0.0
    elif t < 1.75:
        o = ease_out_back((t - 0.75) / 1.0)
    else:
        o = 1.0
    o *= 1 + 0.08 * sm(5.0, 5.4, t) * (1 - sm(7.0, 7.4, t))      # widens in rage
    q = t - 4.25
    if 0 < q < 0.6:
        o *= 1 - 0.72 * math.sin(math.pi * q / 0.6)                  # squint
    o *= 1 - sm(7.45, 8.05, t)                                       # close
    s["open"] = o
    s["tomoe"] = sm(2.0, 2.8, t)
    s["ring"] = sm(1.9, 2.5, t)
    s["spin"] = 0.0 if t < 2.0 else (t - 2.0) * 2.0 + max(0.0, t - 4.7) ** 2 * 0.9
    s["purple"] = max(sm(3.0, 3.15, t) * (1 - sm(3.5, 3.9, t)),
                      sm(4.2, 4.3, t) * (1 - sm(4.65, 4.95, t)))
    s["flame"] = sm(4.55, 5.1, t) * (1 - sm(7.2, 7.7, t))
    s["orange"] = sm(3.0, 4.2, t) * (1 - sm(7.5, 7.9, t))
    s["glitch"] = max(sm(4.2, 4.35, t) * (1 - sm(4.6, 5.0, t)),
                      sm(7.4, 7.5, t) * (1 - sm(7.7, 8.0, t)),
                      0.5 * sm(3.0, 3.05, t) * (1 - sm(3.15, 3.3, t)))
    s["dissolve"] = sm(8.15, 9.2, t)
    s["fade"] = 1 - sm(9.2, 9.7, t)
    s["pupil"] = 0.21 + 0.015 * math.sin(t * 1.7) - 0.03 * s["flame"]
    return s


# ----------------------------------------------------------------- renderer
class Eye:
    def __init__(self, cols, rows):
        self.C, self.R = cols, rows
        self.W, self.H = cols * CW, rows * CH
        rr, cc = np.mgrid[0:rows, 0:cols]
        self.rr, self.cc = rr, cc
        x = (cc + 0.5) * CW
        y = (rr + 0.5) * CH
        self.A = min(self.W * 0.43, self.H * 0.78)
        cx, cy = self.W * 0.5, self.H * 0.64
        self.U = ((x - cx) / self.A).astype(F)          # eye space, same scale on both axes
        self.V = ((y - cy) / self.A).astype(F)
        self.u_row = self.U[0]                          # U depends only on the column
        # eyelid shape (asymmetric almond); each depends only on the column
        p = (np.clip(self.u_row, -1, 1) + 1) * 0.5
        self.base = (0.015 + 0.065 * p)[None, :]                                      # outer corner sits lower
        self.up_shape = (np.maximum(np.sin(np.pi * p ** 0.86), 0) ** 0.72)[None, :]   # dome, peak a bit inward
        self.lo_shape = (np.maximum(np.sin(np.pi * p ** 1.22), 0) ** 1.25)[None, :]   # lowest toward outer side
        self.inside_u = (np.abs(self.u_row) <= 1.0)[None, :]
        self.v_col = self.V[:, 0]                       # V depends only on the row
        vn = fbm(self.U * 13.0, self.V * 13.0)
        self.vein = (np.clip(1 - np.abs(vn - 0.5) * 40, 0, 1) * smooth(0.35, 0.95, np.abs(self.U))).astype(F)
        aa, rr_ = np.mgrid[0:1024, 0:256]
        a = aa / 1024 * 2 * np.pi
        r_ = rr_ / 255.0
        self.fibtex = (vnoise(a * 11.0, r_ * 2.5) * 0.6 + vnoise(a * 34.0, r_ * 7.0) * 0.4).astype(F)
        self.cellhash = hash2(cc * 1.0, rr * 1.0).astype(F)
        self.scan = np.where(rr % 2 == 0, 1.0, 0.8).astype(F)[..., None]
        self._build_glyphs()
        rng = np.random.default_rng(7)
        n = 1800
        self.px = rng.uniform(-1, 1, n)
        self.pvx = rng.normal(0.05, 0.28, n)
        self.pvy = rng.normal(0.0, 0.16, n)
        self.pd = rng.uniform(0, 1, n)

    def _build_glyphs(self):
        font = None
        for name in ("consolas", "couriernew", "dejavusansmono", "monospace"):
            path = pygame.font.match_font(name, bold=True)
            if path:
                font = pygame.font.Font(path, 56)
                break
        if font is None:
            font = pygame.font.Font(None, 64)
        chars = " .`-:=+*%#@"
        gw, gh = font.size("M")
        masks = []
        for c in chars:
            surf = pygame.Surface((gw, gh))
            surf.fill((0, 0, 0))
            surf.blit(font.render(c, True, (255, 255, 255)), (0, 0))
            small = pygame.transform.smoothscale(surf, (CW, CH - 1))
            m = pygame.surfarray.array3d(small)[:, :, 0].T.astype(F) / 255.0
            m = np.vstack([m, np.zeros((1, CW), F)])  # 1px gap = scanline look
            masks.append(m)
        masks = np.array(masks)
        cov = masks.reshape(len(chars), -1).mean(1)
        order = np.argsort(cov)
        masks = masks[order]
        masks[1:] /= masks[1:].max()
        masks[1:] = np.maximum(masks[1:], 0.0)
        self.masks = masks
        # RGB uint8 copies for fast gathering; colour is multiplied in by SDL later
        self.masks3 = np.repeat((np.clip(masks, 0, 1) * 255).astype(np.uint8)[..., None], 3, axis=-1)
        self.ramp = "".join(chars[i] for i in order)
        self.eq = self.ramp.index("=")
        self.dash = self.ramp.index("-")

    # -------------------------------------------------------------- frame
    def render(self, t):
        s = timeline(t)
        U, V, R, C = self.U, self.V, self.R, self.C
        op = s["open"]
        gx, gy = gaze(t)

        B = np.zeros((R, C), F)
        col = np.zeros((R, C, 3), F)
        force = np.full((R, C), -1, dtype=np.int64)  # forced glyph, -1 = ramp

        def paint(mask_b, rgb, glyph=None):
            nonlocal B, col
            take = mask_b > B
            B = np.where(take, mask_b, B)
            col = np.where(take[..., None], np.asarray(rgb, dtype=F), col)
            if glyph is not None:
                force[take] = glyph

        # ---- eyelid geometry (asymmetric almond) ----
        base, up_shape, lo_shape, inside_u = self.base, self.up_shape, self.lo_shape, self.inside_u
        yu = base - op * 0.60 * up_shape
        yl = base + op * 0.23 * lo_shape

        reveal = smooth(s["line"] * 1.12 - 0.12, s["line"] * 1.12, 1 - np.abs(U)) if s["line"] < 1 else 1.0
        broken = np.zeros((R, C), bool)
        if s["dissolve"] > 0:
            broken = hash2(self.cc * 1.7, self.rr + math.floor(t * 14)) < s["dissolve"] * 1.3

        purple = s["purple"]
        lid_rgb = np.array([238 - 60 * purple, 238 - 100 * purple, 255.0]) / 255

        # ---- flames above the lid ----
        frows = np.nonzero((self.v_col < yu.max() - 0.03) & (self.v_col > yu.min() - 0.98))[0]
        if s["flame"] > 0 and len(frows):
            fs = slice(frows[0], frows[-1] + 1)           # only rows that can hold flames
            Uf, Vf = U[fs], V[fs]
            above = (yu - 0.03 - Vf)
            zone = (above > 0) & (above < 0.95) & (np.abs(Uf) < 1.18)
            n1 = fbm(Uf * 5.0, Vf * 4.0 + t * 2.9)
            n2 = vnoise(Uf * 9.0 + 3.0, Vf * 19.0 + t * 5.5)
            vc, ur = self.v_col[fs], self.u_row
            streak = (0.55 + 0.45 * vnoise(vc * 55.0, np.full_like(vc, t * 3.0)))[:, None]
            tongues = (np.abs(np.sin(ur * 6.3 + vnoise(ur * 2.0, np.full_like(ur, t * 0.8)) * 4.0)) ** 1.5)[None, :]
            fl = (n1 * 2.0 + n2 * 0.45 - 0.8 - above * 1.7) * (0.55 + 0.45 * tongues) * streak
            fl = (np.clip(fl * s["flame"] * 2.4 * (1 - 0.6 * np.abs(Uf)), 0, 1) * zone).astype(F)
            m = smooth(0.0, 0.55, above)[..., None]
            fcol = (1 - m) * np.array([1.0, 0.09, 0.14], F) + m * np.array([0.95, 0.16, 0.78], F)
            Bf, cf = B[fs], col[fs]
            take = fl > Bf
            Bf[take] = fl[take]
            cf[take] = fcol[take]

        # ---- eyelid crease + lashes ----
        if op > 0.15:
            crease_y = base - op * 0.60 * up_shape - 0.10 * up_shape * min(1, op)
            d = np.abs(V - crease_y)
            cr = smooth(0.016, 0.0, d) * 0.28 * smooth(0.95, 0.55, np.abs(U)) * min(1, op * 1.3)
            paint(cr * inside_u * reveal, lid_rgb * 0.8)

            above = yu - 0.035 - V
            lash_len = 0.075 * up_shape ** 0.35 * (0.5 + 0.5 * smooth(-0.7, 0.6, U))
            phase = U * 62.0 - above * (18.0 + 30.0 * np.clip(U + 0.4, 0, 1.4))
            lash = ((phase - np.floor(phase)) < 0.24) & (above > 0) & (above < lash_len) & (U > -0.75) & inside_u
            lb = np.where(lash, 0.62 * (1 - above / np.maximum(lash_len, 1e-6)), 0) * min(1, op * 1.5)
            paint(lb * reveal, lid_rgb)

        # ---- upper lid band (thick bright dashes) ----
        thick = 0.022 + 0.022 * up_shape ** 0.5 * min(1.0, op + 0.3)
        band = (V > yu - thick) & (V <= yu + 0.004) & inside_u
        dash = np.where(self.cc % 8 == 7, 0.5, 1.0)
        tail = 1 - 0.55 * smooth(0.8, 1.0, np.abs(U))
        lidb = np.where(band & ~broken, 0.98 * dash * tail, 0) * reveal
        paint(lidb, lid_rgb, glyph=self.eq)

        # ---- lower lid: waterline glint + soft lash line ----
        if op > 0.03:
            d = V - yl
            wl = smooth(0.016, 0.0, np.abs(d - 0.006)) * 0.9 * inside_u * (1 - 0.6 * smooth(0.7, 1.0, np.abs(U)))
            paint(np.where(broken, 0, wl) * reveal, np.array([0.82, 0.8, 0.86]), glyph=self.dash)
            ph = U * 70.0 + d * 25.0
            ll = ((ph - np.floor(ph)) < 0.2) & (d > 0.012) & (d < 0.04 * lo_shape ** 0.5) & inside_u & (U > -0.6)
            paint(np.where(ll, 0.22, 0) * min(1, op * 1.5), np.array([0.75, 0.72, 0.8]))

        # ---- the eyeball inside the aperture ----
        ap_rows = np.nonzero((self.v_col > yu.min()) & (self.v_col < yl.max()))[0]
        if op > 0.01 and len(ap_rows):
            rs = slice(ap_rows[0], ap_rows[-1] + 1)        # only the rows the opening covers
            Us, Vs = U[rs], V[rs]
            aperture = (Vs > yu + 0.004) & (Vs < yl) & inside_u
            depth = np.clip((Vs - yu) / np.maximum(yl - yu, 1e-4), 0, 1)
            lidshadow = 0.35 + 0.65 * smooth(0.0, 0.09, Vs - yu)
            ix, iy = gx, -0.045 + gy
            RI = 0.405
            fore = 1 - 0.35 * abs(gx)                      # slight foreshortening when looking aside

            # sclera: spherical shading, darker corners, faint veins
            sph = np.exp(-((Us - ix) ** 2 * 1.4 + (Vs - iy) ** 2 * 2.2))
            sb = (0.1 + 0.3 * sph) * (1 - 0.55 * smooth(0.55, 1.0, np.abs(Us))) * lidshadow
            sb *= (0.85 + 0.15 * (1 - depth)) * (1 - 0.45 * smooth(0.8, 1.0, depth))
            sb *= 0.8 + 0.2 * self.cellhash[rs]
            vein = self.vein[rs][..., None]
            scol = np.array([0.82, 0.82, 0.88], F) * (1 - vein * 0.55) + np.array([0.9, 0.25, 0.25], F) * vein * 0.55
            scol = scol * (1 - purple * 0.25) + np.array([0.7, 0.55, 1.0], F) * purple * 0.25

            # caruncle (pink tissue in the inner corner)
            car = np.exp(-(((Us + 0.93) / 0.07) ** 2 + ((Vs - (base + 0.01)) / 0.045) ** 2)) * min(1.0, op * 1.4)
            carm = (car * 0.62 > sb) & (car > 0.05)
            sb = np.maximum(sb, car * 0.62)
            scol = np.where(carm[..., None], np.array([0.95, 0.42, 0.5], F), scol)

            Bs, cs_ = B[rs], col[rs]
            take = aperture & (sb > Bs)
            Bs[take] = sb[take]
            cs_[take] = scol[take]
            force[rs][take] = -1

            # iris: only the box around it
            r0 = max(rs.start, int(((iy - RI * 1.05) * self.A + self.H * 0.64) / CH))
            r1 = min(rs.stop, int(((iy + RI * 1.05) * self.A + self.H * 0.64) / CH) + 1)
            c0 = max(0, int(((ix - RI * 1.05) * self.A + self.W * 0.5) / CW))
            c1 = min(C, int(((ix + RI * 1.05) * self.A + self.W * 0.5) / CW) + 1)
            if r1 > r0 and c1 > c0:
                ir, ic = slice(r0, r1), slice(c0, c1)
                Ui, Vi = U[ir, ic], V[ir, ic]
                yui, yli = yu[:, ic], yl[:, ic]
                ap_i = (Vi > yui + 0.004) & (Vi < yli) & inside_u[:, ic]
                dep_i = np.clip((Vi - yui) / np.maximum(yli - yui, 1e-4), 0, 1)
                dx = (Ui - ix) / fore
                dy = Vi - iy
                rho = np.hypot(dx, dy) / RI
                ang = np.arctan2(dy, dx)
                iris = ap_i & (rho < 1.0)

                ai = ((ang + np.pi) * (1024 / (2 * np.pi))).astype(np.int32) & 1023
                ri = np.clip(rho * 255, 0, 255).astype(np.int32)
                fib = self.fibtex[ai, ri]
                ib = 0.78 + 0.32 * (fib - 0.5) * 2
                coll = 0.42 + 0.03 * np.sin(ang * 9.0 + 1.3) + 0.015 * np.sin(ang * 23.0)
                ib += 0.22 * np.exp(-((rho - coll) / 0.035) ** 2)              # collarette
                ib *= 1 - 0.82 * smooth(0.84, 1.0, rho)                       # dark limbal ring
                ib *= 0.45 + 0.55 * smooth(0.0, 0.14, Vi - yui)               # lid shadow
                ib *= 0.75 + 0.25 * smooth(0.95, 0.4, rho) * (1 - dep_i * 0.3)
                warm = np.clip(0.15 * smooth(0.6, 0.28, rho) + 0.6 * s["orange"] * smooth(0.55, 0.24, rho), 0, 1)
                icol = np.stack([np.ones_like(rho),
                                 0.08 + 0.38 * warm + 0.04 * fib,
                                 0.04 + 0.06 * warm], axis=-1)

                # ring + tomoe
                ring = smooth(0.032, 0.012, np.abs(rho - 0.63)) * s["ring"]
                ink = ring * 0.92
                if s["tomoe"] > 0:
                    rx, ry = dx / RI, dy / RI
                    for k in range(3):
                        a0 = s["spin"] + k * 2 * math.pi / 3
                        hx, hy = 0.63 * math.cos(a0), 0.63 * math.sin(a0)
                        dd = np.hypot(rx - hx, ry - hy)
                        head = smooth(0.15, 0.11, dd)
                        rel = wrap(ang - a0)
                        q = -rel / 1.15
                        w = 0.115 * np.clip(1 - q, 0, 1) ** 1.25
                        tl = ((q > 0) & (q < 1)) * smooth(w + 0.01, w * 0.6, np.abs(rho - (0.63 + 0.07 * q)))
                        ink = np.maximum(ink, np.maximum(head, tl) * s["tomoe"])
                ib = ib * (1 - ink) + 0.02 * ink
                icol = icol * (1 - ink[..., None] * 0.85)

                # pupil
                pr = s["pupil"]
                pup = smooth(pr + 0.03, pr - 0.01, rho)
                rim = np.exp(-((rho - pr - 0.04) / 0.03) ** 2) * 0.25
                ib = ib * (1 - pup) + rim * (1 - pup)

                # catchlight
                cl = np.exp(-(((Ui - (ix - 0.13)) / 0.035) ** 2 + ((Vi - (iy - 0.16)) / 0.028) ** 2))
                ib = np.maximum(ib, cl * min(1, op))
                icol = np.where((cl > 0.35)[..., None], np.array([1.0, 0.9, 0.88], F), icol)

                ib = np.clip(ib, 0, 1).astype(F)
                Bi, ci_, fi = B[ir, ic], col[ir, ic], force[ir, ic]
                Bi[iris] = ib[iris]
                ci_[iris] = icol[iris]
                fi[iris] = -1

        # ---- dissolve particles ----
        if s["dissolve"] > 0:
            k = s["dissolve"]
            alive = self.pd > k * 0.95 - 0.3
            pxx = self.px + self.pvx * k * 0.9
            pbase = 0.015 + 0.065 * (np.clip(self.px, -1, 1) + 1) * 0.5
            pyy = pbase + self.pvy * k * 0.55 + (self.pd - 0.5) * 0.02 * k
            ci = ((pxx * self.A + self.W * 0.5) / CW).astype(int)
            ri = ((pyy * self.A + self.H * 0.64) / CH).astype(int)
            ok = alive & (ci >= 0) & (ci < C) & (ri >= 0) & (ri < R)
            pb = (1 - k) * (0.5 + 0.5 * self.pd)
            np.maximum.at(B, (ri[ok], ci[ok]), pb[ok])
            col[ri[ok], ci[ok]] = np.array([0.86, 0.86, 0.95])

        # ---- glyphs ----
        B = np.clip(B * s["fade"], 0, 1)
        n = len(self.ramp) - 1
        gi = np.clip(np.rint(B * n + (self.cellhash - 0.5) * 0.9), 0, n).astype(np.int64)
        gi = np.where(B < 0.03, 0, gi)
        gi = np.where((force >= 0) & (B > 0.03), force, gi)

        # glitch: shove some rows sideways
        if s["glitch"] > 0:
            seed = math.floor(t * 24)
            rows = np.arange(R)
            hit = hash2(rows * 1.0, np.full(R, seed * 1.0)) < s["glitch"] * 0.45
            shift = ((hash2(rows * 3.1, np.full(R, seed + 0.5)) - 0.5) * 30 * s["glitch"]).astype(int) * hit
            idx = (self.cc - shift[:, None]) % C
            gi = gi[self.rr, idx]
            B = B[self.rr, idx]
            col = col[self.rr, idx]

        cout = col * (0.3 + 0.7 * B)[..., None] * self.scan   # (R, C, 3)

        # sharp layer: per-cell glyph mask * colour
        # glyph image (white) and per-cell colour; SDL multiplies them together
        glyphs = np.ascontiguousarray(self.masks3[gi].transpose(0, 2, 1, 3, 4)).reshape(R * CH, C * CW, 3)
        cellrgb = np.minimum(cout * (1.25 * 255), 255).astype(np.uint8)

        # bloom from the cell-level light
        light = cout * B[..., None]
        light = np.minimum(light * 255, 255).astype(np.uint8)
        return glyphs, cellrgb, light


def to_surface_rgb(arr):
    return pygame.surfarray.make_surface((arr * 255).astype(np.uint8).transpose(1, 0, 2))


def compose(eye, t, screen):
    glyphs, cellrgb, light = eye.render(t)
    screen.blit(pygame.image.frombuffer(glyphs, (eye.W, eye.H), "RGB"), (0, 0))
    colour = pygame.transform.scale(pygame.image.frombuffer(cellrgb, (eye.C, eye.R), "RGB"), (eye.W, eye.H))
    screen.blit(colour, (0, 0), special_flags=pygame.BLEND_RGB_MULT)
    # bloom: blur by shrinking and re-growing the cell-level light, then add it on top
    src = pygame.image.frombuffer(light, (eye.C, eye.R), "RGB")
    hw, hh = eye.C // 2, eye.R // 2
    near = pygame.transform.smoothscale(src, (hw, hh))
    near = pygame.transform.smoothscale(pygame.transform.smoothscale(near, (hw // 2, hh // 2)), (hw, hh))
    far = pygame.transform.smoothscale(pygame.transform.smoothscale(near, (max(2, eye.C // 14), max(2, eye.R // 8))), (hw, hh))
    near.fill((140, 140, 140), special_flags=pygame.BLEND_RGB_MULT)
    far.fill((150, 150, 150), special_flags=pygame.BLEND_RGB_MULT)
    near.blit(far, (0, 0), special_flags=pygame.BLEND_RGB_ADD)
    screen.blit(pygame.transform.smoothscale(near, (eye.W, eye.H)), (0, 0), special_flags=pygame.BLEND_RGB_ADD)


def main():
    pygame.init()
    cols, rows = COLS, ROWS
    if STILL is None:
        info = pygame.display.Info()
        cols = min(cols, int(info.current_w * 0.92) // CW)
        rows = min(rows, int(info.current_h * 0.85) // CH)
    eye = Eye(cols, rows)
    screen = pygame.display.set_mode((eye.W, eye.H))
    pygame.display.set_caption("awaken()")

    if STILL is not None:
        compose(eye, STILL[0], screen)
        pygame.image.save(screen, STILL[1])
        return

    clock = pygame.time.Clock()
    t, paused = 0.0, False
    while True:
        for e in pygame.event.get():
            if e.type == pygame.QUIT or (e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE):
                pygame.quit()
                return
            if e.type == pygame.KEYDOWN and e.key == pygame.K_SPACE:
                paused = not paused
            if e.type == pygame.KEYDOWN and e.key == pygame.K_r:
                t = 0.0
        dt = clock.tick(60) / 1000.0
        if not paused:
            t = (t + min(dt, 0.05)) % LOOP
        compose(eye, t, screen)
        pygame.display.flip()


if __name__ == "__main__":
    main()
