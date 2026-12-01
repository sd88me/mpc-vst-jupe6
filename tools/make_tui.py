#!/usr/bin/env python3
"""Jovian-6's native MPC skin: skins/TUI.json + skins/Q-Links.json + the PNGs they use.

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
LOGO_FONT = os.path.join(FONTS, "Earth_Normal.ttf")      # licensed, not in the repository (tools/fonts/FONTS.md)
if not os.path.exists(LOGO_FONT):
    sys.exit("make_tui.py: %s is missing (tools/fonts/FONTS.md); the committed skins/ are already drawn" % LOGO_FONT)   # the panel's legends are a grotesque; Liberation Sans (OFL) is the nearest free face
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
    elif kind == "env":       # ENV-1 polarity, normal
        ink.poly([(x0, y1), (x0 + w * 0.25, y0), (x0 + w * 0.5, cy), (x0 + w * 0.8, cy), (x1, y1)], lw)
    elif kind == "envinv":
        ink.poly([(x0, y0), (x0 + w * 0.25, y1), (x0 + w * 0.5, cy), (x0 + w * 0.8, cy), (x1, y0)], lw)


# ---- layout ------------------------------------------------------------------------------------------------------------
HEADER = 62                     # the top strip: vents, PRESET SAVE / DELETE, the wordmark
BAND0, BAND1 = 72, 100          # a section band's two rules
SL_TOP, SL_LEN = 168, 318       # sliders: the scale's 10 at SL_TOP, 0 at SL_TOP + SL_LEN
SL_CAPY = 136                   # their names
CAP_W, CAP_H = 44, 24           # a slider cap (px)
KNOB_D = 62                     # a knob's skirt (px)
KNOB_BOX = 96                   # its film-strip frame
BTN_S = (36, 22)                # the small translucent buttons
BTN_L = (44, 40)                # the coloured square buttons
SW_KNOB = 150                   # a knob's sweep from the top, each way (degrees)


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
    def sections(self, spans, y_bottom=H - 10):
        """The white bands: two rules with the titles between, a rule between sections down the page."""
        x0, x1 = spans[0][1], spans[-1][2]
        self.ink.line(x0, BAND0, x1, BAND0, 2.0)
        self.ink.line(x0, BAND1, x1, BAND1, 2.0)
        for title, a, b in spans:
            if title:
                self.ink.text(title, (a + b) / 2, (BAND0 + BAND1) / 2 + 1, 15.5)
        for _, a, b in spans[1:]:
            self.ink.line(a, BAND0, a, y_bottom, 1.4)
        self.bands.append((x0, x1))

    def scale(self, cx, left=True, right=True, nums_l=False, nums_r=False):
        """A slider's printed scale: 11 ticks each side, long at 0 / 5 / 10, the numbers outside."""
        for i in range(11):
            y = SL_TOP + SL_LEN * i / 10
            long = i % 5 == 0
            if left:
                self.ink.line(cx - (24 if long else 20), y, cx - 9, y, 1.6 if long else 1.2)
            if right:
                self.ink.line(cx + 9, y, cx + (24 if long else 20), y, 1.6 if long else 1.2)
            if long:
                n = str(10 - i)
                if nums_l:
                    self.ink.text(n, cx - 28, y + 1, 10.5, "r")
                if nums_r:
                    self.ink.text(n, cx + 28, y + 1, 10.5, "l")

    # -- controls
    def slider(self, key, cx, name=None, nums=(False, False), sub=None):
        if name:
            self.ink.text(name, cx, SL_CAPY, 12.5)
        if sub:
            self.ink.text(sub, cx, SL_CAPY - 17, 10.5)
        self.scale(cx, nums_l=nums[0], nums_r=nums[1])
        self.slots.append({"x": cx, "y0": SL_TOP - 14, "y1": SL_TOP + SL_LEN + 14, "w": 9})
        pad = 8
        b = (cx - CAP_W // 2 - pad, SL_TOP - CAP_H // 2 - pad, CAP_W + 2 * pad, SL_LEN + CAP_H + 2 * pad)
        self.w.append({"kind": "slider", "key": key, "box": b})
        self.ext(key, (cx - 26, SL_CAPY - 10, cx + 26, SL_TOP + SL_LEN + 18))

    def knob(self, key, cx, cy, name=None, lo="0", hi="10", mid="5", strip="knob", detents=None, value=False, ticks=11):
        """A grey knob over its printed scale; detents: the positions' angles (a stepped knob's own strip)."""
        r = KNOB_D / 2
        if detents is None:
            for i in range(ticks):
                a = -SW_KNOB + 2 * SW_KNOB * i / (ticks - 1)
                big = i in (0, ticks // 2, ticks - 1)
                self._tick(cx, cy, r + 5, r + (13 if big else 10), a, 1.8 if big else 1.3)
            for t, a in ((lo, -SW_KNOB), (mid, 0), (hi, SW_KNOB)):
                if t:
                    x, y = polar(cx, cy, r + 22, a)
                    self.ink.text(t, x, y, 11)
        elif lo or hi:   # a stepped knob's positions, and its end legends
            for a in detents:
                self._tick(cx, cy, r + 5, r + 10, a, 1.4)
            for t, a in ((lo, detents[0]), (hi, detents[-1])):
                if t:
                    x, y = polar(cx, cy, r + 24, a)
                    self.ink.text(t, x, y, 10)
        if name:
            self.ink.text(name, cx, cy - r - (40 if detents else 34), 12.5)
        self.knobs.append({"x": cx, "y": cy, "r": r})
        b = (cx - KNOB_BOX // 2, cy - KNOB_BOX // 2, KNOB_BOX, KNOB_BOX)
        self.w.append({"kind": "knob", "key": key, "box": b, "strip": strip})
        self.ext(key, (cx - 46, cy - r - 46, cx + 46, cy + r + 30))
        if value:
            vb = (cx - 32, cy + r + 34, 64, 24)
            self.holes.append({"x": vb[0], "y": vb[1], "w": vb[2], "h": vb[3], "kind": "lcd"})
            self.w.append({"kind": "value", "key": key, "box": vb})
            self.ext(key, (vb[0], vb[1], vb[0] + vb[2], vb[1] + vb[3]))

    def _tick(self, cx, cy, r0, r1, a, w):
        x0, y0 = polar(cx, cy, r0, a)
        x1, y1 = polar(cx, cy, r1, a)
        self.ink.line(x0, y0, x1, y1, w)

    def button(self, key, x, y, bid=1, n=1, style="small", caption=None, cap_pos="below", glyph_kind=None, cap_size=10.5):
        """A button: style small (translucent, glows red), or a colour (purple, blue, cream, lightblue: square, a red LED)."""
        w, h = BTN_S if style == "small" else BTN_L
        self.holes.append({"x": x - 3, "y": y - 3, "w": w + 6, "h": h + 6, "kind": "well"})
        self.w.append({"kind": "button", "key": key, "box": (x - 2, y - 2, w + 4, h + 4), "style": style, "bid": bid, "n": n})
        ex = [x - 4, y - 4, x + w + 4, y + h + 4]
        if caption:
            if cap_pos == "below":
                self.ink.text(caption, x + w / 2, y + h + 12, cap_size)
                ex[3] = y + h + 20
            elif cap_pos == "above":
                self.ink.text(caption, x + w / 2, y - 12, cap_size)
                ex[1] = y - 20
            elif cap_pos == "right":
                tw = self.ink.text(caption, x + w + 8, y + h / 2 + 1, cap_size, "l")
                ex[2] = x + w + 10 + tw
            elif cap_pos == "left":
                tw = self.ink.text(caption, x - 8, y + h / 2 + 1, cap_size, "r")
                ex[0] = x - 10 - tw
        if glyph_kind:
            glyph(self.ink, glyph_kind, x + w + 22, y + h / 2)
            ex[2] = x + w + 36
        self.ext(key, tuple(ex))

    def radio(self, key, xs_ys, style="small", captions=None, cap_pos="below", glyphs=None, ids=None, cap_size=10.5):
        n = len(CHOICES[key])
        for i, (x, y) in enumerate(xs_ys):
            self.button(key, x, y, bid=ids[i] if ids else i, n=n, style=style, caption=captions[i] if captions else None,
                        cap_pos=cap_pos, glyph_kind=glyphs[i] if glyphs else None, cap_size=cap_size)


def polar(cx, cy, r, deg):
    a = math.radians(deg)
    return cx + r * math.sin(a), cy - r * math.cos(a)


VENTS = (18, 560, 14, 40)       # the vent slots in the header: x0, x1, y0, y1


def header(p):
    """Every page's top strip: the vent slots, PRESET SAVE / DELETE, the wordmark."""
    p.ink.text("PRESET", 632, 31, 11, "r")
    p.button("fav_add", 644, 11, style="cream", caption="SAVE", cap_pos="right")
    p.button("fav_del", 744, 11, style="cream", caption="DELETE", cap_pos="right")
    # the wordmark: our own name in a wide geometric face, as 1980s Roland model titles were set (Earth; Microgramma's class),
    # emboldened to the original's weight. The labels stay in a neo-grotesque (Liberation Sans: Arial / Helvetica metrics).
    wm = Image.new("RGBA", (900 * S, 80 * S), (0, 0, 0, 0))
    f = ImageFont.truetype(LOGO_FONT, int(44 * S))
    d = ImageDraw.Draw(wm)
    sw = int(1.4 * S)
    d.text((10 * S, 40 * S), "JOVIAN", font=f, fill=INK, anchor="lm", stroke_width=sw, stroke_fill=INK)
    x = 10 * S + f.getlength("JOVIAN") + 8 * S          # Earth has no hyphen: the dash is drawn, at the letters' middle
    top, bot = d.textbbox((0, 40 * S), "N", font=f, anchor="lm")[1::2]
    mid = (top + bot) / 2
    d.rectangle([x, mid - 3 * S, x + 16 * S, mid + 3 * S], fill=INK)
    d.text((x + 24 * S, 40 * S), "6", font=f, fill=INK, anchor="lm", stroke_width=sw, stroke_fill=INK)
    wm = wm.crop(wm.getbbox())
    if wm.width > 300 * S:
        wm = wm.resize((300 * S, int(wm.height * 300 * S / wm.width)), Image.LANCZOS)
    x = (W - 18) * S - wm.width
    p.ink.im.alpha_composite(wm, (x, int(8 * S)))
    p.ink.text("SIX VOICE CIRCUIT-MODELLED POLYPHONIC", (W - 18) - wm.width / S, 58, 8.5, "l", track=0.12)
    p.holes.append({"x": VENTS[0], "y": VENTS[2], "w": VENTS[1] - VENTS[0], "h": VENTS[3] - VENTS[2], "kind": "vents"})


# ---- the pages -----------------------------------------------------------------------------------------------------------
def page_vco():
    p = Page("VCO", 0)
    header(p)
    spans = [("LFO-1", 16, 200), ("VCO MOD", 200, 366), ("PWM", 366, 532), ("VCO-1", 532, 812), ("VCO-2", 812, 1150), ("MIXER", 1150, 1264)]
    p.sections(spans)
    # LFO-1: RATE, DELAY; WAVEFORM
    p.slider("lfo1_rate", 52, "RATE", nums=(True, False))
    p.slider("lfo1_delay", 106, "DELAY")
    p.ink.text("WAVEFORM", 166, SL_CAPY, 10.5)
    p.radio("lfo1_wave", [(140, 168 + 46 * i) for i in range(4)], glyphs=["tri", "sawdown", "square", None])
    p.ink.text("RANDOM", 158, 168 + 46 * 3 + 36, 9.5)
    # VCO MOD: LFO, ENV-1; VCO-1 / VCO-2
    p.slider("vcomod_lfo", 246, "LFO", nums=(True, False))
    p.slider("vcomod_env", 298, "ENV-1", nums=(False, False))
    p.button("vcomod_vco1", 326, 230, caption="VCO-1", cap_pos="above")
    p.button("vcomod_vco2", 326, 290, caption="VCO-2", cap_pos="below")
    # PWM: PW, PWM; ENV-1 / LFO
    p.slider("pw", 412, "PW", nums=(True, False))
    p.slider("pwm", 464, "PWM", nums=(False, False))
    p.radio("pwm_src", [(492, 230), (492, 290)], captions=["ENV-1", "LFO"], cap_pos="above")
    p.ink.line(464 + 18, SL_CAPY, 510, SL_CAPY, 1.2)          # the PWM name's leader to its selector, as on the panel
    p.ink.line(510, SL_CAPY, 510, 205, 1.2)
    # VCO-1: CROSS MOD MANUAL / ENV-1; RANGE; WAVEFORM
    p.slider("xmod_manual", 580, "MANUAL", nums=(True, False))
    p.slider("xmod_env", 632, "ENV-1")
    p.ink.text("CROSS MOD", 606, SL_CAPY - 30, 10.5)
    p.ink.poly([(580, SL_CAPY - 12), (580, SL_CAPY - 20), (632, SL_CAPY - 20), (632, SL_CAPY - 12)], 1.2)
    feet_knob(p, "vco1_range", 716, 250, vco2=False)
    p.ink.text("WAVEFORM", 772, SL_CAPY, 10.5)
    p.button("vco1_tri", 752, 190, glyph_kind="tri")
    p.button("vco1_saw", 752, 240, glyph_kind="saw")
    p.button("vco1_pulse", 752, 290, glyph_kind="pulse")
    p.button("vco1_square", 752, 340, glyph_kind="square")
    # VCO-2: SYNC; RANGE; TUNE; WAVEFORM
    p.ink.text("SYNC", 850, SL_CAPY, 10.5)
    p.radio("sync", [(832, 190 + 56 * i) for i in range(3)], captions=["OFF", "1→2", "2→1"], cap_pos="below", cap_size=9.5)
    feet_knob(p, "vco2_range", 944, 250, vco2=True)
    p.knob("vco2_tune", 1036, 250, "TUNE", lo="-", hi="+", mid="0", value=True)
    p.ink.text("WAVEFORM", 1100, SL_CAPY, 10.5)
    p.button("vco2_tri", 1084, 190, glyph_kind="tri")
    p.button("vco2_saw", 1084, 240, glyph_kind="saw")
    p.button("vco2_pulse", 1084, 290, glyph_kind="pulse")
    p.button("vco2_noise", 1084, 340)
    p.ink.text("NOISE", 1084 + BTN_S[0] + 24, 340 + BTN_S[1] / 2 + 1, 9.5)
    # MIXER
    p.knob("mix", 1207, 250, "MIX", lo="VCO-1", hi="VCO-2", mid="")
    p.qrows = [["lfo1_rate", "lfo1_delay", "vcomod_lfo", "vcomod_env"], ["pw", "pwm", "xmod_manual", "xmod_env"],
               ["vco1_range", "vco2_range", "vco2_tune", "mix"]]
    # the lower strip: the panel's own hints
    p.ink.text("SLIDERS AND KNOBS: DRAG OR Q-LINK   •   BUTTONS: TAP", 640, 600, 9, colour=(150, 150, 146), track=0.08)
    return p


def feet_knob(p, key, cx, cy, vco2):
    """VCO RANGE: a knob stepping in semitones from 32' to 2' (VCO-2 adds LOW and HIGH at the ends), the footages printed round it."""
    n = len(CHOICES[key])
    if vco2:
        angles = [-150] + [-120 + 5 * i for i in range(49)] + [150]
        marks = [("LOW", -150), ("32'", -120), ("16'", -60), ("8'", 0), ("4'", 60), ("2'", 120), ("HIGH", 150)]
    else:
        angles = [-120 + 5 * i for i in range(49)]
        marks = [("32'", -120), ("16'", -60), ("8'", 0), ("4'", 60), ("2'", 120)]
    r = KNOB_D / 2
    for t, a in marks:
        p._tick(cx, cy, r + 5, r + 13, a, 1.8)
        x, y = polar(cx, cy, r + 26, a)
        p.ink.text(t, x, y, 10 if len(t) > 3 else 11)
    for i, a in enumerate(angles):   # the semitone detents, short
        if not any(abs(a - m[1]) < 1e-6 for m in marks):
            p._tick(cx, cy, r + 5, r + 8, a, 1.0)
    p.knob(key, cx, cy, "RANGE", lo=None, hi=None, mid=None, strip="%s_strip" % key, detents=angles, value=True)
    STEPPED[key] = angles


STEPPED = {}


def page_vcf():
    p = Page("VCF", 1)
    header(p)
    spans = [("VCF", 16, 470), ("VCA", 470, 612), ("ENV-1", 612, 952), ("ENV-2", 952, 1264)]
    p.sections(spans)
    # VCF: MODE (HPF, BPF, LPF), FREQ, RES, ENV select, ENV, LFO, KYBD
    p.ink.text("MODE", 52, SL_CAPY, 10.5)
    p.radio("vcf_mode", [(34, 296), (34, 246), (34, 196)], captions=["LPF", "BPF", "HPF"], cap_pos="below", cap_size=9.5)   # HPF on top, as on the panel
    p.slider("vcf_freq", 116, "FREQ", nums=(True, False))
    p.slider("vcf_res", 170, "RES")
    p.radio("vcf_env_src", [(226, 230), (226, 290)], captions=["ENV-1", "ENV-2"], cap_pos="above")
    p.slider("vcf_env", 300, "ENV")
    p.slider("vcf_lfo", 354, "LFO")
    p.slider("vcf_kybd", 408, "KYBD", nums=(False, True))
    # VCA
    p.slider("vca_level", 512, "LEVEL", sub="ENV-2", nums=(True, False))
    p.slider("vca_lfo", 566, "LFO")
    # ENV-1: POLARITY, A D S R, KEY FOLLOW
    p.ink.text("POLARITY", 654, SL_CAPY, 10.5)
    p.radio("env1_pol", [(636, 196), (636, 252)], glyphs=None, captions=None)
    glyph(p.ink, "env", 654, 196 - 12, 22, 9)
    glyph(p.ink, "envinv", 654, 252 + BTN_S[1] + 13, 22, 9)
    for i, (k, n) in enumerate([("env1_a", "A"), ("env1_d", "D"), ("env1_s", "S"), ("env1_r", "R")]):
        p.slider(k, 712 + 50 * i, n, nums=(i == 0, False))
    p.slider("env1_kf", 910, "FOLLOW", sub="KEY")
    # ENV-2: A D S R, KEY FOLLOW
    for i, (k, n) in enumerate([("env2_a", "A"), ("env2_d", "D"), ("env2_s", "S"), ("env2_r", "R")]):
        p.slider(k, 1000 + 50 * i, n, nums=(i == 0, False))
    p.slider("env2_kf", 1206, "FOLLOW", sub="KEY", nums=(False, True))
    p.qrows = [["vcf_freq", "vcf_res", "vcf_env", "vcf_lfo"], ["vcf_kybd", "vca_level", "vca_lfo"],
               ["env1_a", "env1_d", "env1_s", "env1_r"], ["env2_a", "env2_d", "env2_s", "env2_r"]]
    return p


def page_perform():
    p = Page("PERFORM", 2)
    header(p)
    # the row of the panel's performance strip: GLIDE, ARPEGGIO, ASSIGN (coloured bands, as the original's)
    spans = [("", 16, 150), ("GLIDE", 150, 420), ("ARPEGGIO", 420, 860), ("ASSIGN", 860, 1264)]
    p.sections(spans, y_bottom=330)
    # VOLUME (the panel's left end)
    p.knob("volume", 83, 196, "VOLUME")
    # GLIDE: TIME, then OFF / PORTAMENTO / GLISSANDO
    p.knob("glide_time", 205, 196, "TIME")
    p.radio("glide", [(262 + 50 * i, 176) for i in range(3)], style="purple", captions=["OFF", "PORTA", "GLISS"], cap_pos="below", cap_size=9)
    # ARPEGGIO: RATE, RANGE 1-4, the mode, SYNC (to the MPC's tempo)
    p.knob("arp_rate", 476, 196, "RATE")
    p.ink.text("RANGE", 606, 136, 10.5)
    p.radio("arp_range", [(540 + 44 * i, 156) for i in range(4)], style="small", captions=["1", "2", "3", "4"], cap_pos="below", cap_size=10)
    p.radio("arp_mode", [(528 + 48 * i, 232) for i in range(5)], style="purple", captions=["OFF", "UP", "DOWN", "U&D", "D&U"], cap_pos="below", cap_size=9)
    p.ink.text("SYNC", 816, 128, 10.5)
    p.knob("arp_sync", 816, 186, None, lo="FREE", hi="1/32", mid="", strip="arp_sync_strip", detents=[-120 + 40 * i for i in range(7)], value=True)
    STEPPED["arp_sync"] = [-120 + 40 * i for i in range(7)]
    # ASSIGN: UNISON DETUNE, the modes, HOLD
    p.knob("detune", 906, 196, "DETUNE")
    p.ink.text("UNISON", 906, 113, 10.5)
    p.radio("assign", [(958 + 50 * i, 176) for i in range(5)], style="purple", captions=["SOLO", "UNISON", "S.UNI", "POLY-1", "POLY-2"],
            cap_pos="below", cap_size=8.5)
    p.button("hold", 1212, 176, style="purple", caption="HOLD", cap_pos="below", cap_size=9)
    # the lower row: BENDER and LFO-2 (the left-hand controller block), MASTER TUNE, QUALITY
    spans2 = [("BENDER", 16, 420), ("LFO-2", 420, 812), ("TUNING", 812, 1000), ("QUALITY", 1000, 1264)]
    y0, y1 = 350, 378
    x0, x1 = spans2[0][1], spans2[-1][2]
    p.ink.line(x0, y0, x1, y0, 2.0)
    p.ink.line(x0, y1, x1, y1, 2.0)
    for t, a, b in spans2:
        p.ink.text(t, (a + b) / 2, (y0 + y1) / 2 + 1, 15.5)
    for _, a, b in spans2[1:]:
        p.ink.line(a, y0, a, H - 10, 1.4)
    ky = 482
    p.knob("bend_vco", 70, ky, "VCO")
    p.knob("bend_vcf", 170, ky, "VCF")
    p.button("bend_vco1", 236, 520, style="cream", caption="VCO-1", cap_pos="below", cap_size=9)
    p.button("bend_vco2", 290, 520, style="cream", caption="VCO-2", cap_pos="below", cap_size=9)
    p.button("bend_wide", 344, 520, style="cream", caption="WIDE", cap_pos="below", cap_size=9)
    p.ink.text("BEND", 316, 432, 10.5)
    p.ink.text("PITCH BEND AND MOD WHEEL", 316, 448, 8, colour=(170, 170, 166))
    p.knob("lfo2_vco", 466, ky, "VCO")
    p.knob("lfo2_vcf", 558, ky, "VCF")
    p.knob("lfo2_rate", 650, ky, "RATE")
    p.knob("lfo2_rise", 742, ky, "RISE")
    p.knob("master_tune", 906, ky, "MASTER TUNE", lo="-", hi="+", mid="0")
    p.radio("quality", [(1040 + 66 * i, 470) for i in range(3)], style="lightblue", captions=["HQ", "AUTO", "ECO"], cap_pos="below", cap_size=9.5)
    p.ink.text("HQ: VOICES AT 2X   ECO: AT 1X", 1132, 560, 8, colour=(170, 170, 166))
    p.qrows = [["volume", "glide_time", "arp_rate", "detune"], ["bend_vco", "bend_vcf", "lfo2_vco"],
               ["lfo2_vcf", "lfo2_rate", "lfo2_rise", "master_tune"]]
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
              "btn_s": BTN_S, "btn_l": BTN_L, "knob_angles": [-SW_KNOB + 2 * SW_KNOB * i / 63 for i in range(64)],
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
    want = ["bg_%s.png" % p.name.lower() for p in pages] + ["cap.png", "knob_00.png", "btn_small_on.png", "kb_panel.png"]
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


def fader_strip(page_bg):
    """The slider's film strip: the rendered cap (with its shadow) at each position of the travel, over transparency."""
    name = "fader.png"
    if os.path.exists(os.path.join(OUT, name)):
        return name, FADER_FRAMES
    cap = half(Image.open(os.path.join(RENDER, "cap.png")).convert("RGBA"))
    pad = 8
    fw, fh = CAP_W + 2 * pad, SL_LEN + CAP_H + 2 * pad
    strip = Image.new("RGBA", (fw, fh * FADER_FRAMES), (0, 0, 0, 0))
    for f in range(FADER_FRAMES):
        y = pad + CAP_H / 2 + SL_LEN * (1 - f / (FADER_FRAMES - 1))     # frame 0 = the bottom (0)
        frame = Image.new("RGBA", (fw, fh), (0, 0, 0, 0))
        frame.alpha_composite(cap, (int(round(fw / 2 - cap.width / 2)), int(round(y - cap.height / 2))))
        strip.alpha_composite(frame, (0, f * fh))
    save(strip, name)
    return name, FADER_FRAMES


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
            save(half(Image.open(os.path.join(RENDER, n)).convert("RGBA")), n)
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
            name, n = fader_strip(None)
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
        elif w["kind"] == "value":
            kids.append(label(B(*b), P(key), h=18.0))
        elif w["kind"] == "button":
            on, off = button_images(w["style"])
            if key in ("fav_add", "fav_del"):
                hide_b = None   # the preset keys stay live (SAVE opens the keyboard over the page)
            else:
                hide_b = hide
            kids.append(entry("%s %d" % (key, w["bid"]), "Button", {"version": 2, "onImage": on, "offImage": off, "buttonId": w["bid"],
                                                                     "numButtonsInGroup": w["n"], "handleName": "Data", "gestureBehaviour": GESTURE},
                              B(*b), P(key), ind=hide_b))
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
            img.alpha_composite(Image.open(os.path.join(OUT, data["image"])).convert("RGBA"), (x, y))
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
