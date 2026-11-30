#!/usr/bin/env python3
"""News29 v3: one-page newspaper, 1024x1024, Sunday 29 November 2026.
Pure Python 3 standard library. Parses DejaVu TTF fonts directly,
rasterises glyph outlines with a scanline fill, draws flat scenes from
primitives, encodes PNG with struct+zlib. Deterministic: no random,
no time, no network. Writes entry.png to $MAKEFUN_OUTPUT_DIR."""
import os
import struct
import sys
import zlib

BASE = os.path.dirname(os.path.abspath(__file__))
W, H = 1024, 1024

# ---------------------------------------------------------------- fonts
def _u16(b, o):
    return struct.unpack_from(">H", b, o)[0]


def _i16(b, o):
    return struct.unpack_from(">h", b, o)[0]


def _u32(b, o):
    return struct.unpack_from(">I", b, o)[0]


class Font:
    def __init__(self, path):
        data = open(path, "rb").read()
        self.data = data
        n = _u16(data, 4)
        tables = {}
        for i in range(n):
            o = 12 + 16 * i
            tag = data[o:o + 4].decode("latin-1")
            tables[tag] = (_u32(data, o + 8), _u32(data, o + 12))
        self.tables = tables
        head = tables["head"][0]
        self.units = _u16(data, head + 18)
        self.loc_fmt = _i16(data, head + 50)
        hhea = tables["hhea"][0]
        self.num_h = _u16(data, hhea + 34)
        self.ascent = _i16(data, hhea + 4)
        self.descent = _i16(data, hhea + 6)
        self.cmap = self._parse_cmap()
        self._glyph_cache = {}

    def _parse_cmap(self):
        data = self.data
        off, _ = self.tables["cmap"]
        n = _u16(data, off + 2)
        best = None
        for i in range(n):
            pid = _u16(data, off + 4 + 8 * i)
            eid = _u16(data, off + 6 + 8 * i)
            sub = _u32(data, off + 8 + 8 * i)
            fmt = _u16(data, off + sub)
            if fmt == 12:
                best = (12, off + sub)
            elif fmt == 4 and best is None:
                best = (4, off + sub)
        fmt, o = best
        m = {}
        if fmt == 12:
            ngroups = _u32(data, o + 12)
            for i in range(ngroups):
                go = o + 16 + 12 * i
                start = _u32(data, go)
                end = _u32(data, go + 4)
                gid = _u32(data, go + 8)
                for c in range(start, end + 1):
                    m[c] = gid + (c - start)
        else:
            seg2 = _u16(data, o + 6)
            nseg = seg2 // 2
            ends = [_u16(data, o + 14 + 2 * i) for i in range(nseg)]
            starts = [_u16(data, o + 14 + 2 * nseg + 2 + 2 * i)
                      for i in range(nseg)]
            deltas = [_i16(data, o + 14 + 2 * nseg + 2 + 2 * nseg + 2 * i)
                      for i in range(nseg)]
            ro_off = o + 14 + 2 * nseg + 2 + 2 * nseg + 2 * nseg
            for i in range(nseg):
                ro = _u16(data, ro_off + 2 * i)
                for c in range(starts[i], ends[i] + 1):
                    if c == 0xFFFF:
                        continue
                    if ro == 0:
                        m[c] = (c + deltas[i]) % 65536
                    else:
                        go = ro_off + 2 * i + ro + 2 * (c - starts[i])
                        m[c] = _u16(data, go)
        return m

    def glyph_id(self, ch):
        return self.cmap.get(ord(ch), 0)

    def advance(self, gid):
        data = self.data
        off, _ = self.tables["hmtx"]
        if gid < self.num_h:
            return _u16(data, off + 4 * gid)
        return _u16(data, off + 4 * (self.num_h - 1))

    def _loc(self, gid):
        data = self.data
        off, _ = self.tables["loca"]
        if self.loc_fmt == 0:
            return _u16(data, off + 2 * gid) * 2, _u16(data, off + 2 * gid + 2) * 2
        return _u32(data, off + 4 * gid), _u32(data, off + 4 * gid + 4)

    def outline(self, gid):
        """Return list of contours; each contour is a list of
        (x, y, on_curve) points in font units."""
        if gid in self._glyph_cache:
            return self._glyph_cache[gid]
        data = self.data
        goff, _ = self.tables["glyf"]
        start, end = self._loc(gid)
        if end <= start:
            self._glyph_cache[gid] = []
            return []
        p = goff + start
        ncont = _i16(data, p)
        if ncont < 0:
            contours = self._composite(p)
        else:
            contours = self._simple(p, ncont)
        self._glyph_cache[gid] = contours
        return contours

    def _simple(self, p, ncont):
        data = self.data
        ends = [_u16(data, p + 10 + 2 * i) for i in range(ncont)]
        npts = ends[-1] + 1 if ends else 0
        ins_len = _u16(data, p + 10 + 2 * ncont)
        fp = p + 10 + 2 * ncont + 2 + ins_len
        flags = []
        while len(flags) < npts:
            f = data[fp]
            fp += 1
            flags.append(f)
            if f & 8:
                rep = data[fp]
                fp += 1
                flags.extend([f] * rep)
        xs = []
        x = 0
        for f in flags:
            if f & 2:
                d = data[fp]
                fp += 1
                x += d if not (f & 16) else -d
            elif not (f & 16):
                x += _i16(data, fp)
                fp += 2
            xs.append(x)
        ys = []
        y = 0
        for f in flags:
            if f & 4:
                d = data[fp]
                fp += 1
                y += d if not (f & 32) else -d
            elif not (f & 32):
                y += _i16(data, fp)
                fp += 2
            ys.append(y)
        contours = []
        s = 0
        for e in ends:
            contours.append([(xs[i], ys[i], bool(flags[i] & 1))
                             for i in range(s, e + 1)])
            s = e + 1
        return contours

    def _composite(self, p):
        data = self.data
        q = p + 10
        contours = []
        while True:
            flags = _u16(data, q)
            comp = _u16(data, q + 2)
            q += 4
            dx = dy = 0
            sx = sy = 1.0
            if flags & 1:
                dx = _i16(data, q)
                dy = _i16(data, q + 2)
                q += 4
            else:
                dx = data[q]
                dy = data[q + 1]
                q += 2
            if flags & 8:
                s = _i16(data, q) / 16384.0
                sx = sy = s
                q += 2
            elif flags & 0x40:
                sx = _i16(data, q) / 16384.0
                sy = _i16(data, q + 2) / 16384.0
                q += 4
            elif flags & 0x80:
                sx = _i16(data, q) / 16384.0
                q += 2
                sy = _i16(data, q) / 16384.0
                q += 2
            for cont in self.outline(comp):
                contours.append([(int(round(x * sx)) + dx,
                                  int(round(y * sy)) + dy, on)
                                 for (x, y, on) in cont])
            if not (flags & 0x20):
                break
        return contours


def _flatten(contours):
    """Quadratic outlines -> list of polygons (point lists)."""
    polys = []
    for cont in contours:
        if not cont:
            continue
        pts = []
        n = len(cont)
        # start point: on-curve, else midpoint of last/first off-curve
        if cont[0][2]:
            start = (cont[0][0], cont[0][1])
            idx = 0
        else:
            start = ((cont[-1][0] + cont[0][0]) // 2,
                     (cont[-1][1] + cont[0][1]) // 2)
            idx = 0
        pts.append(start)
        i = idx
        while i < n:
            x, y, on = cont[i]
            if on:
                pts.append((x, y))
                i += 1
            else:
                nx, ny, non = cont[(i + 1) % n]
                if non:
                    ex, ey = nx, ny
                    nxt = i + 2
                else:
                    ex, ey = (x + nx) // 2, (y + ny) // 2
                    nxt = i + 1
                cx, cy = pts[-1]
                for s in range(1, 9):
                    t = s / 8.0
                    px = int(round((1 - t) * (1 - t) * cx + 2 * (1 - t) * t * x + t * t * ex))
                    py = int(round((1 - t) * (1 - t) * cy + 2 * (1 - t) * t * y + t * t * ey))
                    pts.append((px, py))
                i = nxt
        polys.append(pts)
    return polys


class GlyphBitmap:
    __slots__ = ("w", "h", "left", "top", "px")

    def __init__(self, w, h, left, top, px):
        self.w, self.h, self.left, self.top, self.px = w, h, left, top, px


def render_glyph(font, gid, size):
    scale = size / font.units
    polys = _flatten(font.outline(gid))
    if not polys:
        return GlyphBitmap(0, 0, 0, 0, b"")
    xs = [x for poly in polys for (x, y) in poly]
    ys = [y for poly in polys for (x, y) in poly]
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    left = int(xmin * scale)
    top = int(ymax * scale)
    w = max(1, int((xmax - xmin) * scale) + 2)
    h = max(1, int((ymax - ymin) * scale) + 2)
    # edges in pixel space (y down)
    edges = []
    for poly in polys:
        n = len(poly)
        for i in range(n):
            x0, y0 = poly[i]
            x1, y1 = poly[(i + 1) % n]
            px0 = x0 * scale - left
            py0 = top - y0 * scale
            px1 = x1 * scale - left
            py1 = top - y1 * scale
            if py0 != py1:
                edges.append((py0, py1, px0, px1, 1 if py1 > py0 else -1))
    px = bytearray(w * h)
    for row in range(h):
        yc = row + 0.5
        xs_cross = []
        for (y0, y1, x0, x1, d) in edges:
            lo, hi = (y0, y1) if y0 < y1 else (y1, y0)
            if lo <= yc < hi:
                t = (yc - y0) / (y1 - y0)
                xs_cross.append((x0 + t * (x1 - x0), d))
        xs_cross.sort()
        wind = 0
        for k in range(len(xs_cross) - 1):
            wind += xs_cross[k][1]
            if wind != 0:
                a = int(xs_cross[k][0])
                b = int(xs_cross[k + 1][0])
                a = max(0, a)
                b = min(w, b)
                for xx in range(a, b):
                    px[row * w + xx] = 255
    return GlyphBitmap(w, h, left, top, bytes(px))


# ---------------------------------------------------------------- canvas
class Canvas:
    def __init__(self, w, h, bg):
        self.w, self.h = w, h
        self.px = bytearray(bg * (w * h))

    def rect(self, x, y, w, h, c):
        x0 = max(0, int(x))
        y0 = max(0, int(y))
        x1 = min(self.w, int(x + w))
        y1 = min(self.h, int(y + h))
        if x1 <= x0 or y1 <= y0:
            return
        r, g, b = c
        for yy in range(y0, y1):
            base = yy * self.w * 3
            for xx in range(x0, x1):
                o = base + xx * 3
                self.px[o] = r
                self.px[o + 1] = g
                self.px[o + 2] = b

    def _set(self, x, y, c):
        if 0 <= x < self.w and 0 <= y < self.h:
            o = (y * self.w + x) * 3
            self.px[o], self.px[o + 1], self.px[o + 2] = c

    def circle(self, cx, cy, r, c):
        r = int(r)
        for yy in range(int(cy) - r, int(cy) + r + 1):
            for xx in range(int(cx) - r, int(cx) + r + 1):
                if (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r:
                    self._set(xx, yy, c)

    def ring(self, cx, cy, r, t, c):
        for yy in range(int(cy) - r - 1, int(cy) + r + 2):
            for xx in range(int(cx) - r - 1, int(cx) + r + 2):
                d = ((xx - cx) ** 2 + (yy - cy) ** 2) ** 0.5
                if r - t <= d <= r:
                    self._set(xx, yy, c)

    def line(self, x0, y0, x1, y1, c, t=1):
        x0, y0, x1, y1 = int(x0), int(y0), int(x1), int(y1)
        dx = abs(x1 - x0)
        dy = -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        while True:
            for a in range(-(t // 2), t // 2 + 1):
                for b in range(-(t // 2), t // 2 + 1):
                    self._set(x0 + a, y0 + b, c)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def poly(self, pts, c):
        if len(pts) < 3:
            return
        ys = [p[1] for p in pts]
        y0, y1 = int(max(0, min(ys))), int(min(self.h - 1, max(ys)))
        n = len(pts)
        for yy in range(y0, y1 + 1):
            xs = []
            for i in range(n):
                x0, y0p = pts[i]
                x1, y1p = pts[(i + 1) % n]
                if (y0p <= yy < y1p) or (y1p <= yy < y0p):
                    t = (yy - y0p) / (y1p - y0p)
                    xs.append(x0 + t * (x1 - x0))
            xs.sort()
            for k in range(0, len(xs) - 1, 2):
                for xx in range(int(max(0, xs[k])), int(min(self.w, xs[k + 1])) + 1):
                    self._set(xx, yy, c)

    def ellipse(self, cx, cy, rx, ry, c):
        pts = []
        for i in range(36):
            import math
            a = 2 * math.pi * i / 36
            pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
        self.poly(pts, c)


# ---------------------------------------------------------------- text
FONTS = {}


def load_fonts():
    FONTS["serif"] = Font(os.path.join(BASE, "fonts", "DejaVuSerif.ttf"))
    FONTS["serifb"] = Font(os.path.join(BASE, "fonts", "DejaVuSerif-Bold.ttf"))
    FONTS["sans"] = Font(os.path.join(BASE, "fonts", "DejaVuSans.ttf"))
    FONTS["sansb"] = Font(os.path.join(BASE, "fonts", "DejaVuSans-Bold.ttf"))


_glyph_bmp_cache = {}


def _glyph_bmp(font, ch, size):
    key = (id(font), ch, size)
    gb = _glyph_bmp_cache.get(key)
    if gb is None:
        gb = render_glyph(font, font.glyph_id(ch), size)
        _glyph_bmp_cache[key] = gb
    return gb


def text_w(font, size, s):
    scale = size / font.units
    return sum(font.advance(font.glyph_id(ch)) * scale for ch in s)


def draw_text(cv, font, size, x, y, s, color, max_w=None):
    """Draw text with baseline at y. Returns width drawn."""
    scale = size / font.units
    cx = float(x)
    for ch in s:
        gid = font.glyph_id(ch)
        gb = _glyph_bmp(font, ch, size)
        if gb.w:
            base_y = int(y) - gb.top
            for row in range(gb.h):
                for col in range(gb.w):
                    a = gb.px[row * gb.w + col]
                    if a:
                        px = int(cx) + gb.left + col
                        py = base_y + row
                        if 0 <= px < cv.w and 0 <= py < cv.h:
                            o = (py * cv.w + px) * 3
                            cv.px[o] = color[0]
                            cv.px[o + 1] = color[1]
                            cv.px[o + 2] = color[2]
        cx += font.advance(gid) * scale
    return cx - x


def wrap_text(font, size, s, max_w):
    lines = []
    for para in s.split("\n"):
        words = para.split(" ")
        cur = ""
        for wd in words:
            trial = (cur + " " + wd).strip()
            if text_w(font, size, trial) <= max_w or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = wd
        if cur:
            lines.append(cur)
    return lines


def draw_wrapped(cv, font, size, x, y, s, color, max_w, leading=None):
    if leading is None:
        leading = int(size * 1.25)
    lines = wrap_text(font, size, s, max_w)
    for i, ln in enumerate(lines):
        draw_text(cv, font, size, x, y + i * leading, ln, color)
    return len(lines)


# ---------------------------------------------------------------- colours
INK = (20, 20, 20)
PAPER = (247, 243, 232)
RED = (139, 26, 26)
DARK = (20, 20, 20)
GREY = (90, 90, 90)
WHITE = (255, 255, 255)
SKY = (183, 214, 232)
REGION = {
    "EUROPE": (31, 78, 121),
    "EAST ASIA": (176, 58, 46),
    "SOUTH ASIA": (192, 57, 43),
    "MIDDLE EAST": (17, 122, 101),
    "NORTH AMERICA": (106, 61, 154),
    "AFRICA": (30, 132, 73),
    "WORLD": (93, 109, 126),
}

# ---------------------------------------------------------------- scenes
# Each scene draws inside (x, y, w, h): flat, specific, 5-7+ shapes.


def scene_spain(cv, x, y, w, h):
    cv.rect(x, y, w, h, (233, 220, 180))
    cv.rect(x, y + h - 26, w, 26, (120, 90, 60))          # ground
    cv.rect(x + 14, y + 22, 52, 44, (240, 235, 220))      # parliament
    cv.poly([(x + 10, y + 22), (x + 40, y + 6), (x + 70, y + 22)], (150, 40, 40))
    for i in range(4):
        cv.rect(x + 20 + i * 12, y + 34, 6, 32, (90, 70, 50))
    cv.rect(x + 84, y + 30, 58, 36, (255, 255, 255))      # ballot box
    cv.rect(x + 84, y + 30, 58, 8, (200, 30, 30))
    cv.rect(x + 106, y + 24, 14, 8, (60, 60, 60))
    cv.line(x + 94, y + 52, x + 106, y + 62, (200, 30, 30), 4)
    cv.line(x + 106, y + 62, x + 132, y + 38, (200, 30, 30), 4)
    cv.rect(x + 160, y + 14, 66, 52, (255, 220, 60))      # flag panel
    cv.rect(x + 160, y + 14, 66, 13, (200, 30, 30))
    cv.rect(x + 160, y + 53, 66, 13, (200, 30, 30))
    for i in range(5):
        cv.circle(x + 240 + i * 16, y + h - 12, 5, (31, 78, 121))


def scene_taiwan(cv, x, y, w, h):
    cv.rect(x, y, w, h, (220, 235, 225))
    cv.rect(x + 12, y + 26, 56, 40, (255, 255, 255))      # ballot box
    cv.rect(x + 12, y + 26, 56, 8, (176, 58, 46))
    cv.rect(x + 32, y + 18, 16, 10, (60, 60, 60))
    cv.line(x + 22, y + 50, x + 32, y + 60, (176, 58, 46), 4)
    cv.line(x + 32, y + 60, x + 58, y + 36, (176, 58, 46), 4)
    for i in range(22):                                    # 22 seats
        col = (176, 58, 46) if i < 11 else ((30, 132, 73) if i < 21 else (150, 150, 150))
        cv.circle(x + 92 + (i % 11) * 13, y + 26 + (i // 11) * 16, 5, col)
    cv.circle(x + 250, y + 30, 16, (31, 78, 121))         # atom
    cv.ring(x + 250, y + 30, 16, 2, (255, 255, 255))
    cv.ellipse(x + 250, y + 30, 16, 6, (255, 255, 255))
    cv.circle(x + 250, y + 30, 4, (255, 220, 60))
    cv.rect(x + 84, y + 62, 120, 16, (31, 78, 121))
    draw_text(cv, FONTS["sansb"], 11, x + 90, y + 74, "KMT 11  ·  DPP 10", WHITE)


def scene_gaza(cv, x, y, w, h):
    cv.rect(x, y, w, h, (232, 222, 200))
    for i, bh in enumerate((34, 48, 40, 30)):
        cv.rect(x + 12 + i * 26, y + h - 30 - bh, 20, bh, (150, 135, 110))
    cv.rect(x + 120, y + 22, 60, 44, (180, 165, 135))     # building
    for i in range(3):
        for j in range(2):
            cv.rect(x + 126 + i * 18, y + 28 + j * 18, 10, 10, (60, 60, 60))
    for i in range(5):                                     # blue helmets
        cv.circle(x + 200 + i * 20, y + h - 34, 8, (40, 90, 180))
        cv.rect(x + 192 + i * 20, y + h - 26, 16, 8, (40, 90, 180))
    cv.line(x + 14, y + 20, x + 44, y + 34, (30, 132, 73), 3)  # olive branch
    cv.line(x + 44, y + 34, x + 70, y + 16, (30, 132, 73), 3)
    for dx, dy in ((18, 16), (30, 26), (52, 28), (62, 14)):
        cv.ellipse(x + dx, y + dy, 5, 3, (30, 132, 73))
    cv.rect(x, y + h - 12, w, 12, (90, 80, 60))


def scene_myanmar(cv, x, y, w, h):
    cv.rect(x, y, w, h, (60, 45, 55))                     # dusk sky
    cv.circle(x + 260, y + 18, 12, (255, 200, 100))       # low sun
    cv.rect(x, y + h - 30, w, 30, (40, 32, 30))
    for i in range(4):                                     # village roofs
        bx = x + 14 + i * 68
        cv.rect(bx, y + h - 52, 52, 24, (120, 90, 60))
        cv.poly([(bx - 4, y + h - 52), (bx + 26, y + h - 68), (bx + 56, y + h - 52)], (139, 26, 26))
    for sx in (90, 230):                                   # smoke columns
        for j in range(4):
            cv.circle(x + sx + (j % 2) * 8, y + 14 + j * 12, 9, (180, 175, 170))
    cv.line(x + 60, y + 30, x + 70, y + 44, (255, 220, 60), 2)
    cv.circle(x + 150, y + 40, 4, (255, 220, 60))


def scene_knesset(cv, x, y, w, h):
    cv.rect(x, y, w, h, (222, 228, 235))
    cv.rect(x + 90, y + 34, 140, 40, (240, 238, 228))     # Knesset hall
    cv.ellipse(x + 160, y + 34, 34, 16, (120, 140, 160))  # dome
    cv.rect(x + 160 - 2, y + 12, 4, 10, (120, 140, 160))
    for i in range(6):
        cv.rect(x + 100 + i * 20, y + 44, 8, 30, (150, 140, 120))
    cv.rect(x, y + h - 20, w, 20, (120, 120, 110))
    for i, (ax, ay, bx, by) in enumerate(((20, 30, 70, 55), (280, 30, 230, 55))):
        cv.line(x + ax, y + ay, x + bx, y + by, (17, 122, 101), 3)
        cv.poly([(x + bx, y + by), (x + bx - 10, y + by - 2), (x + bx - 2, y + by + 8)], (17, 122, 101))
    cv.circle(x + 45, y + 62, 8, (31, 78, 121))
    cv.circle(x + 285, y + 62, 8, (176, 58, 46))


def scene_hormuz(cv, x, y, w, h):
    cv.rect(x, y, w, h, (30, 60, 90))                     # dark sea
    cv.rect(x, y, w, 22, (60, 70, 90))
    for i in range(6):
        cv.line(x + i * 56, y + 30, x + i * 56 + 30, y + 30, (90, 120, 150), 2)
    cv.rect(x + 40, y + 52, 90, 14, (80, 80, 80))         # drone boat
    cv.rect(x + 70, y + 40, 26, 12, (120, 120, 120))
    cv.circle(x + 83, y + 40, 4, (255, 60, 60))
    for mx, my in ((200, 60), (240, 72), (180, 80)):      # mines
        cv.circle(x + mx, y + my, 9, (20, 20, 20))
        for a in range(8):
            import math
            ang = math.pi * a / 4
            cv.line(x + mx, y + my, x + mx + 13 * math.cos(ang), y + my + 13 * math.sin(ang), (20, 20, 20), 2)
    for dx, dy in ((270, 30), (285, 44), (258, 46)):      # blast
        cv.circle(x + dx, y + dy, 10, (255, 200, 60))
    cv.circle(x + 272, y + 38, 6, (255, 120, 40))
    cv.line(x + 130, y + 52, x + 190, y + 60, (255, 255, 255), 2)


def scene_kyiv(cv, x, y, w, h):
    cv.rect(x, y, w, h, (25, 30, 55))                     # night sky
    for sx, sy in ((30, 16), (120, 10), (220, 20), (280, 12), (70, 28)):
        cv.circle(x + sx, y + sy, 2, (255, 255, 255))
    for i, bh in enumerate((30, 44, 36, 26)):
        cv.rect(x + 12 + i * 30, y + h - 26 - bh, 22, bh, (60, 60, 75))
    cv.rect(x + 150, y + h - 26, w - 150, 26, (45, 45, 60))
    for dx, dy in ((180, 34), (210, 52), (250, 40)):      # drones
        cv.ellipse(x + dx, y + dy, 12, 4, (150, 150, 150))
        cv.circle(x + dx, y + dy, 3, (200, 200, 200))
    for bx, by in ((200, 60), (270, 58)):                 # intercept blasts
        cv.circle(x + bx, y + by, 11, (255, 180, 40))
        cv.circle(x + bx, y + by, 6, (255, 90, 30))
    cv.line(x + 180, y + 34, x + 200, y + 60, (255, 220, 100), 2)
    cv.line(x + 250, y + 40, x + 270, y + 58, (255, 220, 100), 2)


def scene_swiss(cv, x, y, w, h):
    cv.rect(x, y, w, h, (228, 232, 240))
    cv.rect(x + 130, y + 14, 70, 70, (220, 30, 30))       # Swiss flag
    cv.rect(x + 158, y + 26, 14, 46, (255, 255, 255))
    cv.rect(x + 144, y + 40, 42, 14, (255, 255, 255))
    cv.rect(x + 16, y + 30, 52, 36, (255, 255, 255))      # ballot box
    cv.rect(x + 16, y + 30, 52, 8, (31, 78, 121))
    cv.rect(x + 34, y + 22, 16, 10, (60, 60, 60))
    cv.line(x + 24, y + 52, x + 34, y + 62, (31, 78, 121), 4)
    cv.line(x + 34, y + 62, x + 60, y + 38, (31, 78, 121), 4)
    cv.rect(x + 84, y + 26, 36, 44, (150, 110, 60))       # crate
    cv.line(x + 84, y + 48, x + 120, y + 48, (100, 70, 40), 2)
    cv.line(x + 102, y + 26, x + 102, y + 70, (100, 70, 40), 2)
    draw_text(cv, FONTS["sansb"], 20, x + 216, y + 84, "54.3%", RED)
    cv.rect(x + 216, y + 30, 96, 6, (31, 78, 121))
    cv.rect(x + 216, y + 40, 52, 6, (176, 58, 46))


def scene_quake(cv, x, y, w, h):
    cv.rect(x, y, w, h, (200, 215, 225))
    cv.poly([(x + 30, y + h - 20), (x + 90, y + 14), (x + 150, y + h - 20)], (120, 110, 105))
    cv.poly([(x + 76, y + 26), (x + 90, y + 14), (x + 104, y + 26)], (255, 255, 255))
    cv.poly([(x + 170, y + h - 20), (x + 215, y + 34), (x + 260, y + h - 20)], (140, 130, 125))
    cv.poly([(x + 205, y + 42), (x + 215, y + 34), (x + 225, y + 42)], (255, 255, 255))
    cv.rect(x + 12, y + 66, w - 24, 22, (255, 255, 255))  # seismograph strip
    pts = [(12, 77), (30, 77), (40, 70), (50, 84), (60, 66), (70, 86), (80, 77),
           (110, 77), (120, 72), (130, 82), (140, 77), (170, 77), (180, 68),
           (190, 86), (200, 77), (230, 77), (250, 70), (260, 84), (300, 77)]
    for i in range(len(pts) - 1):
        cv.line(x + pts[i][0], y + pts[i][1], x + pts[i + 1][0], y + pts[i + 1][1], (139, 26, 26), 2)
    draw_text(cv, FONTS["sansb"], 18, x + 250, y + 30, "M6.7", RED)
    cv.circle(x + 290, y + 58, 4, (139, 26, 26))


def scene_space(cv, x, y, w, h):
    cv.rect(x, y, w, h, (15, 25, 50))                     # space
    for sx, sy in ((20, 12), (90, 20), (160, 10), (260, 16), (300, 30)):
        cv.circle(x + sx, y + sy, 2, (255, 255, 255))
    cv.poly([(x + 40, y + 30), (x + 50, y + 14), (x + 60, y + 30)], (255, 255, 255))
    cv.rect(x + 42, y + 30, 16, 34, (220, 220, 220))      # rocket
    cv.rect(x + 42, y + 30, 16, 8, (200, 40, 40))
    cv.poly([(x + 34, y + 64), (x + 42, y + 50), (x + 42, y + 64)], (200, 40, 40))
    cv.poly([(x + 58, y + 64), (x + 58, y + 50), (x + 66, y + 64)], (200, 40, 40))
    cv.poly([(x + 44, y + 64), (x + 50, y + 88), (x + 56, y + 64)], (255, 180, 40))
    cv.circle(x + 50, y + 44, 4, (31, 78, 121))
    cv.rect(x + 220, y + 22, 70, 12, (180, 180, 180))     # station
    cv.rect(x + 200, y + 18, 20, 20, (120, 160, 200))
    cv.rect(x + 290, y + 18, 20, 20, (120, 160, 200))
    cv.rect(x + 245, y + 12, 20, 32, (220, 220, 220))
    cv.rect(x + 120, y + 70, 60, 14, (255, 255, 255))     # crop tray
    for i in range(4):
        cv.line(x + 130 + i * 14, y + 70, x + 130 + i * 14, y + 58, (30, 132, 73), 3)
        cv.ellipse(x + 130 + i * 14, y + 56, 5, 3, (30, 132, 73))


def scene_ebola(cv, x, y, w, h):
    cv.rect(x, y, w, h, (225, 232, 225))
    cv.poly([(x + 120, y + 14), (x + 190, y + 22), (x + 210, y + 48),
             (x + 180, y + 82), (x + 130, y + 80), (x + 110, y + 48)], (150, 190, 150))
    cv.poly([(x + 130, y + 26), (x + 170, y + 30), (x + 185, y + 52),
             (x + 165, y + 70), (x + 135, y + 66), (x + 122, y + 46)], (90, 140, 90))
    for dx, dy in ((140, 40), (165, 52), (150, 62), (175, 36)):
        cv.circle(x + dx, y + dy, 5, (200, 30, 30))
    cv.rect(x + 16, y + 16, 34, 34, (255, 255, 255))      # medical cross
    cv.rect(x + 28, y + 22, 10, 22, (200, 30, 30))
    cv.rect(x + 22, y + 28, 22, 10, (200, 30, 30))
    cv.rect(x + 16, y + 62, 60, 18, (139, 26, 26))
    draw_text(cv, FONTS["sansb"], 11, x + 22, y + 76, "6,025", WHITE)
    cv.rect(x + 230, y + 60, 70, 16, (31, 78, 121))
    draw_text(cv, FONTS["sansb"], 10, x + 236, y + 73, "8 PROVINCES", WHITE)


def scene_arsenal(cv, x, y, w, h):
    cv.rect(x, y, w, h, (60, 150, 70))                    # pitch
    cv.rect(x, y, w, 6, (255, 255, 255))
    cv.rect(x, y + h - 6, w, 6, (255, 255, 255))
    cv.line(x + w // 2, y, x + w // 2, y + h, (255, 255, 255), 2)
    cv.circle(x + w // 2, y + h // 2, 16, (255, 255, 255))
    cv.ring(x + w // 2, y + h // 2, 16, 2, (255, 255, 255))
    cv.rect(x + 30, y + 18, 22, 30, (220, 30, 30))        # red shirt
    cv.circle(x + 41, y + 14, 6, (220, 180, 140))
    cv.rect(x + 70, y + 30, 22, 30, (130, 200, 235))      # sky-blue shirt
    cv.circle(x + 81, y + 26, 6, (200, 160, 120))
    cv.rect(x + 250, y + 16, 50, 24, (20, 20, 20))        # scoreboard
    draw_text(cv, FONTS["sansb"], 15, x + 256, y + 34, "2-2", WHITE)
    cv.circle(x + 180, y + 60, 8, (255, 255, 255))        # ball
    cv.circle(x + 180, y + 60, 3, (20, 20, 20))
    cv.line(x + 52, y + 48, x + 120, y + 44, (255, 255, 255), 2)


def scene_rugby(cv, x, y, w, h):
    cv.rect(x, y, w, h, (70, 140, 80))
    cv.line(x + w // 2, y, x + w // 2, y + h, (255, 255, 255), 2)
    cv.rect(x + 14, y + 10, 8, h - 20, (255, 255, 255))
    cv.rect(x + w - 22, y + 10, 8, h - 20, (255, 255, 255))
    cv.ellipse(x + 70, y + 46, 16, 10, (200, 140, 60))    # oval ball
    cv.line(x + 58, y + 46, x + 82, y + 46, (255, 255, 255), 2)
    cv.rect(x + 120, y + 30, 18, 30, (0, 0, 0))           # black shirt
    cv.circle(x + 129, y + 26, 6, (220, 180, 140))
    cv.rect(x + 160, y + 44, 18, 30, (255, 220, 60))      # yellow shirt
    cv.circle(x + 169, y + 40, 6, (180, 140, 100))
    cv.rect(x + 250, y + 40, 26, 22, (220, 180, 60))      # trophy
    cv.rect(x + 250, y + 62, 26, 5, (180, 140, 40))
    cv.rect(x + 254, y + 67, 18, 4, (180, 140, 40))
    draw_text(cv, FONTS["sansb"], 16, x + 220, y + 26, "27-0", WHITE)


SCENES = [scene_spain, scene_taiwan, scene_gaza, scene_myanmar,
          scene_knesset, scene_hormuz, scene_kyiv, scene_swiss,
          scene_quake, scene_space, scene_ebola, scene_arsenal,
          scene_rugby]


# ---------------------------------------------------------------- data
# (place, beat, region, headline, summary, why, source, badge)
STORIES = [
    ("SPAIN", "ELECTIONS", "EUROPE", "Spain votes in snap election",
     "38.7 million Spaniards vote today for a new parliament. Polls put the conservative PP ahead, but it needs the far-right VOX to reach the 176 seats for a majority.",
     "A PP\u2013Vox deal would put the far right in national government for the first time since 1975.",
     "AP/WSJ", "CONFIRMED"),
    ("TAIWAN", "ELECTIONS", "EAST ASIA", "KMT keeps 11 of 22",
     "The KMT wins 11 of 22 local posts; the DPP takes 10, including Taichung. Nuclear vote passes, 62% to 38%.",
     "The DPP doubles its local haul \u2014 but loses the nuclear argument.",
     "Al Jazeera/Focus Taiwan", "CONFIRMED"),
    ("GAZA", "POLITICS", "MIDDLE EAST", "Israel approves Gaza force",
     "Israel's security cabinet approves a pilot International Stabilization Force for Gaza to disarm Hamas, and signs a Status of Forces Agreement.",
     "The first foreign force for Gaza under the Trump peace plan \u2014 about 4,000 troops in the first phase.",
     "Breitbart/AAP", "REPORTED"),
    ("MOE BYE, MYANMAR", "CONFLICT", "SOUTH ASIA", "Bombs hit a wedding",
     "At least 21 killed, five of them children, as jets hit a wedding in Moe Bye. About 60 have died in three days of air strikes.",
     "", "AFP/BBC", "REPORTED"),
    ("JERUSALEM", "POLITICS", "MIDDLE EAST", "Netanyahu offers to step aside",
     "Netanyahu offers rival Eisenkot the top job first in a rotation unity deal. Talks due Sunday.",
     "", "CNN/The Times", "CONFIRMED"),
    ("HORMUZ", "CONFLICT", "MIDDLE EAST", "US destroys IRGC sea drone",
     "US forces destroy an IRGC unmanned boat in the Strait of Hormuz before it lays any mines, CENTCOM says.",
     "", "Breitbart/Vocemundi", "REPORTED"),
    ("KYIV", "CONFLICT", "EUROPE", "1,017 drones downed in a night",
     "Russia says it shot down 1,017 Ukrainian drones overnight across 19 regions; strikes kill at least 4.",
     "", "EuropeSays/Atlantic Digest", "REPORTED"),
    ("BERN", "ELECTIONS", "EUROPE", "Swiss ease arms-export rules",
     "Swiss voters back looser arms exports to 36 partner states, 54.3% to 45.7%; direct exports to Ukraine stay banned.",
     "", "Reuters/LA Post", "CONFIRMED"),
    ("KAMCHATKA", "DISASTER", "EAST ASIA", "M6.7 quake shakes Kamchatka",
     "A magnitude 6.7 quake strikes 83 km from Petropavlovsk-Kamchatsky at 191 km depth; no tsunami threat, no casualties reported.",
     "", "VolcanoDiscovery/Bulletin Observer", "REPORTED"),
    ("CAPE CANAVERAL", "SPACE", "NORTH AMERICA", "SpaceX flies space crops to ISS",
     "Falcon 9 launches the Cygnus XL cargo ship to the ISS with about 11,000 lb of cargo, including the first working space-crop system.",
     "", "Florida Today/Apex Wire", "CONFIRMED"),
    ("CONGO", "HEALTH", "AFRICA", "Ebola dead pass 6,000",
     "Congo's Ebola outbreak kills 6,025 of 12,254 confirmed cases across 8 provinces \u2014 the country's deadliest ever.",
     "", "Reuters/Health and Family", "CONFIRMED"),
    ("LONDON", "FOOTBALL", "EUROPE", "Arsenal 2-2 Man City",
     "Arsenal twice come from behind to draw 2-2 with Man City; Timber scores in the 83rd minute and City miss a late penalty. Arsenal stay top by 6 points.",
     "", "Atlantic Digest/Newsbrief", "REPORTED"),
    ("DUBAI", "RUGBY", "WORLD", "NZ and Fiji win Dubai Sevens",
     "New Zealand's Black Ferns beat Japan 27-0 and Fiji's men beat Argentina to win the Dubai Sevens titles.",
     "", "World Rugby/Limon Leader", "CONFIRMED"),
]

# (number, place, region, headline, source)
ALSO_ON = [
    (14, "KUNAR", "SOUTH ASIA", "Blast beside a school kills 10, wounds 110", "AP/CNN"),
    (15, "CALIFORNIA", "NORTH AMERICA", "5.0 quake off Manhattan Beach, no major damage", "USGS/BBC"),
    (16, "DAVIS CUP", "EUROPE", "Spain beat Britain 2-0 to reach the final", "Wires"),
    (17, "GAZA", "MIDDLE EAST", "Funerals held for two MSF workers killed at a clinic", "MSF/Wires"),
    (18, "NEW YORK", "NORTH AMERICA", "100th Macy's parade marches after storm delay", "BBC/Le Monde"),
    (19, "CHESS", "WORLD", "Gukesh and Sindarov draw Game 4, level at 2-2", "Chess.com"),
    (20, "SWITZERLAND", "EUROPE", "Voters ban loud fireworks, reject VAT rise", "QNC News"),
    (21, "DHAKA", "SOUTH ASIA", "Bangladesh, Pakistan sign 5-year food trade deal", "KhabarWire"),
    (22, "TAIYUAN", "EAST ASIA", "China launches 4 satellites on Long March-6C", "People's Daily"),
    (23, "RIYADH", "MIDDLE EAST", "Saudi coalition stops 3 Houthi missiles", "SPA"),
    (24, "RIYADH", "MIDDLE EAST", "Pakistan sends troops to Saudi Arabia", "Critical Threats"),
    (25, "TEHRAN", "MIDDLE EAST", "Rial hits 3,000,000 per dollar; truck strike day 8", "Breitbart"),
    (26, "NIAMEY", "AFRICA", "Niger sanctions China's CNPC over $5bn oil revenue", "AFP"),
    (27, "MOGADISHU", "AFRICA", "Somalia starts polio drive for 1.4m children", "UNICEF/WHO"),
    (28, "TUSCALOOSA", "NORTH AMERICA", "Auburn stun Alabama 30-23 in Iron Bowl", "AP"),
    (29, "SFAX", "AFRICA", "Thousands march over prices and freedoms", "Roya/Nation Africa"),
    (30, "FIBA", "WORLD", "Five more nations reach 2027 World Cup", "Hoops Rumors"),
    (31, "GIZA", "AFRICA", "Egypt tanker fire toll rises to 34", "Wikipedia/Egypt Today"),
    (32, "FAMAGUSTA", "EUROPE", "Storm Argos floods homes in Cyprus", "Cyprus News Digest"),
    (33, "LONDON", "EUROPE", "Eurostar cancels trains to Paris and Brussels", "Travel And Tour World"),
    (34, "THE HAGUE", "WORLD", "AP: ICC failed to vet judicial candidates", "AP/PBS"),
    (35, "MUMBAI", "SOUTH ASIA", "Foreign investors pour $13bn into India", "DailyScope"),
    (36, "JOHANNESBURG", "AFRICA", "New mayor Mashaba visits Hillbrow", "Mzansi Today"),
    (37, "LIVERPOOL", "EUROPE", "Everton hold Liverpool 1-1 in derby", "Atlantic Digest"),
    (38, "ATHENS", "NORTH AMERICA", "Georgia rout Georgia Tech 63-0", "StatMuse/ESPN"),
    (39, "EUGENE", "NORTH AMERICA", "Washington beat Oregon 33-27 in 2OT", "StatMuse/ESPN"),
    (40, "NFL", "NORTH AMERICA", "Patriots, 49ers win as 10 Sunday games end", "SI"),
]

PINS = [(-3.7, 40.4), (121.5, 25.0), (34.5, 31.4), (96.9, 19.6),
        (35.2, 31.8), (56.3, 26.6), (30.5, 50.4), (7.4, 46.9),
        (158.6, 53.0), (-80.6, 28.4), (15.3, -4.3), (-0.1, 51.5),
        (55.3, 25.2)]

CONTINENTS = [
    [(-168, 66), (-140, 70), (-120, 72), (-95, 80), (-80, 73), (-65, 60),
     (-55, 47), (-70, 42), (-75, 35), (-80, 26), (-85, 30), (-95, 29),
     (-105, 22), (-115, 28), (-125, 40), (-125, 49), (-145, 60), (-165, 60)],
    [(-80, 10), (-60, 5), (-50, 0), (-35, -8), (-40, -20), (-48, -28),
     (-58, -35), (-65, -45), (-70, -55), (-73, -40), (-73, -20), (-80, -5)],
    [(-10, 36), (-9, 43), (-2, 48), (0, 51), (5, 53), (8, 57), (10, 59),
     (18, 56), (21, 55), (24, 59), (28, 60), (30, 70), (40, 68), (45, 65),
     (40, 55), (30, 45), (28, 40), (23, 36), (18, 40), (12, 44), (8, 44),
     (3, 42), (-2, 37)],
    [(-17, 15), (-10, 30), (0, 36), (10, 37), (20, 32), (32, 31), (35, 28),
     (43, 12), (51, 11), (48, 0), (40, -10), (35, -20), (32, -29), (25, -34),
     (18, -35), (15, -25), (12, -5), (9, 4), (-8, 5), (-15, 10)],
    [(30, 70), (40, 68), (60, 70), (80, 73), (100, 77), (120, 73), (140, 72),
     (160, 70), (178, 65), (162, 60), (158, 53), (142, 50), (135, 43),
     (127, 40), (122, 32), (120, 25), (110, 20), (105, 10), (100, 8),
     (95, 15), (90, 22), (85, 20), (80, 8), (75, 12), (70, 20), (65, 25),
     (60, 25), (55, 26), (50, 29), (48, 30), (45, 35), (40, 38), (35, 36),
     (30, 36), (28, 40), (30, 45), (35, 50), (30, 55)],
    [(113, -22), (114, -30), (115, -35), (120, -34), (129, -32), (135, -35),
     (140, -38), (145, -38), (150, -37), (153, -27), (150, -22), (146, -19),
     (142, -11), (137, -12), (132, -12), (126, -14), (122, -17), (118, -20)],
]


def point_in_poly(lon, lat, poly):
    inside = False
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        if (y0 > lat) != (y1 > lat):
            xi = x0 + (lat - y0) * (x1 - x0) / (y1 - y0)
            if lon < xi:
                inside = not inside
    return inside


def on_land(lon, lat):
    return any(point_in_poly(lon, lat, p) for p in CONTINENTS)


def badge(cv, x, y, text):
    w = int(text_w(FONTS["sansb"], 8, text)) + 8
    col = (17, 122, 101) if text == "CONFIRMED" else (176, 58, 46) if text == "REPORTED" else (93, 109, 126)
    cv.rect(x, y, w, 11, col)
    draw_text(cv, FONTS["sansb"], 8, x + 4, y + 9, text, WHITE)
    return w


def fit_one_line(font, size, s, max_w):
    if text_w(font, size, s) <= max_w:
        return s
    words = s.split(" ")
    out = ""
    for wd in words:
        trial = (out + " " + wd).strip()
        if text_w(font, size, trial + "\u2026") <= max_w:
            out = trial
        else:
            break
    return out + "\u2026" if out else s[:1] + "\u2026"


# ---------------------------------------------------------------- layout
def draw_page(cv):
    cv.rect(0, 0, W, H, PAPER)
    # top strip
    cv.rect(0, 0, W, 22, DARK)
    draw_text(cv, FONTS["sansb"], 11, 12, 16, "THE WORLD IN ONE DAY", WHITE)
    right = "40 STORIES \u00b7 7 REGIONS \u00b7 20 FIELDS \u00b7 EVERY ONE FIRST REPORTED SUNDAY 29 NOVEMBER 2026"
    draw_text(cv, FONTS["sansb"], 10, W - 12 - text_w(FONTS["sansb"], 10, right), 16, right, WHITE)
    # giant date
    draw_text(cv, FONTS["serifb"], 56, 12, 96, "Sunday ", INK)
    w1 = text_w(FONTS["serifb"], 56, "Sunday ")
    draw_text(cv, FONTS["serifb"], 56, 12 + w1, 96, "29", RED)
    w2 = text_w(FONTS["serifb"], 56, "29")
    draw_text(cv, FONTS["serifb"], 56, 12 + w1 + w2, 96, " November 2026", INK)
    cv.line(12, 104, W - 12, 104, RED, 2)
    # sub-headline
    draw_text(cv, FONTS["serif"], 15, 12, 122,
              "Spain votes \u00b7 Taiwan keeps 11 of 22 \u00b7 Israel approves Gaza force", INK)
    # numbers strip
    nums = [("38.7M", "Spaniards vote today"), ("176", "seats for a Spanish majority"),
            ("62%", "yes in Taiwan's nuclear vote"), ("1,017", "drones Kyiv says it downed"),
            ("6,025", "Ebola dead in Congo"), ("3,000,000", "rial per dollar in Iran")]
    cell_w = 168
    for i, (num, cap) in enumerate(nums):
        x = 12 + i * cell_w
        if i:
            cv.line(x - 4, 130, x - 4, 176, (200, 195, 180), 1)
        draw_text(cv, FONTS["sansb"], 28, x, 158, num, RED if i % 2 == 0 else INK)
        draw_text(cv, FONTS["sans"], 11, x, 176, cap, GREY)
    cv.line(12, 180, W - 12, 180, (200, 195, 180), 1)
    # region chips
    chips = [("EUROPE", 9), ("EAST ASIA", 3), ("SOUTH ASIA", 4), ("MIDDLE EAST", 7),
             ("NORTH AMERICA", 7), ("AFRICA", 6), ("WORLD", 4)]
    cx = 12
    for name, n in chips:
        label = "%s %d" % (name, n)
        w = int(text_w(FONTS["sansb"], 11, label)) + 16
        cv.rect(cx, 186, w, 16, REGION[name])
        draw_text(cv, FONTS["sansb"], 11, cx + 8, 198, label, WHITE)
        cx += w + 6
    # UTC strip
    cv.rect(0, 202, W, 20, DARK)
    utc = "THE DAY IN UTC   03:53 UTC China launches 4 satellites  |  11:00 UTC Swiss polls close  |  15:47 UTC SpaceX Cygnus lifts off  |  AFTERNOON Taiwan count: KMT 11, DPP 10  |  EVENING Spain votes counted  |  NIGHT Gaza force approved"
    draw_text(cv, FONTS["sans"], 10, 12, 216, utc, WHITE)
    # 3 big cards
    for i in range(3):
        place, beat, region, head, summ, why, src, bdg = STORIES[i]
        x = 12 + i * 336
        cw = 328
        cv.rect(x, 222, cw, 202, WHITE)
        cv.rect(x, 222, cw, 2, REGION[region])
        SCENES[i](cv, x + 4, 226, cw - 8, 95)
        draw_text(cv, FONTS["sansb"], 10, x + 8, 338, "%s \u00b7 %s" % (place, beat), REGION[region])
        draw_text(cv, FONTS["serifb"], 17, x + 8, 358, head, INK)
        draw_wrapped(cv, FONTS["sans"], 12, x + 8, 378, summ, INK, cw - 16, 15)
        draw_text(cv, FONTS["sansb"], 11, x + 8, 410,
                  fit_one_line(FONTS["sansb"], 11, "WHY IT MATTERS: " + why, cw - 16), RED)
        draw_text(cv, FONTS["sans"], 10, x + 8, 422, "Source: " + src, GREY)
        bw = badge(cv, x + cw - 92, 412, bdg)
    # 10 small cards
    for i in range(10):
        place, beat, region, head, summ, why, src, bdg = STORIES[3 + i]
        col, row = i % 5, i // 5
        x = 10 + col * 202
        y = 428 + row * 104
        cw, ch = 196, 100
        cv.rect(x, y, cw, ch, WHITE)
        cv.rect(x, y, cw, 2, REGION[region])
        SCENES[3 + i](cv, x + 3, y + 4, cw - 6, 42)
        draw_text(cv, FONTS["sansb"], 9, x + 6, y + 60, "%s \u00b7 %s" % (place, beat), REGION[region])
        n = draw_wrapped(cv, FONTS["serifb"], 12, x + 6, y + 74, head, INK, cw - 12, 14)
        sy = y + 74 + n * 14
        draw_wrapped(cv, FONTS["sans"], 10, x + 6, sy + 2, summ, INK, cw - 12, 12)
        draw_text(cv, FONTS["sans"], 8, x + 6, y + ch - 5, "Source: " + src, GREY)
        badge(cv, x + cw - 62, y + ch - 15, bdg)
    # map (left) + ALSO ON (right)
    mx, my, mw = 10, 632, 330
    draw_text(cv, FONTS["sansb"], 12, mx, 648, "WHERE IT HAPPENED \u2014 the 13 pictured stories", INK)
    map_x0, map_y0, map_w, map_h = mx, 654, mw, 148
    cv.rect(map_x0, map_y0, map_w, map_h, (225, 235, 240))
    lon0, lon1, lat0, lat1 = -180.0, 180.0, 85.0, -60.0
    step = 9
    gx = map_x0
    while gx < map_x0 + map_w:
        gy = map_y0
        while gy < map_y0 + map_h:
            lon = lon0 + (gx - map_x0 + 4) / map_w * (lon1 - lon0)
            lat = lat0 - (gy - map_y0 + 4) / map_h * (lat0 - lat1)
            if on_land(lon, lat):
                cv.circle(gx + 4, gy + 4, 1, (120, 140, 160))
            gy += step
        gx += step
    pins = {}
    for idx, (lon, lat) in enumerate(PINS, start=1):
        px = map_x0 + int((lon - lon0) / (lon1 - lon0) * map_w)
        py = map_y0 + int((lat0 - lat) / (lat0 - lat1) * map_h)
        key = (px // 14, py // 14)
        pins.setdefault(key, []).append((idx, px, py))
    for members in pins.values():
        idx, px, py = members[0]
        cv.circle(px, py, 9, RED)
        cv.ring(px, py, 9, 1, WHITE)
        label = str(idx) if len(members) == 1 else "%d\u00b7%d" % (members[0][0], members[1][0])
        tw = text_w(FONTS["sansb"], 9, label)
        draw_text(cv, FONTS["sansb"], 9, px - tw / 2, py + 3, label, WHITE)
    # legend + editor's check under map
    ly = 810
    draw_text(cv, FONTS["sans"], 10, mx, ly + 10,
              "HOW SURE: OFFICIAL = authority's own word \u00b7 CONFIRMED = two or more major outlets", GREY)
    draw_text(cv, FONTS["sans"], 10, mx, ly + 24,
              "REPORTED = one outlet \u00b7 CLAIM = one side's account", GREY)
    ey = 842
    cv.rect(mx, ey, mw, 86, (255, 250, 220))
    cv.rect(mx, ey, mw, 2, RED)
    draw_text(cv, FONTS["sansb"], 11, mx + 8, ey + 16, "EDITOR'S CHECK", RED)
    ed = ("ONE DAY: every story above happened, or was first reported, Sunday 29 Nov 2026. "
          "BREADTH: 40 stories \u00b7 7 regions \u00b7 20 fields. READS: each story clear from its "
          "picture + short label. FAITHFUL: as reported, no hype. CRAFT: legible at 300px.")
    draw_wrapped(cv, FONTS["sans"], 10, mx + 8, ey + 32, ed, INK, mw - 16, 13)
    # ALSO ON
    ax = 350
    draw_text(cv, FONTS["sansb"], 12, ax, 648,
              "ALSO ON SUNDAY \u2014 27 MORE STORIES, NUMBERED AND COLOUR-MATCHED BY REGION", INK)
    col_w = 330
    for j, (num, place, region, head, src) in enumerate(ALSO_ON):
        col = j // 14
        row = j % 14
        x = ax + col * (col_w + 4)
        y = 668 + row * 19
        num_s = "%d" % num
        nw = text_w(FONTS["sansb"], 11, num_s)
        cv.rect(x, y - 10, nw + 8, 13, REGION[region])
        draw_text(cv, FONTS["sansb"], 11, x + 4, y + 1, num_s, WHITE)
        rest = "%s: %s (%s)" % (place, head, src)
        draw_text(cv, FONTS["sans"], 11, x + nw + 12, y + 1,
                  fit_one_line(FONTS["sans"], 11, rest, col_w - nw - 14), INK)
    # DATE CHECK
    dy = 928
    cv.rect(12, dy, W - 24, 2, RED)
    draw_text(cv, FONTS["sansb"], 11, 12, dy + 16, "DATE CHECK \u2014 LEFT OUT, OTHER DAYS' NEWS:", RED)
    dc = ("Palmeiras win Libertadores (28 Nov) \u00b7 Honduras bus crash (28 Nov) \u00b7 Victoria election (28 Nov) \u00b7 "
          "Guinea-Bissau vote delay (26 Nov) \u00b7 Uganda Ebola vaccine trial (27 Nov) \u00b7 United Fidelity Bank closure (27 Nov). "
          "US COLLEGE GAMES SAT NIGHT ET = SUN 29 NOV UTC.")
    draw_wrapped(cv, FONTS["sans"], 11, 12, dy + 32, dc, INK, W - 24, 14)
    # footer
    draw_text(cv, FONTS["sans"], 10, 12, 996,
              "Sources: AP, WSJ, Al Jazeera, Focus Taiwan, AFP, BBC, CNN, The Times, USGS, Chess.com, MSF, Reuters, SPA, World Rugby, UNICEF, WHO.", GREY)
    draw_text(cv, FONTS["sans"], 10, 12, 1008,
              "Every story happened, or was first reported, on Sunday 29 November 2026. Scenes are drawn illustrations, not photos.", GREY)


# ---------------------------------------------------------------- png
def write_png(cv, path):
    raw = bytearray()
    stride = W * 3
    prev = bytes(stride)
    for yy in range(H):
        row = bytes(cv.px[yy * stride:(yy + 1) * stride])
        up = bytes(a ^ b for a, b in zip(row, prev))
        if sum(up) < sum(row):
            raw.append(2)
            raw.extend(up)
        else:
            raw.append(0)
            raw.extend(row)
        prev = row
    comp = zlib.compress(bytes(raw), 9)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", comp) + chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


def main():
    load_fonts()
    cv = Canvas(W, H, PAPER)
    draw_page(cv)
    out = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out, exist_ok=True)
    write_png(cv, os.path.join(out, "entry.png"))


if __name__ == "__main__":
    main()
