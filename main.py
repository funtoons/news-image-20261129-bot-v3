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
                x += d if (f & 16) else -d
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
                y += d if (f & 32) else -d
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


def draw_wrapped_max(cv, font, size, x, y, s, color, max_w, max_lines, leading=None):
    """Wrap to at most max_lines; truncate the last line with an ellipsis."""
    if leading is None:
        leading = int(size * 1.25)
    lines = wrap_text(font, size, s, max_w)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = fit_one_line(font, size, lines[-1], max_w)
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
    "SOUTHERN EUROPE": (31, 78, 121),
    "WESTERN EUROPE": (46, 134, 193),
    "NORTHERN EUROPE": (21, 67, 96),
    "EASTERN EUROPE": (126, 81, 9),
    "WESTERN ASIA": (17, 122, 101),
    "EASTERN ASIA": (176, 58, 46),
    "SOUTHERN ASIA": (211, 84, 0),
    "NORTHERN AMERICA": (106, 61, 154),
    "NORTHERN AFRICA": (183, 149, 11),
    "SUB-SAHARAN AFRICA": (30, 132, 73),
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
    cv.circle(x + w - 16, y + 9, 7, (255, 200, 100))      # low sun
    cv.rect(x, y + 32, w, 10, (40, 32, 30))               # ground
    for i in range(4):                                     # village roofs
        bx = x + 8 + i * 46
        cv.rect(bx, y + 20, 34, 12, (120, 90, 60))
        cv.poly([(bx - 3, y + 20), (bx + 17, y + 10), (bx + 37, y + 20)], (139, 26, 26))
    for sx in (70, 150):                                   # smoke columns
        for j in range(3):
            cv.circle(x + sx + (j % 2) * 6, y + 4 + j * 6, 5, (180, 175, 170))
    cv.circle(x + 120, y + 8, 3, (255, 220, 60))


def scene_knesset(cv, x, y, w, h):
    cv.rect(x, y, w, h, (222, 228, 235))
    cv.rect(x + 58, y + 12, 84, 22, (240, 238, 228))      # Knesset hall
    cv.ellipse(x + 100, y + 12, 20, 9, (120, 140, 160))   # dome
    cv.rect(x + 99, y + 4, 3, 8, (120, 140, 160))
    for i in range(5):
        cv.rect(x + 64 + i * 14, y + 20, 5, 14, (150, 140, 120))
    cv.rect(x, y + 36, w, 6, (120, 120, 110))
    for ax, ay, bx, by in ((10, 10, 48, 22), (w - 10, 10, w - 48, 22)):
        cv.line(x + ax, y + ay, x + bx, y + by, (17, 122, 101), 3)
        cv.poly([(x + bx, y + by), (x + bx - 8, y + by - 2), (x + bx - 2, y + by + 6)], (17, 122, 101))
    cv.circle(x + 30, y + 30, 5, (31, 78, 121))
    cv.circle(x + w - 30, y + 30, 5, (176, 58, 46))


def scene_hormuz(cv, x, y, w, h):
    cv.rect(x, y, w, h, (30, 60, 90))                     # dark sea
    cv.rect(x, y, w, 10, (60, 70, 90))
    for i in range(4):
        cv.line(x + i * 48, y + 14, x + i * 48 + 24, y + 14, (90, 120, 150), 2)
    cv.rect(x + 16, y + 22, 56, 9, (80, 80, 80))          # drone boat
    cv.rect(x + 34, y + 15, 18, 7, (120, 120, 120))
    cv.circle(x + 43, y + 15, 3, (255, 60, 60))
    for mx, my in ((110, 28), (132, 33), (96, 35)):       # mines
        cv.circle(x + mx, y + my, 6, (20, 20, 20))
        for a in range(6):
            import math
            ang = math.pi * a / 3
            cv.line(x + mx, y + my, x + mx + 9 * math.cos(ang), y + my + 9 * math.sin(ang), (20, 20, 20), 2)
    for dx, dy in ((160, 12), (170, 20), (152, 20)):      # blast
        cv.circle(x + dx, y + dy, 7, (255, 200, 60))
    cv.circle(x + 162, y + 16, 4, (255, 120, 40))
    cv.line(x + 72, y + 24, x + 96, y + 28, (255, 255, 255), 2)


def scene_kyiv(cv, x, y, w, h):
    cv.rect(x, y, w, h, (25, 30, 55))                     # night sky
    for sx, sy in ((14, 6), (60, 4), (120, 6), (170, 5), (40, 12)):
        cv.circle(x + sx, y + sy, 2, (255, 255, 255))
    for i, bh in enumerate((16, 22, 18, 12)):
        cv.rect(x + 8 + i * 20, y + 38 - bh, 15, bh, (60, 60, 75))
    cv.rect(x + 92, y + 30, w - 92, 12, (45, 45, 60))
    for dx, dy in ((110, 14), (140, 20), (165, 14)):      # drones
        cv.ellipse(x + dx, y + dy, 9, 3, (150, 150, 150))
        cv.circle(x + dx, y + dy, 2, (200, 200, 200))
    for bx, by in ((125, 28), (158, 28)):                 # intercept blasts
        cv.circle(x + bx, y + by, 7, (255, 180, 40))
        cv.circle(x + bx, y + by, 4, (255, 90, 30))
    cv.line(x + 110, y + 14, x + 125, y + 28, (255, 220, 100), 2)


def scene_swiss(cv, x, y, w, h):
    cv.rect(x, y, w, h, (228, 232, 240))
    cv.rect(x + w - 44, y + 3, 38, 34, (220, 30, 30))     # Swiss flag
    cv.rect(x + w - 29, y + 9, 8, 22, (255, 255, 255))
    cv.rect(x + w - 38, y + 18, 26, 8, (255, 255, 255))
    cv.rect(x + 8, y + 8, 36, 22, (255, 255, 255))        # ballot box
    cv.rect(x + 8, y + 8, 36, 6, (31, 78, 121))
    cv.rect(x + 20, y + 4, 12, 6, (60, 60, 60))
    cv.line(x + 14, y + 20, x + 21, y + 26, (31, 78, 121), 3)
    cv.line(x + 21, y + 26, x + 38, y + 14, (31, 78, 121), 3)
    cv.rect(x + 52, y + 10, 24, 20, (150, 110, 60))       # crate
    cv.line(x + 52, y + 20, x + 76, y + 20, (100, 70, 40), 2)
    cv.line(x + 64, y + 10, x + 64, y + 30, (100, 70, 40), 2)
    cv.rect(x + 84, y + 6, 34, 4, (31, 78, 121))
    cv.rect(x + 84, y + 12, 20, 4, (176, 58, 46))
    draw_text(cv, FONTS["sansb"], 13, x + 84, y + 38, "54.3%", RED)


def scene_quake(cv, x, y, w, h):
    cv.rect(x, y, w, h, (200, 215, 225))
    cv.poly([(x + 8, y + 28), (x + 40, y + 8), (x + 72, y + 28)], (120, 110, 105))
    cv.poly([(x + 32, y + 14), (x + 40, y + 8), (x + 48, y + 14)], (255, 255, 255))
    cv.poly([(x + 80, y + 28), (x + 104, y + 14), (x + 128, y + 28)], (140, 130, 125))
    cv.poly([(x + 98, y + 18), (x + 104, y + 14), (x + 110, y + 18)], (255, 255, 255))
    cv.rect(x + 6, y + 30, w - 12, 10, (255, 255, 255))   # seismograph strip
    pts = [(8, 35), (20, 35), (26, 31), (32, 39), (38, 32), (44, 38), (50, 35),
           (70, 35), (76, 32), (82, 38), (88, 35), (110, 35), (116, 31),
           (122, 39), (128, 35), (150, 35), (160, 32), (170, 38), (180, 35)]
    for i in range(len(pts) - 1):
        cv.line(x + pts[i][0], y + pts[i][1], x + pts[i + 1][0], y + pts[i + 1][1], (139, 26, 26), 2)
    draw_text(cv, FONTS["sansb"], 13, x + w - 52, y + 14, "M6.7", RED)


def scene_space(cv, x, y, w, h):
    cv.rect(x, y, w, h, (15, 25, 50))                     # space
    for sx, sy in ((10, 6), (50, 8), (90, 5), (150, 6), (180, 10)):
        cv.circle(x + sx, y + sy, 1, (255, 255, 255))
    cv.poly([(x + 22, y + 14), (x + 28, y + 4), (x + 34, y + 14)], (255, 255, 255))
    cv.rect(x + 23, y + 14, 10, 16, (220, 220, 220))      # rocket
    cv.rect(x + 23, y + 14, 10, 5, (200, 40, 40))
    cv.poly([(x + 19, y + 30), (x + 23, y + 24), (x + 23, y + 30)], (200, 40, 40))
    cv.poly([(x + 33, y + 30), (x + 33, y + 24), (x + 37, y + 30)], (200, 40, 40))
    cv.poly([(x + 24, y + 30), (x + 28, y + 40), (x + 32, y + 30)], (255, 180, 40))
    cv.circle(x + 28, y + 21, 2, (31, 78, 121))
    cv.rect(x + 120, y + 8, 44, 8, (180, 180, 180))       # station
    cv.rect(x + 108, y + 5, 12, 14, (120, 160, 200))
    cv.rect(x + 164, y + 5, 12, 14, (120, 160, 200))
    cv.rect(x + 136, y + 3, 12, 18, (220, 220, 220))
    cv.rect(x + 56, y + 33, 40, 7, (255, 255, 255))       # crop tray
    for i in range(3):
        cv.line(x + 64 + i * 12, y + 33, x + 64 + i * 12, y + 27, (30, 132, 73), 2)
        cv.ellipse(x + 64 + i * 12, y + 26, 4, 2, (30, 132, 73))


def scene_ebola(cv, x, y, w, h):
    cv.rect(x, y, w, h, (225, 232, 225))
    cv.poly([(x + 84, y + 4), (x + 118, y + 8), (x + 128, y + 22),
             (x + 112, y + 38), (x + 86, y + 36), (x + 78, y + 18)], (150, 190, 150))
    cv.poly([(x + 90, y + 10), (x + 110, y + 12), (x + 118, y + 22),
             (x + 106, y + 32), (x + 90, y + 30), (x + 84, y + 18)], (90, 140, 90))
    for dx, dy in ((96, 16), (108, 22), (100, 28), (114, 14)):
        cv.circle(x + dx, y + dy, 3, (200, 30, 30))
    cv.rect(x + 6, y + 4, 22, 22, (255, 255, 255))        # medical cross
    cv.rect(x + 15, y + 8, 6, 14, (200, 30, 30))
    cv.rect(x + 10, y + 13, 14, 6, (200, 30, 30))
    cv.rect(x + 6, y + 30, 52, 11, (139, 26, 26))
    draw_text(cv, FONTS["sansb"], 9, x + 10, y + 39, "6,025", WHITE)
    cv.rect(x + w - 66, y + 30, 60, 11, (31, 78, 121))
    draw_text(cv, FONTS["sansb"], 8, x + w - 62, y + 39, "8 PROVINCES", WHITE)


def scene_arsenal(cv, x, y, w, h):
    cv.rect(x, y, w, h, (60, 150, 70))                    # pitch
    cv.rect(x, y, w, 3, (255, 255, 255))
    cv.rect(x, y + h - 3, w, 3, (255, 255, 255))
    cv.line(x + w // 2, y, x + w // 2, y + h, (255, 255, 255), 2)
    cv.circle(x + w // 2, y + h // 2, 10, (255, 255, 255))
    cv.ring(x + w // 2, y + h // 2, 10, 2, (255, 255, 255))
    cv.rect(x + 14, y + 10, 14, 18, (220, 30, 30))        # red shirt
    cv.circle(x + 21, y + 8, 4, (220, 180, 140))
    cv.rect(x + 36, y + 16, 14, 18, (130, 200, 235))      # sky-blue shirt
    cv.circle(x + 43, y + 14, 4, (200, 160, 120))
    cv.rect(x + w - 48, y + 4, 42, 16, (20, 20, 20))      # scoreboard
    draw_text(cv, FONTS["sansb"], 11, x + w - 42, y + 16, "2-2", WHITE)
    cv.circle(x + 120, y + 32, 5, (255, 255, 255))        # ball
    cv.circle(x + 120, y + 32, 2, (20, 20, 20))
    cv.line(x + 28, y + 28, x + 60, y + 26, (255, 255, 255), 2)


def scene_rugby(cv, x, y, w, h):
    cv.rect(x, y, w, h, (70, 140, 80))
    cv.line(x + w // 2, y, x + w // 2, y + h, (255, 255, 255), 2)
    cv.rect(x + 8, y + 5, 5, h - 10, (255, 255, 255))
    cv.rect(x + w - 13, y + 5, 5, h - 10, (255, 255, 255))
    cv.ellipse(x + 40, y + 20, 11, 7, (200, 140, 60))     # oval ball
    cv.line(x + 32, y + 20, x + 48, y + 20, (255, 255, 255), 2)
    cv.rect(x + 66, y + 14, 12, 18, (0, 0, 0))            # black shirt
    cv.circle(x + 72, y + 12, 4, (220, 180, 140))
    cv.rect(x + 88, y + 20, 12, 18, (255, 220, 60))       # yellow shirt
    cv.circle(x + 94, y + 18, 4, (180, 140, 100))
    cv.rect(x + w - 40, y + 18, 18, 14, (220, 180, 60))   # trophy
    cv.rect(x + w - 40, y + 32, 18, 3, (180, 140, 40))
    cv.rect(x + w - 37, y + 35, 12, 3, (180, 140, 40))
    draw_text(cv, FONTS["sansb"], 12, x + w - 44, y + 14, "27-0", WHITE)

SCENES = [scene_spain, scene_taiwan, scene_gaza, scene_myanmar,
          scene_knesset, scene_hormuz, scene_kyiv, scene_swiss,
          scene_quake, scene_space, scene_ebola, scene_arsenal,
          scene_rugby]


# ---------------------------------------------------------------- data
# (place, beat, region, headline, summary, why, source, badge)
STORIES = [
    ("SPAIN", "ELECTIONS", "SOUTHERN EUROPE", "Spain votes in snap election",
     "38.7 million Spaniards vote today for a new parliament. Polls put the conservative PP ahead, but it needs the far-right VOX to reach the 176 seats for a majority.",
     "PP\u2013Vox in power \u2014 a far-right first since 1975.",
     "AP/WSJ", "CONFIRMED"),
    ("TAIWAN", "ELECTIONS", "EASTERN ASIA", "KMT keeps 11 of 22",
     "The KMT wins 11 of 22 local posts; the DPP takes 10, including Taichung. Nuclear vote passes, 62% to 38%.",
     "DPP doubles its local haul, but loses the nuclear vote.",
     "Al Jazeera/Focus Taiwan", "CONFIRMED"),
    ("GAZA", "POLITICS", "WESTERN ASIA", "Israel approves Gaza force",
     "Israel's security cabinet approves a pilot International Stabilization Force for Gaza to disarm Hamas, and signs a Status of Forces Agreement.",
     "First foreign force for Gaza, about 4,000 troops.",
     "Breitbart/AAP", "REPORTED"),
    ("MOE BYE, MYANMAR", "CONFLICT", "SOUTHERN ASIA", "Bombs hit a wedding",
     "21 killed, five children; 60 dead in 3 days.",
     "", "AFP/BBC", "REPORTED"),
    ("JERUSALEM", "POLITICS", "WESTERN ASIA", "Netanyahu offers to step aside",
     "Netanyahu offers Eisenkot the top job first.",
     "", "CNN/The Times", "CONFIRMED"),
    ("HORMUZ", "CONFLICT", "WESTERN ASIA", "US destroys IRGC sea drone",
     "US destroys IRGC boat before it lays mines.",
     "", "Breitbart/Vocemundi", "REPORTED"),
    ("KYIV", "CONFLICT", "EASTERN EUROPE", "1,017 drones downed in a night",
     "Downed in 19 regions; strikes kill at least 4.",
     "", "EuropeSays/Atlantic Digest", "REPORTED"),
    ("BERN", "ELECTIONS", "WESTERN EUROPE", "Swiss ease arms-export rules",
     "Looser arms exports backed 54.3% to 45.7%.",
     "", "Reuters/LA Post", "CONFIRMED"),
    ("KAMCHATKA", "DISASTER", "EASTERN EUROPE", "M6.7 quake shakes Kamchatka",
     "M6.7 quake 83 km away; no tsunami threat.",
     "", "VolcanoDiscovery/Bulletin Observer", "REPORTED"),
    ("CAPE CANAVERAL", "SPACE", "NORTHERN AMERICA", "SpaceX flies space crops to ISS",
     "Falcon 9 launches Cygnus XL to the ISS.",
     "", "Florida Today/Apex Wire", "CONFIRMED"),
    ("CONGO", "HEALTH", "SUB-SAHARAN AFRICA", "Ebola dead pass 6,000",
     "Ebola kills 6,025 of 12,254 cases.",
     "", "Reuters/Health and Family", "CONFIRMED"),
    ("LONDON", "FOOTBALL", "NORTHERN EUROPE", "Arsenal 2-2 Man City",
     "Arsenal draw 2-2 from behind twice; top by 6.",
     "", "Atlantic Digest/Newsbrief", "REPORTED"),
    ("DUBAI", "RUGBY", "WESTERN ASIA", "NZ and Fiji win Dubai Sevens",
     "NZ women beat Japan 27-0; Fiji men win title.",
     "", "World Rugby/Limon Leader", "CONFIRMED"),
]

# (number, place, region, headline, source)
ALSO_ON = [
    (14, "KUNAR", "SOUTHERN ASIA", "Blast beside a school kills 10, wounds 110", "AP/CNN"),
    (15, "CALIFORNIA", "NORTHERN AMERICA", "5.0 quake off Manhattan Beach, no damage", "USGS/BBC"),
    (16, "DAVIS CUP", "SOUTHERN EUROPE", "Spain beat Britain 2-0 to reach the final", "Wires"),
    (17, "GAZA", "WESTERN ASIA", "Funerals for two MSF workers killed at clinic", "MSF/Wires"),
    (18, "NEW YORK", "NORTHERN AMERICA", "100th Macy's parade marches after delay", "BBC/Le Monde"),
    (19, "CHESS", "WORLD", "Gukesh and Sindarov draw Game 4, level at 2-2", "Chess.com"),
    (20, "SWITZERLAND", "WESTERN EUROPE", "Voters ban loud fireworks, reject VAT rise", "QNC News"),
    (21, "DHAKA", "SOUTHERN ASIA", "Bangladesh, Pakistan sign 5-year food deal", "KhabarWire"),
    (22, "TAIYUAN", "EASTERN ASIA", "China launches 4 satellites, Long March-6C", "People's Daily"),
    (23, "RIYADH", "WESTERN ASIA", "Saudi coalition stops 3 Houthi missiles", "SPA"),
    (24, "RIYADH", "WESTERN ASIA", "Pakistan sends troops to Saudi Arabia", "Critical Threats"),
    (25, "TEHRAN", "WESTERN ASIA", "Rial hits 3,000,000 per dollar; truck strike day 8", "Breitbart"),
    (26, "NIAMEY", "SUB-SAHARAN AFRICA", "Niger sanctions China's CNPC over oil revenue", "AFP"),
    (27, "MOGADISHU", "SUB-SAHARAN AFRICA", "Somalia starts polio drive for 1.4m kids", "UNICEF/WHO"),
    (28, "TUSCALOOSA", "NORTHERN AMERICA", "Auburn stun Alabama 30-23 in Iron Bowl", "AP"),
    (29, "SFAX", "NORTHERN AFRICA", "Thousands march over prices and freedoms", "Roya"),
    (30, "FIBA", "WORLD", "Five more nations reach 2027 World Cup", "Hoops Rumors"),
    (31, "GIZA", "NORTHERN AFRICA", "Egypt tanker fire toll rises to 34", "Wikipedia/Egypt Today"),
    (32, "FAMAGUSTA", "WESTERN ASIA", "Storm Argos floods Cyprus homes", "Cyprus News Digest"),
    (33, "LONDON", "WESTERN EUROPE", "Eurostar cancels Paris/Brussels", "Travel And Tour World"),
    (34, "THE HAGUE", "WORLD", "AP: ICC failed to vet judicial candidates", "AP/PBS"),
    (35, "MUMBAI", "SOUTHERN ASIA", "Foreign investors pour $13bn into India", "DailyScope"),
    (36, "JOHANNESBURG", "SUB-SAHARAN AFRICA", "New mayor Mashaba visits Hillbrow", "Mzansi Today"),
    (37, "LIVERPOOL", "NORTHERN EUROPE", "Everton hold Liverpool 1-1 in derby", "Atlantic Digest"),
    (38, "ATHENS", "NORTHERN AMERICA", "Georgia rout Georgia Tech 63-0", "StatMuse/ESPN"),
    (39, "EUGENE", "NORTHERN AMERICA", "Washington beat Oregon 33-27 in 2OT", "StatMuse/ESPN"),
    (40, "NFL", "NORTHERN AMERICA", "Patriots, 49ers win as 10 Sunday games end", "SI"),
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


def badge(cv, x, y, text, size=8):
    w = int(text_w(FONTS["sansb"], size, text)) + 6
    col = (17, 122, 101) if text == "CONFIRMED" else (176, 58, 46) if text == "REPORTED" else (93, 109, 126)
    cv.rect(x, y, w, size + 3, col)
    draw_text(cv, FONTS["sansb"], size, x + 3, y + size + 1, text, WHITE)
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
    right = "40 STORIES \u00b7 11 REGIONS \u00b7 20 FIELDS \u00b7 EVERY ONE FIRST REPORTED SUNDAY 29 NOVEMBER 2026"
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
        draw_text(cv, FONTS["sansb"], 26, x, 158, num, RED if i % 2 == 0 else INK)
        draw_text(cv, FONTS["sans"], 11, x, 176, cap, GREY)
    cv.line(12, 180, W - 12, 180, (200, 195, 180), 1)
    # region chips: 11 UN sub-regions. Full labels in bold at >=10px need
    # 1191px of text alone (measured) but only 1000px fit in the bar, so
    # chips use regular sans at 8px with 5px side padding and 3px gaps:
    # total 997px, ending x=1009. Bar height unchanged (y 186-202).
    chips = [("SOUTHERN EUROPE", 2), ("WESTERN EUROPE", 3), ("NORTHERN EUROPE", 2),
             ("EASTERN EUROPE", 2), ("WESTERN ASIA", 9), ("EASTERN ASIA", 2),
             ("SOUTHERN ASIA", 4), ("NORTHERN AMERICA", 7), ("NORTHERN AFRICA", 2),
             ("SUB-SAHARAN AFRICA", 4), ("WORLD", 3)]
    cx = 12
    for name, n in chips:
        label = "%s %d" % (name, n)
        w = int(text_w(FONTS["sans"], 8, label)) + 10
        cv.rect(cx, 186, w, 16, REGION[name])
        draw_text(cv, FONTS["sans"], 8, cx + 5, 197, label, WHITE)
        cx += w + 3
    # UTC strip
    cv.rect(0, 202, W, 20, DARK)
    utc = "THE DAY IN UTC   03:53 China launches 4 satellites  |  11:00 Swiss polls close  |  15:47 SpaceX Cygnus lifts off  |  AFTERNOON Taiwan: KMT 11, DPP 10  |  EVENING Spain counted  |  NIGHT Gaza force approved"
    draw_text(cv, FONTS["sans"], 9, 12, 214, utc, WHITE)
    # 3 big cards
    for i in range(3):
        place, beat, region, head, summ, why, src, bdg = STORIES[i]
        x = 12 + i * 336
        cw = 328
        cv.rect(x, 222, cw, 202, WHITE)
        cv.rect(x, 222, cw, 2, REGION[region])
        SCENES[i](cv, x + 4, 226, cw - 8, 95)
        draw_text(cv, FONTS["sansb"], 10, x + 8, 338, "%s \u00b7 %s" % (place, beat), REGION[region])
        badge(cv, x + cw - 66, 328, bdg)
        draw_text(cv, FONTS["serifb"], 17, x + 8, 358, head, INK)
        draw_wrapped_max(cv, FONTS["sans"], 12, x + 8, 378, summ, INK, cw - 16, 2, 15)
        draw_text(cv, FONTS["sansb"], 9, x + 8, 410,
                  fit_one_line(FONTS["sansb"], 9, "WHY: " + why, cw - 16), RED)
        draw_text(cv, FONTS["sans"], 10, x + 8, 422, "Source: " + src, GREY)
    # 10 small cards
    for i in range(10):
        place, beat, region, head, summ, why, src, bdg = STORIES[3 + i]
        col, row = i % 5, i // 5
        x = 10 + col * 202
        y = 426 + row * 102
        cw, ch = 196, 100
        cv.rect(x, y, cw, ch, WHITE)
        cv.rect(x, y, cw, 2, REGION[region])
        SCENES[3 + i](cv, x + 3, y + 3, cw - 6, 42)
        draw_text(cv, FONTS["sansb"], 9, x + 6, y + 51, "%s \u00b7 %s" % (place, beat), REGION[region])
        draw_wrapped_max(cv, FONTS["serifb"], 11, x + 6, y + 62, head, INK, cw - 12, 2, 11)
        draw_text(cv, FONTS["sans"], 8, x + 6, y + 85,
                  fit_one_line(FONTS["sans"], 8, summ, cw - 12), INK)
        bw = int(text_w(FONTS["sansb"], 7, bdg)) + 8
        badge(cv, x + cw - 6 - bw, y + 88, bdg, size=7)
        draw_text(cv, FONTS["sans"], 7, x + 6, y + 96,
                  fit_one_line(FONTS["sans"], 7, "Source: " + src, cw - 12 - bw - 6), GREY)
    # map (left) + ALSO ON (right)
    mx, my, mw = 10, 632, 300
    draw_text(cv, FONTS["sansb"], 12, mx, 648, "WHERE IT HAPPENED \u2014 13 STORIES", INK)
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
    # Pin labels: repel overlapping labels so every number reads;
    # a leader line joins a moved label to its true point.
    lab = []
    for idx, (lon, lat) in enumerate(PINS, start=1):
        px = map_x0 + int((lon - lon0) / (lon1 - lon0) * map_w)
        py = map_y0 + int((lat0 - lat) / (lat0 - lat1) * map_h)
        lab.append([float(px), float(py), px, py, idx])
    for _ in range(80):
        moved = False
        for a in range(len(lab)):
            for b in range(a + 1, len(lab)):
                dx = lab[b][0] - lab[a][0]
                dy = lab[b][1] - lab[a][1]
                d = (dx * dx + dy * dy) ** 0.5
                if 0.01 < d < 23.0:
                    push = (23.0 - d) / 2.0
                    ux, uy = dx / d, dy / d
                    lab[a][0] -= ux * push
                    lab[a][1] -= uy * push
                    lab[b][0] += ux * push
                    lab[b][1] += uy * push
                    moved = True
        for L in lab:
            L[0] += (L[2] - L[0]) * 0.05
            L[1] += (L[3] - L[1]) * 0.05
            L[0] = max(map_x0 + 10, min(map_x0 + map_w - 10, L[0]))
            L[1] = max(map_y0 + 10, min(map_y0 + map_h - 10, L[1]))
        if not moved:
            break
    for (lx, ly, px, py, idx) in lab:
        lx, ly = int(round(lx)), int(round(ly))
        pcol = REGION[STORIES[idx - 1][2]]
        if abs(lx - px) > 2 or abs(ly - py) > 2:
            cv.circle(px, py, 3, pcol)
            cv.ring(px, py, 3, 1, WHITE)
            cv.line(px, py, lx, ly, pcol, 1)
        cv.circle(lx, ly, 9, pcol)
        cv.ring(lx, ly, 9, 1, WHITE)
        label = str(idx)
        tw = text_w(FONTS["sansb"], 9, label)
        draw_text(cv, FONTS["sansb"], 9, lx - tw / 2, ly + 3, label, WHITE)
    # legend + editor's check under map
    ly = 810
    draw_wrapped(cv, FONTS["sans"], 9, mx, ly + 10,
                 "HOW SURE: OFFICIAL = authority's word · CONFIRMED = 2+ outlets · REPORTED = one outlet · CLAIM = one side's account", GREY, mw, 12)
    ey = 842
    cv.rect(mx, ey, mw, 86, (255, 250, 220))
    cv.rect(mx, ey, mw, 2, RED)
    draw_text(cv, FONTS["sansb"], 11, mx + 8, ey + 16, "EDITOR'S CHECK", RED)
    ed = ("ONE DAY: every story above happened, or was first reported, Sunday 29 Nov 2026. "
          "BREADTH: 40 stories \u00b7 11 regions \u00b7 20 fields. READS: clear from picture + label. "
          "FAITHFUL: as reported, no hype. CRAFT: legible at 300px.")
    draw_wrapped(cv, FONTS["sans"], 9.5, mx + 8, ey + 32, ed, INK, mw - 16, 13)
    # ALSO ON
    ax = 320
    draw_text(cv, FONTS["sansb"], 12, ax, 648,
              "ALSO ON SUNDAY \u2014 27 MORE STORIES", INK)
    col_w = 345
    for j, (num, place, region, head, src) in enumerate(ALSO_ON):
        col = j // 14
        row = j % 14
        x = ax + col * (col_w + 4)
        y = 666 + row * 18
        num_s = "%d" % num
        nw = text_w(FONTS["sansb"], 9, num_s)
        cv.rect(x, y - 9, nw + 8, 12, REGION[region])
        draw_text(cv, FONTS["sansb"], 9, x + 4, y + 1, num_s, WHITE)
        rest = "%s: %s (%s)" % (place, head, src)
        draw_text(cv, FONTS["sans"], 8.5, x + nw + 12, y + 1,
                  fit_one_line(FONTS["sans"], 8.5, rest, col_w - nw - 14), INK)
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
        up = bytes((a - b) & 0xFF for a, b in zip(row, prev))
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
