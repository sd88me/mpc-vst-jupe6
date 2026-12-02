#!/usr/bin/env python3
"""Jupe-6's native MPC skin: skins/TUI.json + skins/Q-Links.json + the PNGs they use.

The look is the original's panel, from the photos in private/docs (measured by eye against the controls' real sizes; no maker
marks): the charcoal satin panel with its vent slots, the white section bands, black slider slots with printed 0-5-10 scales and
light grey caps with orange marks, grey knurled knobs with an orange pointer, the small translucent buttons that glow red when on,
and the coloured square buttons with a red LED in the performance row.

One layout drives both halves of the skin:
  1. this script lays out each page, draws its printed ink (legends, bands, scales, glyphs, wordmark) at 2x into build/skin/ink_*.png
     and writes build/skin/layout.json (slots, wells, button holes, knob positions);
  2. tools/blender/jp6_panel.py renders, in Blender (Cycles), each page's panel plate with that ink as a printed texture, and every
     moving part (slider cap, knobs at each frame's angle, the buttons lit and unlit) over a shadow catcher;
  3. this script assembles the film strips and TUI.json from the renders.
The renders are cached in build/skin/render (RENDER=1 renders again; SAMPLES sets Cycles' samples, default 48).

Pages (the MPC's tab keys): VCO (LFO-1, VCO MOD, PWM, VCO-1, VCO-2, MIXER), VCF (VCF, VCA, ENV-1, ENV-2), PERFORM (GLIDE,
ARPEGGIO, ASSIGN, BENDER, LFO-2, VOLUME, MASTER TUNE, QUALITY). Every page's header has the wordmark and PRESET SAVE / DELETE; SAVE
shows the drawn naming keyboard over the page (the plugin's kb_open).
    python3 tools/make_tui.py [--preview]       # -> skins/ (build-sdk.sh runs it); --preview writes build/skin-preview/*.png
"""
import json, math, os, re, shutil, subprocess, sys
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "skins")
WORK = os.path.join(ROOT, "build", "skin")
RENDER = os.path.join(WORK, "render")
PREVIEW = os.path.join(ROOT, "build", "skin-preview")
FONTS = os.path.join(ROOT, "tools", "fonts")
SRC = open(os.path.join(ROOT, "src", "Jovian6Plugin.cpp")).read()
LOCK = [l.strip() for l in open(os.path.join(ROOT, "params.lock")) if l.strip() and not l.startswith("#")]
W, H = 1280, 628            # the plugin's content area
S = 2                       # the ink is drawn at 2x
FONT = os.path.join(FONTS, "LiberationSans-Bold.ttf")
LOGO_FONT = os.path.join(FONTS, "BigShouldersDisplay[wght].ttf")      # the wordmark: a heavy condensed face (OFL, SD88ME's own)
LABEL_FONT = "Titillium Web"
GESTURE = "Instant"
INK = (236, 236, 232)
ORANGE = (238, 120, 36)

CHOICES = {m.group(1): re.findall(r'"([^"]*)"', m.group(2))
           for m in re.finditer(r'choiceParam\("([a-z0-9_]+)",\s*"[^"]*",\s*\{([^}]*)\}', SRC)}
for k in re.findall(r'onOff\("([a-z0-9_]+)"', SRC):
    CHOICES[k] = ["Off", "On"]
FEET = ["32'", "16'", "8'", "4'", "2'"]
CHOICES["vco1_range"] = [FEET[i // 12] if i % 12 == 0 else "%s +%d" % (FEET[i // 12], i % 12) for i in range(49)]
CHOICES["vco2_range"] = ["Low"] + CHOICES["vco1_range"] + ["High"]


def P(key):
    return "Parameter %d" % LOCK.index(key)


# ---- printed ink (2x) ------------------------------------------------------------------------------------------------------
_fonts = {}


def font(px):
    px = int(round(px * S))
    if px not in _fonts:
        _fonts[px] = ImageFont.truetype(FONT, px)
    return _fonts[px]


class Ink:
    """The page's printed layer: white ink on transparent, at 2x."""

    def __init__(self):
        self.im = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.im)

    def text(self, s, x, y, size, align="c", colour=INK, track=0.0):
        f = font(size)
        if track:
            # letter-spaced (the band titles)
            ws = [f.getlength(c) for c in s]
            tw = sum(ws) + track * size * S * (len(s) - 1)
            x0 = x * S - (tw / 2 if align == "c" else tw if align == "r" else 0)
            for c, w in zip(s, ws):
                self.d.text((x0, y * S), c, font=f, fill=colour, anchor="lm")
                x0 += w + track * size * S
            return tw / S
        anchor = {"c": "mm", "l": "lm", "r": "rm"}[align]
        self.d.text((x * S, y * S), s, font=f, fill=colour, anchor=anchor)
        return f.getlength(s) / S

    def line(self, x0, y0, x1, y1, w=1.5, colour=INK):
        self.d.line([(x0 * S, y0 * S), (x1 * S, y1 * S)], fill=colour, width=max(1, int(round(w * S))))

    def rect(self, x0, y0, x1, y1, colour=INK):
        self.d.rectangle([x0 * S, y0 * S, x1 * S, y1 * S], fill=colour)

    def poly(self, pts, w=1.6, colour=INK):
        self.d.line([(x * S, y * S) for x, y in pts], fill=colour, width=max(1, int(round(w * S))), joint="curve")

    def brand(self, svg, cx, cy, h, alpha=0.5):
        """A brand piece (tools/brand/*.svg, cream) printed faint, h px tall (its own aspect), centred on (cx, cy)."""
        import cairosvg, io
        png = cairosvg.svg2png(url=os.path.join(ROOT, "tools", "brand", svg), output_height=int(h * S * 2))
        im = Image.open(io.BytesIO(png)).convert("RGBA")
        im = im.resize((max(1, int(im.width / 2)), int(h * S)), Image.LANCZOS)
        im.putalpha(im.getchannel("A").point(lambda v: int(v * alpha)))
        self.im.alpha_composite(im, (int(cx * S - im.width / 2), int(cy * S - im.height / 2)))

    def save(self, path):
        self.im.save(path)


def glyph(ink, kind, cx, cy, w=20, h=10, lw=1.7):
    """The panel's waveform symbols."""
    x0, x1, y0, y1 = cx - w / 2, cx + w / 2, cy - h / 2, cy + h / 2
    if kind == "tri":
        ink.poly([(x0, y1), (cx - w / 4, y0), (cx + w / 4, y1), (x1, y0)], lw)
    elif kind == "saw":
        ink.poly([(x0, y1), (cx, y0), (cx, y1), (x1, y0), (x1, y1)], lw)
    elif kind == "sawdown":
        ink.poly([(x0, y0), (x0, y1)], lw)
        ink.poly([(x0, y0), (cx, y1), (cx, y0), (x1, y1)], lw)
    elif kind == "square":
        ink.poly([(x0, y1), (x0, y0), (cx, y0), (cx, y1), (x1, y1), (x1, y0)], lw)
    elif kind == "pulse":   # the PWM pulse: a narrow top and the width marks
        ink.poly([(x0, y1), (x0, y0), (x0 + w * 0.28, y0), (x0 + w * 0.28, y1), (x1 - w * 0.22, y1), (x1 - w * 0.22, y0), (x1, y0)], lw)
        ink.line(x0 + w * 0.36, y0 + 1, x0 + w * 0.36, y1 - 1, 1.0)
    elif kind == "random":
        ink.poly([(x0, cy + 1), (x0 + 4, cy + 1), (x0 + 4, y0), (x0 + 9, y0), (x0 + 9, y1), (x0 + 14, y1), (x0 + 14, cy - 1), (x1, cy - 1)], lw)
    elif kind in ("arrowr", "arrowl"):   # SYNC's arrows: a line with a barb
        ink.line(x0, cy, x1, cy, lw)
        if kind == "arrowr":
            ink.poly([(x1 - 5, cy - 4), (x1, cy)], lw)
        else:
            ink.poly([(x0 + 5, cy + 4), (x0, cy)], lw)
    elif kind == "env":       # ENV-1 polarity, normal
        ink.poly([(x0, y1), (x0 + w * 0.25, y0), (x0 + w * 0.5, cy), (x0 + w * 0.8, cy), (x1, y1)], lw)
    elif kind == "envinv":
        ink.poly([(x0, y0), (x0 + w * 0.25, y1), (x0 + w * 0.5, cy), (x0 + w * 0.8, cy), (x1, y0)], lw)


# ---- layout ------------------------------------------------------------------------------------------------------------
# Measured by eye from the photos (private/docs), scaled to the MPC's page: the original's slider pitch is about 1.3 cap widths, its
# small buttons about 0.8 of a cap, its square buttons as wide as a cap and nearly square.
HEADER = 64                     # the top strip: vents, PRESET (SAVE / DELETE), the wordmark
BAND0, BAND1 = 72, 100          # a section band's two rules
SL_CAPY = 140                   # sliders' names
SL_TOP, SL_LEN = 172, 270       # sliders: the scale's 10 at SL_TOP, 0 at SL_TOP + SL_LEN
ROW_CAP, ROW_GLYPH, ROW_Y = 518, 534, 548   # the button row under the sliders: its caption, glyphs, buttons' top
CAP_W, CAP_H = 44, 24           # a slider cap (px)
KNOB_D = 62                     # a knob's skirt (px)
KNOB_BOX = 96                   # its film-strip frame
BTN_S = (40, 26)                # the small translucent buttons
BTN_L = (44, 40)                # the coloured square buttons
BTN_H = (44, 32)
BTN_W = (220, 30)               # the wide LFO-2 trigger                # the header's preset buttons
LED = (12, 6)                   # the arpeggio's range LEDs
SW_KNOB = 150                   # a knob's sweep from the top, each way (degrees)
BLUE = (74, 128, 214)           # the performance row's bands
ORANGE_INK = (232, 92, 40)      # the orange brackets and boxed captions
LEVER_LEN, LEVER_W = 180, 40    # the bender lever's travel and its handle's width


class Page:
    def __init__(self, name, fn):
        self.name, self.fn = name, fn
        self.ink = Ink()
        self.slots, self.holes, self.knobs, self.bands = [], [], [], []
        self.w = []          # widgets: dicts for TUI assembly
        self.extent = {}     # key -> touch/print extent (for the Q-Link rectangles)
        self.qrows = []

    def ext(self, key, box):
        e = self.extent.get(key)
        self.extent[key] = box if not e else (min(e[0], box[0]), min(e[1], box[1]), max(e[2], box[2]), max(e[3], box[3]))

    # -- printed furniture
    def text_fit(self, s, x, y, size, width, align="c", colour=INK):
        """A legend shrunk until it fits width px (so nothing crosses a section's rules)."""
        while size > 7 and font(size).getlength(s) / S > width:
            size -= 0.5
        return self.ink.text(s, x, y, size, align, colour)

    def sections(self, spans, y0=BAND0, y1=BAND1, y_bottom=H - 10, title=15.5):
        """The upper panel's bands: two rules with the titles between, a rule at each section boundary down the page."""
        x0, x1 = spans[0][1], spans[-1][2]
        self.ink.line(x0, y0, x1, y0, 2.0)
        self.ink.line(x0, y1, x1, y1, 2.0)
        for t, a, b in spans:
            if t:
                self.text_fit(t, (a + b) / 2, (y0 + y1) / 2 + 1, title, b - a - 12)
        for _, a, b in spans[1:]:
            self.ink.line(a, y0, a, y_bottom, 1.4)

    def blue_bands(self, spans, y0, y1, frame=(16, 330, 1264)):
        """The performance row's look: a white frame, blue bands with white titles, hatching where a section has no title."""
        fx0, fy1, fx1 = frame
        for t, a, b in spans:
            if t:
                self.ink.rect(a + 3, y0, b - 3, y1, BLUE + (255,))
                self.text_fit(t, (a + b) / 2, (y0 + y1) / 2 + 1, 15, b - a - 16)
            else:   # the original's hatching
                x = a + 8
                while x < b - 8:
                    self.ink.rect(x, y0 + 2, x + 2.2, y1 - 2)
                    x += 6
        self.ink.line(fx0, y0 - 6, fx1, y0 - 6, 1.6)
        self.ink.line(fx0, y0 - 6, fx0, fy1, 1.6)
        self.ink.line(fx1, y0 - 6, fx1, fy1, 1.6)
        self.ink.line(fx0, fy1, fx1, fy1, 1.6)
        for _, a, b in spans[1:]:
            self.ink.line(a, y0 - 6, a, fy1, 1.4)

    def bracket(self, xs, y_top, y_line, colour=ORANGE_INK, label=None, label_y=None):
        """Orange leader lines dropping from controls to a common line (the original's grouping marks), and a boxed label."""
        for x in xs:
            self.ink.line(x, y_top, x, y_line, 1.6, colour)
        self.ink.line(min(xs), y_line, max(xs), y_line, 1.6, colour)
        if label:
            cx = (min(xs) + max(xs)) / 2
            tw = font(10).getlength(label) / S
            ly = label_y or y_line + 12
            self.ink.d.rectangle([(cx - tw / 2 - 6) * S, (ly - 9) * S, (cx + tw / 2 + 6) * S, (ly + 9) * S], outline=colour, width=int(1.6 * S))
            self.ink.text(label, cx, ly + 1, 10, colour=colour)

    def scale(self, cx, top, length, left=True, right=True, nums_l=False, nums_r=False):
        """A slider's printed scale: 11 ticks each side, the numbers 10 / 5 / 0 outside."""
        for i in range(11):
            y = top + length * i / 10
            if left:
                self.ink.line(cx - 22, y, cx - 9, y, 1.4)
            if right:
                self.ink.line(cx + 9, y, cx + 22, y, 1.4)
            if i % 5 == 0:
                n = str(10 - i)
                if nums_l:
                    self.ink.text(n, cx - 31, y + 1, 10.5, "r")
                if nums_r:
                    self.ink.text(n, cx + 31, y + 1, 10.5, "l")

    # -- controls
    def slider(self, key, cx, name=None, nums=(False, False), sub=None, top=SL_TOP, length=SL_LEN, name_y=SL_CAPY, width=56):
        if name:
            self.text_fit(name, cx, name_y, 12, width)
        if sub:
            self.text_fit(sub, cx, name_y - 16, 12, width)
        self.scale(cx, top, length, nums_l=nums[0], nums_r=nums[1])
        self.slots.append({"x": cx, "y0": top - 14, "y1": top + length + 14, "w": 9})
        pad = 8
        b = (cx - CAP_W // 2 - pad, top - CAP_H // 2 - pad, CAP_W + 2 * pad, length + CAP_H + 2 * pad)
        self.w.append({"kind": "slider", "key": key, "box": b, "len": length})
        self.ext(key, (cx - 26, name_y - 10, cx + 26, top + length + 18))

    def knob(self, key, cx, cy, name=None, lo="0", hi="10", mid="5", strip="knob", detents=None, value=False, ticks=11, name_w=90):
        """A grey knob over its printed scale (radial ticks; 0 and 10 on leaders, as the original's); detents: a stepped knob's angles."""
        r = KNOB_D / 2
        if detents is None:
            for i in range(ticks):
                a = -SW_KNOB + 2 * SW_KNOB * i / (ticks - 1)
                self._tick(cx, cy, r + 5, r + 14, a, 1.6)
            if mid:
                x, y = polar(cx, cy, r + 23, 0)
                self.ink.text(mid, x, y, 10.5)
            for t, a, sgn in ((lo, -SW_KNOB, -1), (hi, SW_KNOB, 1)):
                if t:   # the end tick runs on into a short horizontal leader, the legend at its end
                    x1, y1 = polar(cx, cy, r + 14, a)
                    x2 = x1 + sgn * 9
                    self.ink.line(x1, y1, x2, y1, 1.4)
                    self.ink.text(t, x2 + sgn * 3, y1 + 1, 10, "l" if sgn > 0 else "r")
        elif lo or hi:   # a stepped knob's positions, and its end legends
            for a in detents:
                self._tick(cx, cy, r + 5, r + 11, a, 1.4)
            for t, a in ((lo, detents[0]), (hi, detents[-1])):
                if t:
                    x, y = polar(cx, cy, r + 25, a)
                    self.ink.text(t, x, y, 9.5)
        if name:
            self.text_fit(name, cx, cy - r - (42 if detents else 36), 12, name_w)
        self.knobs.append({"x": cx, "y": cy, "r": r})
        b = (cx - KNOB_BOX // 2, cy - KNOB_BOX // 2, KNOB_BOX, KNOB_BOX)
        self.w.append({"kind": "knob", "key": key, "box": b, "strip": strip})
        self.ext(key, (cx - 46, cy - r - 46, cx + 46, cy + r + 30))
        if value:
            vb = (cx - 32, cy + r + 30, 64, 22)
            self.holes.append({"x": vb[0], "y": vb[1], "w": vb[2], "h": vb[3], "kind": "lcd"})
            self.w.append({"kind": "value", "key": key, "box": vb})
            self.ext(key, (vb[0], vb[1], vb[0] + vb[2], vb[1] + vb[3]))

    def _tick(self, cx, cy, r0, r1, a, w):
        x0, y0 = polar(cx, cy, r0, a)
        x1, y1 = polar(cx, cy, r1, a)
        self.ink.line(x0, y0, x1, y1, w)

    def button(self, key, x, y, bid=1, n=1, style="small", caption=None, cap_pos="below", glyph_kind=None, cap_size=10, cap_w=60, widget="button"):
        """A button: small (translucent, glows red from inside), or a colour (purple, cream, lightblue, white: square, a red LED)."""
        w, h = {"small": BTN_S, "cream_h": BTN_H, "white_w": BTN_W}.get(style, BTN_L)
        self.holes.append({"x": x - 3, "y": y - 3, "w": w + 6, "h": h + 6, "kind": "well"})
        self.w.append({"kind": widget, "key": key, "box": (x - 2, y - 2, w + 4, h + 4), "style": style, "bid": bid, "n": n})
        ex = [x - 4, y - 4, x + w + 4, y + h + 4]
        if caption:
            lines = caption.split("\n")
            if cap_pos == "below":
                for i, t in enumerate(lines):
                    self.text_fit(t, x + w / 2, y + h + 12 + 13 * i, cap_size, cap_w)
                ex[3] = y + h + 18 + 13 * (len(lines) - 1)
            elif cap_pos == "above":
                for i, t in enumerate(lines):
                    self.text_fit(t, x + w / 2, y - 12 - 13 * (len(lines) - 1 - i), cap_size, cap_w)
                ex[1] = y - 20 - 13 * (len(lines) - 1)
            elif cap_pos == "right":
                tw = self.ink.text(caption, x + w + 8, y + h / 2 + 1, cap_size, "l")
                ex[2] = x + w + 10 + tw
        if glyph_kind:   # the waveform symbol over the button
            if glyph_kind.isupper():
                self.text_fit(glyph_kind, x + w / 2, y - 13, 9.5, w + 10)
            else:
                glyph(self.ink, glyph_kind, x + w / 2, y - 13, 18, 9)
            ex[1] = min(ex[1], y - 22)
        self.ext(key, tuple(ex))

    def radio(self, key, xs_ys, style="small", captions=None, cap_pos="below", glyphs=None, cap_size=10, cap_w=60):
        n = len(CHOICES[key])
        for i, (x, y) in enumerate(xs_ys):
            self.button(key, x, y, bid=i, n=n, style=style, caption=captions[i] if captions else None, cap_pos=cap_pos,
                        glyph_kind=glyphs[i] if glyphs else None, cap_size=cap_size, cap_w=cap_w)


def polar(cx, cy, r, deg):
    a = math.radians(deg)
    return cx + r * math.sin(a), cy - r * math.cos(a)


VENTS = (150, 520, 19, 45)       # the vent slots in the header: x0, x1, y0, y1


def header(p):
    """Every page's top strip: the vent slots; SAVE / DELETE (cream, as the original's memory buttons) tied by an orange bracket to a
    boxed PRESET, as PATCH PRESET BANK is printed; the wordmark."""
    p.button("fav_add", 590, 11, style="cream_h")
    p.button("fav_del", 694, 11, style="cream_h")
    p.ink.text("SAVE", 590 + BTN_H[0] + 7, 27, 10, "l")
    p.ink.text("DELETE", 694 + BTN_H[0] + 7, 27, 10, "l")
    p.bracket([612, 716], 45, 52)
    p.ink.line(716, 52, 790, 52, 1.6, ORANGE_INK)
    tw = font(10).getlength("PRESET") / S
    p.ink.d.rectangle([790 * S, 43 * S, (790 + tw + 12) * S, 61 * S], outline=ORANGE_INK, width=int(1.6 * S))
    p.ink.text("PRESET", 796, 53, 10, "l", colour=ORANGE_INK)
    # the wordmark: a heavy condensed grotesque like the original's model title (Big Shoulders Display Black), letters set a little apart,
    # a drawn dash, the 6. The labels stay in a neo-grotesque (Liberation Sans: Arial / Helvetica metrics).
    wm = Image.new("RGBA", (900 * S, 90 * S), (0, 0, 0, 0))
    f = ImageFont.truetype(LOGO_FONT, int(60 * S))
    f.set_variation_by_axes([900])
    d = ImageDraw.Draw(wm)
    x = 10 * S
    track = 2.5 * S
    for ch in "JUPE":
        d.text((x, 45 * S), ch, font=f, fill=INK, anchor="ls", stroke_width=int(0.5 * S), stroke_fill=INK)
        x += f.getlength(ch) + track
    top, bot = d.textbbox((0, 45 * S), "E", font=f, anchor="ls")[1::2]
    mid = (top + bot) / 2
    x += 4 * S
    d.rectangle([x, mid - 3.5 * S, x + 20 * S, mid + 3.5 * S], fill=INK)   # the dash
    x += 20 * S + 8 * S
    d.text((x, 45 * S), "6", font=f, fill=INK, anchor="ls", stroke_width=int(0.5 * S), stroke_fill=INK)
    wm = wm.crop(wm.getbbox())
    if wm.height > 38 * S:   # the title sits above the tagline (y 58)
        wm = wm.resize((int(wm.width * 38 * S / wm.height), 38 * S), Image.LANCZOS)
    if wm.width > 300 * S:
        wm = wm.resize((300 * S, int(wm.height * 300 * S / wm.width)), Image.LANCZOS)
    x = (W - 18) * S - wm.width
    p.ink.im.alpha_composite(wm, (x, int(13 * S)))
    p.ink.text("SIX VOICE CIRCUIT-MODELLED POLYPHONIC", W - 18, 63, 8.5, "r", track=0.12)
    # the SD88ME mark (the dense-sand large one) and this plugin's sigil, top left (top right on a skin whose wordmark is at the left)
    p.ink.brand("mark-large-cream.svg", 44, 38, 52, 0.8)
    p.ink.line(76, 18, 76, 58, 1.2, (170, 170, 166))
    p.ink.brand("sigil-jupe-6-cream.svg", 106, 38, 50, 0.8)
    p.holes.append({"x": VENTS[0], "y": VENTS[2], "w": VENTS[1] - VENTS[0], "h": VENTS[3] - VENTS[2], "kind": "vents"})


# ---- the pages -----------------------------------------------------------------------------------------------------------
def row(x0, n, pitch=42):
    return [(x0 + pitch * i, ROW_Y) for i in range(n)]


def page_vco():
    p = Page("VCO", 0)
    header(p)
    spans = [("LFO-1", 16, 200), ("VCO MOD", 200, 366), ("PWM", 366, 532), ("VCO-1", 532, 822), ("VCO-2", 822, 1114), ("MIXER", 1114, 1264)]
    p.sections(spans)
    # LFO-1: RATE, DELAY; WAVEFORM under them
    p.slider("lfo1_rate", 72, "RATE", nums=(True, False))
    p.slider("lfo1_delay", 130, "DELAY", nums=(False, True))
    wave_grid(p, 101, [(None, "tri"), (None, "sawdown"), (None, "square"), (None, "RANDOM")], radio="lfo1_wave")
    # VCO MOD: LFO, ENV-1; VCO-1 / VCO-2
    p.slider("vcomod_lfo", 254, "LFO", nums=(True, False))
    p.slider("vcomod_env", 312, "ENV-1", nums=(False, True))
    p.button("vcomod_vco1", 237, ROW_Y, caption="VCO-1")
    p.button("vcomod_vco2", 293, ROW_Y, caption="VCO-2")
    # PWM: PW, PWM; ENV-1 / LFO (the PWM selector)
    p.slider("pw", 420, "PW", nums=(True, False))
    p.slider("pwm", 478, "PWM", nums=(False, True))
    p.radio("pwm_src", [(403, ROW_Y), (459, ROW_Y)], captions=["ENV-1", "LFO"])
    p.ink.line(478, SL_TOP + SL_LEN + 16, 478, ROW_CAP - 6, 1.2)          # the PWM name's leader to its selector, as on the panel
    p.ink.line(421, ROW_CAP - 6, 478, ROW_CAP - 6, 1.2)
    p.ink.line(421, ROW_CAP - 6, 421, ROW_Y - 4, 1.2)
    p.ink.line(477, ROW_CAP - 6, 477, ROW_Y - 4, 1.2)
    # VCO-1: CROSS MOD MANUAL / ENV-1; RANGE; WAVEFORM under the knob
    p.slider("xmod_manual", 580, "MANUAL", nums=(True, False))
    p.slider("xmod_env", 638, "ENV-1", nums=(False, True))
    p.ink.text("CROSS MOD", 609, 118, 10.5)
    p.ink.poly([(580, SL_CAPY - 9), (580, 128), (638, 128), (638, SL_CAPY - 9)], 1.2)
    feet_knob(p, "vco1_range", 735, 300, vco2=False)
    wave_grid(p, 735, [("vco1_tri", "tri"), ("vco1_saw", "saw"), ("vco1_pulse", "pulse"), ("vco1_square", "square")])
    # VCO-2: RANGE, TUNE; SYNC and WAVEFORM under the knobs
    feet_knob(p, "vco2_range", 898, 300, vco2=True)
    p.knob("vco2_tune", 1038, 300, "TUNE", lo="-", hi="+", mid="0", value=True)
    # SYNC (two buttons stacked) under RANGE, WAVEFORM (2 x 2) under TUNE: the same two rows
    p.text_fit("SYNC", 898, GRID_TITLE, 10, 80)
    p.button("sync_12", 898 - 36, GRID_ROWS[0], glyph_kind="arrowr", caption="1\u21922", cap_pos="right", cap_size=9)
    p.button("sync_21", 898 - 36, GRID_ROWS[1], glyph_kind="arrowl", caption="2\u21921", cap_pos="right", cap_size=9)
    wave_grid(p, 1038, [("vco2_tri", "tri"), ("vco2_saw", "saw"), ("vco2_pulse", "pulse"), ("vco2_noise", "NOISE")])
    # MIXER
    p.knob("mix", 1189, 300, "MIX", lo="VCO-1", hi="VCO-2", mid="", name_w=60)
    p.qrows = [["lfo1_rate", "lfo1_delay", "vcomod_lfo", "vcomod_env"], ["pw", "pwm", "xmod_manual", "xmod_env"],
               ["vco1_range", "vco2_range", "vco2_tune", "mix"]]
    return p


GRID_TITLE, GRID_ROWS = 468, (ROW_Y - 50, ROW_Y)     # a 2 x 2 button grid's title and its rows' button tops (the last row lines up with the row elsewhere)


def wave_grid(p, cx, keys, pitch=60, radio=None):
    """WAVEFORM as a 2 x 2 grid centred under a knob / sliders: the symbols over their buttons, tri / saw above pulse / square.
    radio = a parameter key: the four are one radio group on it (keys then only carry the symbols)."""
    p.text_fit("WAVEFORM", cx, GRID_TITLE, 10, 150)
    for i, (k, g) in enumerate(keys):
        x = cx + (pitch / 2 if i % 2 else -pitch / 2) - BTN_S[0] / 2
        if radio:
            p.button(radio, x, GRID_ROWS[i // 2], bid=i, n=len(keys), glyph_kind=g)
        else:
            p.button(k, x, GRID_ROWS[i // 2], glyph_kind=g)


def feet_knob(p, key, cx, cy, vco2):
    """VCO RANGE: a knob stepping in semitones from 32' to 2' (VCO-2 adds LOW and HIGH at the ends), the footages in the original's
    segmented fan of outlined cells round it."""
    if vco2:
        angles = [-150] + [-120 + 5 * i for i in range(49)] + [150]
        marks = [("LOW", -150), ("32'", -120), ("16'", -60), ("8'", 0), ("4'", 60), ("2'", 120), ("HIGH", 150)]
    else:
        angles = [-120 + 5 * i for i in range(49)]
        marks = [("32'", -120), ("16'", -60), ("8'", 0), ("4'", 60), ("2'", 120)]
    r = KNOB_D / 2
    r0, r1 = r + 6, r + 17
    for t, a in marks:   # a cell: two radial edges and an outer arc, open at the knob's side
        half = 9 if t in ("LOW", "HIGH") else 13
        pts = [polar(cx, cy, r0, a - half)] + [polar(cx, cy, r1, a - half + 2 * half * k / 8) for k in range(9)] + [polar(cx, cy, r0, a + half)]
        p.ink.poly(pts, 1.4)
        x, y = polar(cx, cy, r1 + 12, a)
        p.ink.text(t, x, y, 9 if len(t) > 3 else 10.5)
    p.knob(key, cx, cy, "RANGE", lo=None, hi=None, mid=None, strip="%s_strip" % key, detents=angles, value=True)
    STEPPED[key] = angles


STEPPED = {}


def page_vcf():
    p = Page("VCF", 1)
    header(p)
    spans = [("VCF", 16, 430), ("VCA", 430, 606), ("ENV-1", 606, 934), ("ENV-2", 934, 1264)]
    p.sections(spans)
    # VCF: FREQ, RES, ENV, LFO, KYBD; MODE (HPF / LPF, both = BPF) and the ENV selector under them
    p.slider("vcf_freq", 90, "FREQ", nums=(True, False))
    p.slider("vcf_res", 148, "RES", nums=(False, True))
    p.slider("vcf_env", 250, "ENV", nums=(True, False))
    p.slider("vcf_lfo", 308, "LFO")
    p.slider("vcf_kybd", 366, "KYBD", nums=(False, True))
    p.text_fit("MODE", 119, ROW_CAP, 10, 100)
    p.button("vcf_hpf", 73, ROW_Y, glyph_kind="HPF")
    p.button("vcf_lpf", 129, ROW_Y, glyph_kind="LPF")
    p.ink.poly([(91, ROW_Y + 28), (91, ROW_Y + 36), (147, ROW_Y + 36), (147, ROW_Y + 28)], 1.3)   # BPF: both
    p.ink.text("BPF", 119, ROW_Y + 48, 9.5)
    p.text_fit("ENV", 279, ROW_CAP, 10, 100)
    p.radio("vcf_env_src", [(231, ROW_Y), (287, ROW_Y)], glyphs=["ENV-1", "ENV-2"])
    # VCA
    p.slider("vca_level", 484, "LEVEL", sub="ENV-2", nums=(True, False))
    p.slider("vca_lfo", 544, "LFO", nums=(False, True))
    # ENV-1: A D S R, KEY FOLLOW; POLARITY under A / D
    for i, (k, n) in enumerate([("env1_a", "A"), ("env1_d", "D"), ("env1_s", "S"), ("env1_r", "R")]):
        p.slider(k, 656 + 52 * i, n, nums=(i == 0, False))
    p.slider("env1_kf", 876, "FOLLOW", sub="KEY", nums=(False, True), width=64)
    p.text_fit("POLARITY", 734, ROW_CAP, 10, 120)
    p.radio("env1_pol", [(734 - 28 - BTN_S[0] / 2, ROW_Y), (734 + 28 - BTN_S[0] / 2, ROW_Y)], glyphs=["env", "envinv"])
    # ENV-2: A D S R, KEY FOLLOW
    for i, (k, n) in enumerate([("env2_a", "A"), ("env2_d", "D"), ("env2_s", "S"), ("env2_r", "R")]):
        p.slider(k, 976 + 52 * i, n, nums=(i == 0, False))
    p.slider("env2_kf", 1196, "FOLLOW", sub="KEY", nums=(False, True), width=64)
    p.qrows = [["vcf_freq", "vcf_res", "vcf_env", "vcf_lfo"], ["vcf_kybd", "vca_level", "vca_lfo"],
               ["env1_a", "env1_d", "env1_s", "env1_r"], ["env2_a", "env2_d", "env2_s", "env2_r"]]
    return p


def page_perform():
    p = Page("PERFORM", 2)
    header(p)
    # the performance strip, as the original's: blue bands, hatching, purple buttons with LEDs, orange brackets
    y0, y1 = 80, 104
    p.blue_bands([("", 16, 150), ("GLIDE", 150, 420), ("ARPEGGIO", 420, 870), ("ASSIGN", 870, 1264)], y0, y1, frame=(16, 330, 1264))
    by = 196
    p.knob("volume", 83, 222, "VOLUME")
    # GLIDE: TIME; PORTAMENTO, GLISSANDO side by side
    p.knob("glide_time", 210, 222, "TIME")
    p.button("glide_porta", 286, by, style="purple", caption="PORTA-\nMENTO", cap_pos="above")
    p.button("glide_gliss", 332, by, style="purple", caption="GLIS-\nSANDO", cap_pos="above")
    # ARPEGGIO: RATE; RANGE (one button stepping 1-4, its four LEDs); UP, DOWN; SYNC (to the MPC's tempo)
    p.knob("arp_rate", 478, 222, "RATE")
    p.button("arp_range_step", 548, by, style="purple", caption="RANGE", cap_pos="above")
    p.ink.line(548 + 44 + 4, by - 12, 616, by - 12, 1.2)
    p.ink.line(616, by - 12, 616, by - 4, 1.2)
    lx, ly = 610, by
    for i in range(4):
        p.ink.text(str(4 - i), lx + LED[0] + 10, ly + 3 + 12 * i + LED[1] / 2, 9.5, "l")
        p.holes.append({"x": lx - 2, "y": ly + 12 * i - 1, "w": LED[0] + 4, "h": LED[1] + 2, "kind": "ledwell"})
    p.w.append({"kind": "leds", "key": "arp_range", "box": (lx - 4, ly - 4, LED[0] + 8, 12 * 3 + LED[1] + 8)})
    p.ext("arp_range_step", (548, by - 30, lx + 30, by + 44))
    p.button("arp_up", 660, by, style="purple", caption="UP", cap_pos="above")
    p.button("arp_down", 706, by, style="purple", caption="DOWN", cap_pos="above")
    p.bracket([682, 728], by + 44, by + 56)
    p.knob("arp_sync", 810, 218, "SYNC", lo="FREE", hi="1/32", mid="", strip="arp_sync_strip", detents=[-120 + 40 * i for i in range(7)], value=True)
    STEPPED["arp_sync"] = [-120 + 40 * i for i in range(7)]
    # ASSIGN: UNISON DETUNE; SOLO, UNISON, POLY-1, POLY-2 side by side; HOLD
    p.knob("detune", 930, 222, "DETUNE")
    p.ink.text("UNISON", 930, 222 - 31 - 52, 12)
    for i, (k, c) in enumerate([("solo", "SOLO"), ("unison", "UNISON"), ("poly1", "POLY-1"), ("poly2", "POLY-2")]):
        p.button(k, 996 + 46 * i, by, style="purple", caption=c, cap_pos="above", cap_w=50, cap_size=9.5)
    p.bracket([1018, 1064], by + 44, by + 56)
    p.bracket([1110, 1156], by + 44, by + 56)
    p.button("hold", 1206, by, style="purple", caption="HOLD", cap_pos="above")
    # the lower row: BEND (sliders, the selector buttons, the lever), LFO-2 (its knobs and its button), MASTER TUNE, QUALITY
    spans2 = [("BEND", 16, 430), ("LFO-2", 430, 830), ("TUNING", 830, 1000), ("QUALITY", 1000, 1264)]
    p.sections(spans2, y0=350, y1=376)
    st, sl = 430, 120
    p.slider("bend_vco", 72, "VCO", nums=(True, False), top=st, length=sl, name_y=404)
    p.slider("bend_vcf", 134, "VCF", nums=(False, True), top=st, length=sl, name_y=404)
    for i, (k, c) in enumerate([("bend_vco1", "VCO-1"), ("bend_vco2", "VCO-2"), ("bend_wide", "WIDE")]):
        p.button(k, 214 + 62 * i, 420, style="white", caption=c, cap_pos="below", cap_size=9.5)
    p.ink.text("BENDER", 298, 516, 10)
    lx0 = 298 - LEVER_LEN / 2
    p.slots.append({"x": 298, "y0": 548, "y1": 548, "w": 0, "hx0": lx0 - 10, "hx1": lx0 + LEVER_LEN + 10, "hy": 548, "hh": 10})
    p.ink.line(298, 530, 298, 536, 1.4)
    p.w.append({"kind": "lever", "key": "bend_lever", "box": (int(lx0 - LEVER_W / 2), 548 - 32, int(LEVER_LEN + LEVER_W), 64)})
    p.ext("bend_lever", (lx0 - 14, 506, lx0 + LEVER_LEN + 14, 584))
    for i, (k, c) in enumerate([("lfo2_vco", "VCO"), ("lfo2_vcf", "VCF"), ("lfo2_rate", "RATE"), ("lfo2_rise", "RISE")]):
        p.knob(k, 486 + 96 * i, 470, c)
    p.button("lfo2_trig", 630 - BTN_W[0] / 2, 552, style="white_w", caption="LFO-2", cap_pos="above", widget="trig")
    p.knob("master_tune", 915, 470, "MASTER TUNE", lo="-", hi="+", mid="0", name_w=150)
    p.radio("quality", [(1050 + 66 * i, 450) for i in range(3)], style="lightblue", captions=["HQ", "AUTO", "ECO"], cap_pos="above")
    p.ink.text("HQ: VOICES AT 2X   ECO: AT 1X", 1132, 524, 8, colour=(170, 170, 166))
    p.qrows = [["volume", "glide_time", "arp_rate", "detune"], ["bend_vco", "bend_vcf", "bend_lever"],
               ["lfo2_vco", "lfo2_vcf", "lfo2_rate", "lfo2_rise"]]
    return p


# ---- the naming keyboard (shown over any page while kb_open = 1) ------------------------------------------------------------
KB_ROWS = [("1234567890", ["kb_bksp"]), ("QWERTYUIOP", []), ("ASDFGHJKL-", []), ("ZXCVBNM", ["kb_space"])]


def keyboard_layout():
    keys = []
    kw, kh, gap, x0, y0 = 98, 74, 8, 70, 120
    for r, (chars, extra) in enumerate(KB_ROWS):
        y = y0 + r * (kh + gap)
        x = x0 + r * 30
        for c in chars:
            keys.append(("kb_" + ("dash" if c == "-" else c.lower()), c, x, y, kw, kh))
            x += kw + gap
        for k in extra:
            keys.append((k, {"kb_bksp": "DEL", "kb_space": "SPACE"}[k], x, y, 1210 - x, kh))
    y = y0 + 4 * (kh + gap)
    keys.append(("kb_shift", "SHIFT", x0, y, 200, kh))
    keys.append(("kb_cancel", "CANCEL", 640 - 130, y, 260, kh))
    keys.append(("kb_save", "SAVE", 1210 - 260, y, 260, kh))
    return keys


def keyboard_ink():
    ink = Ink()
    ink.text("PRESET NAME", 48, 56, 15, "l")
    ink.text("MAX 20 CHARACTERS", 1196, 102, 8.5, "r", colour=(170, 170, 166))
    ink.line(16, 110, W - 16, 110, 1.6)
    return ink


# ---- Blender -----------------------------------------------------------------------------------------------------------
def render(pages, force):
    os.makedirs(RENDER, exist_ok=True)
    layout = {"W": W, "H": H, "S": S, "pages": [], "cap": [CAP_W, CAP_H], "knob_d": KNOB_D, "knob_box": KNOB_BOX,
              "btn_s": BTN_S, "btn_l": BTN_L, "btn_h": BTN_H, "btn_w": BTN_W, "led": LED, "lever_w": LEVER_W, "styles": ["small", "purple", "cream_h", "white", "white_w", "lightblue"],
              "knob_angles": [-SW_KNOB + 2 * SW_KNOB * i / 63 for i in range(64)],
              "stepped": STEPPED, "kb": keyboard_layout()}
    kb = keyboard_ink()
    kb.save(os.path.join(WORK, "ink_kb.png"))
    layout["kb_page"] = {"name": "kb", "ink": "/w/build/skin/ink_kb.png", "slots": [], "knobs": [],
                         "holes": [{"x": 300, "y": 26, "w": 910, "h": 60, "kind": "lcd"}]}
    for p in pages:
        ink = os.path.join(WORK, "ink_%s.png" % p.name.lower())
        p.ink.save(ink)
        layout["pages"].append({"name": p.name.lower(), "ink": "/w/build/skin/" + os.path.basename(ink), "slots": p.slots, "holes": p.holes, "knobs": p.knobs})
    lj = os.path.join(WORK, "layout.json")
    old = open(lj).read() if os.path.exists(lj) else ""
    new = json.dumps(layout, indent=1)
    open(lj, "w").write(new)
    want = ["bg_%s.png" % p.name.lower() for p in pages] + ["cap.png", "knob_00.png", "btn_small_on.png", "kb_panel.png", "led_on.png", "lever.png"]
    if not force and old == new and all(os.path.exists(os.path.join(RENDER, f)) for f in want):
        return
    samples = os.environ.get("SAMPLES", "48")
    cmd = ["docker", "run", "--rm", "-u", str(os.getuid()), "-e", "SCALE=2", "-v", ROOT + ":/w", "analogspice-blender",
           "blender", "-b", "-P", "tools/blender/jp6_panel.py", "--", "/w/build/skin/render", "all", samples]
    print("rendering the panel in Blender (%s samples) ..." % samples, flush=True)
    r = subprocess.run(cmd, capture_output=True, text=True)
    tail = [l for l in (r.stdout + r.stderr).splitlines() if re.search(r"done|Error|Traceback|error", l)]
    print("\n".join(tail[-12:]))
    if r.returncode != 0 or not all(os.path.exists(os.path.join(RENDER, f)) for f in want):
        sys.exit("Blender render failed")


def half(im):
    """The renders are made at 2x: back to 1x with a good filter."""
    return im.resize((im.width // 2, im.height // 2), Image.LANCZOS)


# ---- TUI JSON ----------------------------------------------------------------------------------------------------------
class Obj:
    def __init__(self, *pairs):
        self.pairs = list(pairs)


def dump(v, ind=0):
    sp = "  " * ind
    pairs = v.pairs if hasattr(v, "pairs") else list(v.items()) if isinstance(v, dict) else None
    if pairs is not None:
        if not pairs:
            return "{}"
        return "{\n%s\n%s}" % (",\n".join("%s  %s: %s" % (sp, dump(k), dump(x, ind + 1)) for k, x in pairs), sp)
    if isinstance(v, list):
        return "[]" if not v else "[\n%s\n%s]" % (",\n".join(sp + "  " + dump(x, ind + 1) for x in v), sp)
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v) if isinstance(v, float) else str(v)
    return '"%s"' % str(v).replace("\\", "\\\\").replace('"', '\\"')


def B(x, y, w, h):
    return "%d %d %d %d" % (x, y, w, h)


def entry(name, typ, data, b, remap=None, focus="No", ind=None):
    bd = {"version": 2 if ind else 1, "acceptsHWFocus": focus, "showWhenDataModelInvalid": "Show", "whenVisible": "Always",
          "boundsType": "Absolute", "bounds": b}
    if ind:
        bd["additionalInvalidatingHandles"] = ind
    return {"version": 2, "componentData": {"version": 1, "name": name, "type": typ, "data": data},
            "handle remapping": {"version": 1, "map": [{"key": "Data", "value": remap}] if remap else []}, "bounds": bd}


def bg(colour="0"):
    return {"version": 1, "focussed": {"version": 1, "colour": colour, "image": ""}, "unfocussed": {"version": 1, "colour": colour, "image": ""}}


def component(children, actions=None, ignore=False, background=None):
    return {"version": 2, "actions": actions or [], "backgroundData": background or bg(), "ignoreMousePresses": ignore,
            "disableCoarseDataWheel": False, "componentsData": children}


def act(on, handler, extra=""):
    return {"version": 1, "onAction": on, "handler": handler, "handleName": "Data", "additionalData": extra}


ACCENT = "ffee7824"
FOCUS = {"version": 1, "backgroundColour": "00000000", "outlineColour": ACCENT, "backgroundInset": 4.0, "outlineThickness": 2.0}
QL = [act("Mouse Down", "Q-Link"), act("Double Click", "Show Overlay", "knob overlay"), act("Enter Pressed", "Show Overlay", "knob overlay")]
DEFS = {}


def focus_ring(b):
    e = entry("focus", "Focus", FOCUS, b)
    e["bounds"]["whenVisible"] = "WhenFocussed"
    return e


def overlay_def():
    return component([entry("overlay", "KnobOverlay", Obj(
        ("version", 2), ("version", 1),
        ("actions", [{"version": 1, "onAction": "Focus Lost", "handler": "Focus Lost", "handleName": "Focus Lost", "additionalData": ""}]),
        ("overlayType", "Knob With Header"), ("scaleType", "Linear"), ("polarityType", "Unipolar"),
        ("showMinusSign", True), ("handleName", "Data")), "0 0 1280 800", focus="Yes")], ignore=True)


def strip_def(strip, w, h, frames, orient):
    key = "ctl_" + os.path.splitext(strip)[0]
    DEFS[key] = component([
        focus_ring(B(-3, -3, w + 6, h + 6)),
        entry("strip", "Knob", {"version": 3, "knobType": "FilmStrip", "filmStrip": strip, "numFrames": frames, "invert": False,
                                "dragOrientation": orient, "handleName": "Data"}, B(0, 0, w, h)),
    ], actions=QL)
    return key


def save(im, name):
    im.save(os.path.join(OUT, name), optimize=True)
    return name


def label(b, remap, h=20.0, colour="fff08a3c", just="horizontallyCentred verticallyCentred", ind=None):
    style = {"version": 1, "font": {"version": 1, "name": LABEL_FONT, "style": "SemiBold", "height": h}, "colour": colour,
             "justification": just, "case": "Original"}
    return entry("label", "Label", {"version": 1, "textStyle": style, "type": "Value", "handleName": "Data"}, b, remap, ind=ind)


def slug(k):
    return re.sub(r"[^a-z0-9_]", "_", k.lower())


def fader_strip(length):
    """The slider's film strip: the rendered cap (with its shadow) at each position of the travel, over transparency."""
    name = "fader_%d.png" % length
    frames = FADER_FRAMES if length > 150 else 49
    if os.path.exists(os.path.join(OUT, name)):
        return name, frames
    cap = half(Image.open(os.path.join(RENDER, "cap.png")).convert("RGBA"))
    pad = 8
    fw, fh = CAP_W + 2 * pad, length + CAP_H + 2 * pad
    strip = Image.new("RGBA", (fw, fh * frames), (0, 0, 0, 0))
    for f in range(frames):
        y = pad + CAP_H / 2 + length * (1 - f / (frames - 1))     # frame 0 = the bottom (0)
        frame = Image.new("RGBA", (fw, fh), (0, 0, 0, 0))
        frame.alpha_composite(cap, (int(round(fw / 2 - cap.width / 2)), int(round(y - cap.height / 2))))
        strip.alpha_composite(frame, (0, f * fh))
    save(strip, name)
    return name, frames


def lever_strip(w, h):
    """The bender lever: the rendered handle along its slot, centre = the middle frame."""
    name = "lever_strip.png"
    frames = 41
    if not os.path.exists(os.path.join(OUT, name)):
        lev = half(Image.open(os.path.join(RENDER, "lever.png")).convert("RGBA"))
        strip = Image.new("RGBA", (w, h * frames), (0, 0, 0, 0))
        for f in range(frames):
            x = LEVER_W / 2 + LEVER_LEN * f / (frames - 1)
            fr = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            fr.alpha_composite(lev, (int(round(x - lev.width / 2)), int(round(h / 2 - lev.height / 2))))
            strip.alpha_composite(fr, (0, f * h))
        save(strip, name)
    return name, frames


def led_strip(w, h):
    """The arpeggio's range LEDs as an image strip on arp_range: frame k has LED k + 1 lit (1 at the bottom)."""
    name = "arp_leds.png"
    if not os.path.exists(os.path.join(OUT, name)):
        on = half(Image.open(os.path.join(RENDER, "led_on.png")).convert("RGBA"))
        off = half(Image.open(os.path.join(RENDER, "led_off.png")).convert("RGBA"))
        strip = Image.new("RGBA", (w, h * 4), (0, 0, 0, 0))
        for f in range(4):
            fr = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            for i in range(4):   # i = 0 is the top LED (4)
                lit = (3 - i) == f
                im = on if lit else off
                fr.alpha_composite(im, (int(round(w / 2 - im.width / 2)), int(round(4 + 12 * i + LED[1] / 2 - im.height / 2))))
            strip.alpha_composite(glow(fr) if True else fr, (0, f * h))
        save(strip, name)
    return name


def glow(im, colour=(255, 40, 20), radius=4, strength=0.9):
    """A soft red bloom round whatever glows (the LEDs and lit buttons' bright parts), as a camera sees a lit LED."""
    a = im.split()[3]
    r, g, b, _ = im.split()
    # the lit parts: strongly red (r high, g and b low), whatever the cap's own colour
    red = Image.eval(r, lambda v: 255 if v > 170 else 0)
    bright = Image.composite(red, Image.new("L", im.size, 0), Image.eval(g, lambda v: 255 if v < 110 else 0))
    halo = bright.filter(ImageFilter.GaussianBlur(radius)).point(lambda v: int(v * strength))
    layer = Image.new("RGBA", im.size, colour + (0,))
    layer.putalpha(halo)
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    out.alpha_composite(layer)
    out.alpha_composite(im)
    return out


FADER_FRAMES = 81


def knob_strip(name, frames_prefix, n):
    if not os.path.exists(os.path.join(OUT, name)):
        ims = [half(Image.open(os.path.join(RENDER, "%s_%02d.png" % (frames_prefix, i))).convert("RGBA")) for i in range(n)]
        w, h = ims[0].size
        strip = Image.new("RGBA", (w, h * n), (0, 0, 0, 0))
        for i, im in enumerate(ims):
            strip.alpha_composite(im, (0, i * h))
        save(strip, name)
    return name


def button_images(style):
    on, off = "btn_%s_on.png" % style, "btn_%s_off.png" % style
    for n in (on, off):
        if not os.path.exists(os.path.join(OUT, n)):
            im = half(Image.open(os.path.join(RENDER, n)).convert("RGBA"))
            if n == on:
                im = glow(im, radius=3 if style == "small" else 4)
            save(im, n)
    return on, off


def keyboard(kids):
    """The drawn keyboard for naming a preset: a full-page panel, the name, 42 keys; shown while kb_open = 1."""
    ind = ["IndexedEnabling/1/2/%s" % P("kb_open")]
    panel = save(half(Image.open(os.path.join(RENDER, "kb_panel.png")).convert("RGB")), "kb_panel.png")
    kids.append(entry("kb panel", "Image", {"version": 2, "imageType": "Regular", "colour": "0", "image": panel}, B(0, 0, W, H), ind=ind))
    kids.append(label(B(316, 30, 880, 52), P("fav_name"), h=38.0, colour="ffff5a3c", just="left verticallyCentred", ind=ind))
    for key, cap, x, y, w, h in keyboard_layout():
        imgs = []
        for st in ("on", "off"):
            im = half(Image.open(os.path.join(RENDER, "key_%dx%d_%s.png" % (w, h, st))).convert("RGBA"))
            d = ImageDraw.Draw(im)
            f = ImageFont.truetype(FONT, 22 if len(cap) == 1 else 16)
            d.text((w / 2, h / 2 + (2 if st == "on" else 0)), cap, font=f, fill=(40, 38, 34), anchor="mm")
            imgs.append(save(im, "kb_%s_%s.png" % (slug(key), st)))
        on, off = imgs
        kids.append(entry(key, "Button", {"version": 2, "onImage": on, "offImage": off, "buttonId": 1, "numButtonsInGroup": 1,
                                          "handleName": "Data", "gestureBehaviour": GESTURE}, B(x, y, w, h), P(key), ind=ind))


def tab(p):
    art = save(half(Image.open(os.path.join(RENDER, "bg_%s.png" % p.name.lower())).convert("RGB")), "%s.png" % p.name.lower())
    kids = [entry("bg", "Image", {"version": 2, "imageType": "Regular", "colour": "0", "image": art}, B(0, 0, W, H))]
    hide = ["IndexedEnabling/0/2/%s" % P("kb_open")]   # under the keyboard, the page's controls take no taps
    for w in p.w:
        key, b = w["key"], w["box"]
        if w["kind"] == "slider":
            name, n = fader_strip(w["len"])
            kids.append(entry(key, strip_def(name, b[2], b[3], n, "Vertical"), {"version": 1, "handleName": "Data"}, B(*b), P(key), focus="Yes", ind=hide))
        elif w["kind"] == "knob":
            if w["strip"] == "knob":
                name = knob_strip("knob.png", "knob", 64)
                n = 64
            else:
                k = w["strip"].replace("_strip", "")
                n = len(STEPPED[k])
                name = knob_strip("%s.png" % k, k, n)
            kids.append(entry(key, strip_def(name, b[2], b[3], n, "Vertical"), {"version": 1, "handleName": "Data"}, B(*b), P(key), focus="Yes", ind=hide))
        elif w["kind"] == "lever":
            name, n = lever_strip(b[2], b[3])
            kids.append(entry(key, strip_def(name, b[2], b[3], n, "Horizontal"), {"version": 1, "handleName": "Data"}, B(*b), "ResetOnGestureEnd/" + P(key), focus="Yes", ind=hide))
        elif w["kind"] == "leds":
            name = led_strip(b[2], b[3])
            kids.append(entry(key + " leds", "Image", {"version": 2, "imageType": "FilmStrip", "colour": "0", "image": name, "numFrames": 4,
                                                       "handleName": "Data"}, B(*b), P(key)))
        elif w["kind"] == "value":
            kids.append(label(B(*b), P(key), h=18.0))
        elif w["kind"] == "trig":   # a touch strip: frame 0 off, the rest the pressed cap; any touch gives a value above 0
            on, off = button_images(w["style"])
            name = "%s_strip.png" % key
            if not os.path.exists(os.path.join(OUT, name)):
                io, iff = Image.open(os.path.join(OUT, on)).convert("RGBA"), Image.open(os.path.join(OUT, off)).convert("RGBA")
                strip = Image.new("RGBA", (iff.width, iff.height * 21), (0, 0, 0, 0))
                for f in range(21):
                    strip.alpha_composite(iff if f == 0 else io, (0, f * iff.height))
                save(strip, name)
            kids.append(entry(key, strip_def(name, b[2], b[3], 21, "AbsoluteRotaryKnob"), {"version": 1, "handleName": "Data"}, B(*b),
                              "ResetOnGestureEnd/" + P(key), focus="No", ind=hide))
        elif w["kind"] == "button":
            on, off = button_images(w["style"])
            if key in ("fav_add", "fav_del"):
                hide_b = None   # the preset keys stay live (SAVE opens the keyboard over the page)
            else:
                hide_b = hide
            held = key == "lfo2_trig"   # the LFO-2 trigger acts while it is held: back to off when the finger lifts
            kids.append(entry("%s %d" % (key, w["bid"]), "Button", {"version": 2, "onImage": on, "offImage": off, "buttonId": w["bid"],
                                                                     "numButtonsInGroup": w["n"], "handleName": "Data",
                                                                     "gestureBehaviour": "Hold" if held else GESTURE},
                              B(*b), ("ResetOnGestureEnd/" + P(key)) if held else P(key), ind=hide_b))
    keyboard(kids)
    rects = []
    for g in p.qrows:
        ex = [p.extent[k] for k in g]
        rects.append((max(min(e[0] for e in ex), 2), max(min(e[1] for e in ex), 2), min(max(e[2] for e in ex), W - 2), min(max(e[3] for e in ex), H - 2)))
    for i in range(len(rects)):
        for j in range(i):
            a, b2 = rects[i], rects[j]
            assert a[2] <= b2[0] or b2[2] <= a[0] or a[3] <= b2[1] or b2[3] <= a[1], "%s: Q-Link blocks %d and %d overlap" % (p.name, j, i)
    p.rects = rects
    p.kids = kids
    return {"version": 1, "tabName": p.name, "fnKeyIndex": p.fn, "fnKeySubIndex": 0,
            "componentDefinition": component(kids, background=bg("ff2a2928")),
            "qlinkBoundsData": [B(r[0], r[1], r[2] - r[0], r[3] - r[1]) for r in rects]}


# ---- preview ------------------------------------------------------------------------------------------------------------
def defaults():
    """Each parameter's default as a 0..1 value (from the source's declarations)."""
    out = {}
    for m in re.finditer(r'slider\("([a-z0-9_]+)",\s*"[^"]*",\s*([0-9.]+)f\)', SRC):
        out[m.group(1)] = float(m.group(2))
    for m in re.finditer(r'choiceParam\("([a-z0-9_]+)",\s*"[^"]*",\s*(?:\{[^}]*\}|rangeNames\([a-z]+\)),\s*([0-9]+)\)', SRC):
        k = m.group(1)
        out[k] = int(m.group(2)) / max(1, len(CHOICES[k]) - 1)
    for m in re.finditer(r'onOff\("([a-z0-9_]+)",\s*"[^"]*",\s*([01])\)', SRC):
        out[m.group(1)] = float(m.group(2))
    for m in re.finditer(r'floatParam\("([a-z0-9_]+)",\s*"[^"]*",\s*(-?[0-9.]+)f,\s*(-?[0-9.]+)f,\s*(-?[0-9.]+)f', SRC):
        lo, hi, d = float(m.group(2)), float(m.group(3)), float(m.group(4))
        out[m.group(1)] = (d - lo) / (hi - lo)
    return out


def preview(p, qlinks=False, kb=False):
    img = Image.open(os.path.join(OUT, "%s.png" % p.name.lower())).convert("RGBA")
    d = ImageDraw.Draw(img)
    dv = defaults()
    tf = ImageFont.truetype(os.path.join(FONTS, "TitilliumWeb-SemiBold.ttf"), 13)
    for k in p.kids[1:]:
        if ("IndexedEnabling/1/2" in str(k["bounds"].get("additionalInvalidatingHandles", ""))) != kb:
            continue
        cd, (x, y, w, h) = k["componentData"], [int(v) for v in k["bounds"]["bounds"].split()]
        remap = k["handle remapping"]["map"]
        key = LOCK[int(remap[0]["value"].split()[-1])] if remap else None
        v = dv.get(key, 0.0)
        typ, data = cd["type"], cd["data"]
        if typ.startswith("ctl_"):
            sd = DEFS[typ]["componentsData"][1]["componentData"]["data"]
            strip = Image.open(os.path.join(OUT, sd["filmStrip"])).convert("RGBA")
            fr = int(round(v * (sd["numFrames"] - 1)))
            img.alpha_composite(strip.crop((0, fr * h, w, fr * h + h)), (x, y))
        elif typ == "Button":
            n = max(data["numButtonsInGroup"], 2)
            cur = int(round(v * (n - 1)))
            img.alpha_composite(Image.open(os.path.join(OUT, data["onImage" if cur == data["buttonId"] else "offImage"])).convert("RGBA"), (x, y))
        elif typ == "Image":
            im = Image.open(os.path.join(OUT, data["image"])).convert("RGBA")
            if data.get("imageType") == "FilmStrip":
                n = data["numFrames"]
                fr = int(round(v * (n - 1)))
                im = im.crop((0, fr * h, w, fr * h + h))
            img.alpha_composite(im, (x, y))
        elif typ == "Label":
            if kb:
                d.text((x + 6, y + h / 2), "Polar Brass_", font=ImageFont.truetype(os.path.join(FONTS, "TitilliumWeb-SemiBold.ttf"), 26), fill=(255, 90, 60), anchor="lm")
            else:
                ch = CHOICES.get(key)
                t = ch[int(round(v * (len(ch) - 1)))] if ch else "%+.0f" % (v * 100 - 50)
                d.text((x + w / 2, y + h / 2), t, font=tf, fill=(240, 138, 60), anchor="mm")
    if qlinks:
        for r in p.rects:
            d.rectangle(r, outline=(232, 60, 60), width=2)
    return img


def main():
    force = os.environ.get("RENDER") == "1"
    os.makedirs(WORK, exist_ok=True)
    pages = [page_vco(), page_vcf(), page_perform()]
    render(pages, force)
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    tabs = [tab(p) for p in pages]
    maps = []
    for p in pages:
        q = {"Q-Link %d" % n: -1 for n in range(1, 17)}
        for gi, keys in enumerate(p.qrows):
            for i, key in enumerate(keys):
                q["Q-Link %d" % (13 - 4 * gi + i)] = LOCK.index(key)
        maps.append({"Tab": p.fn + 1, "SubTab": 1, "Bank Direction": "RowTopDown", "Q-Links": q})
    defs = [{"key": "knob overlay", "value": overlay_def()}] + [{"key": k, "value": v} for k, v in DEFS.items()]
    repl = [{"key": P(k), "value": v} for k, v in CHOICES.items()]
    tui = {"pageData": {"version": 1, "componentDefinitions": {"version": 2, "importFiles": [], "localComponentDefinitions": defs},
                        "replacementStrings": repl, "info": {"version": 1, "type": "CompleteDescription"}, "tabs": tabs}}
    open(os.path.join(OUT, "TUI.json"), "w").write(dump(tui) + "\n")
    ql = {"version": 4, "info": {"version": 1, "type": "CompleteDescription"},
          "Screen Mode Q-Links": {"version": 4, "map": maps}, "Program Mode Q-Links": {"Q-Link %d" % n: -1 for n in range(1, 17)}}
    open(os.path.join(OUT, "Q-Links.json"), "w").write(dump(ql) + "\n")
    names = [f.lower() for f in os.listdir(OUT)]
    assert len(names) == len(set(names)), "file names clash on a case-insensitive drive"
    if "--preview" in sys.argv:
        os.makedirs(PREVIEW, exist_ok=True)
        for p in pages:
            preview(p).convert("RGB").save(os.path.join(PREVIEW, p.name.lower() + ".png"))
            preview(p, qlinks=True).convert("RGB").save(os.path.join(PREVIEW, p.name.lower() + "-qlinks.png"))
        preview(pages[0], kb=True).convert("RGB").save(os.path.join(PREVIEW, "keyboard.png"))
    print("wrote %s - %d tabs, %d files, %d KB" % (OUT, len(tabs), len(names), sum(os.path.getsize(os.path.join(OUT, f)) for f in os.listdir(OUT)) // 1024))


if __name__ == "__main__":
    main()
