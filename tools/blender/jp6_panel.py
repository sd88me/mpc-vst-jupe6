"""Jupe-6's panel in Blender (Cycles): the pages' plates and every moving part, from build/skin/layout.json (tools/make_tui.py).

The look follows the original's panel in the photos (private/docs): charcoal satin paint with fine grain; the white legends printed on
it (the ink layer make_tui.py draws, as a texture: slightly glossier than the paint, a hair raised); black slider slots and button
wells cut into the panel; the vent slits along the top; light grey slider caps with a cross groove and two orange marks; grey knobs
with a knurled skirt, a domed top and an orange pointer line; small translucent buttons that glow red when on; coloured square
buttons (purple, cream, light blue) with a red LED window. Parts are rendered over a shadow catcher in the panel's paint, so their
shadows land on the plate when the MPC draws them.
   docker run --rm -u $(id -u) -e SCALE=2 -v $PWD:/w analogspice-blender blender -b -P tools/blender/jp6_panel.py -- /w/build/skin/render all 48
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import *          # noqa: F401,F403 (scene, lights, camera, helpers; PW x PH = 1280 x 628, 1 unit = 100 px)
from lib import _inp

L = json.load(open("/w/build/skin/layout.json"))
for m in list(bpy.data.objects):
    pass


# ------------------------------------------------------------------------------------------------ materials
def satin_paint():
    """The panel: charcoal paint, satin, a fine grain and a faint mottle."""
    m = mat("panel", (0.0185, 0.0178, 0.0170), 0.42, spec=0.45, noise_bump=0.18, noise_col=0.12)
    return m


def printed_panel(ink_path):
    """The paint with the page's ink printed on it: the ink's alpha mixes in a white, slightly glossier finish."""
    m = bpy.data.materials.new("printed"); m.use_nodes = True; nt = m.node_tree; Lk = nt.links.new
    out = nt.nodes["Material Output"]; paint = nt.nodes["Principled BSDF"]
    paint.inputs["Base Color"].default_value = (0.0185, 0.0178, 0.0170, 1); paint.inputs["Roughness"].default_value = 0.42
    _inp(paint, "Specular IOR Level", "Specular").default_value = 0.45
    # grain and mottle
    tx = nt.nodes.new("ShaderNodeTexNoise"); tx.inputs["Scale"].default_value = 1400.0; tx.inputs["Detail"].default_value = 8
    bump = nt.nodes.new("ShaderNodeBump"); bump.inputs["Strength"].default_value = 0.12; bump.inputs["Distance"].default_value = 0.002
    Lk(tx.outputs["Fac"], bump.inputs["Height"]); Lk(bump.outputs["Normal"], paint.inputs["Normal"])
    mot = nt.nodes.new("ShaderNodeTexNoise"); mot.inputs["Scale"].default_value = 4.0
    mr = nt.nodes.new("ShaderNodeMapRange"); mr.inputs["To Min"].default_value = 0.36; mr.inputs["To Max"].default_value = 0.50
    Lk(mot.outputs["Fac"], mr.inputs["Value"]); Lk(mr.outputs["Result"], paint.inputs["Roughness"])
    ink = nt.nodes.new("ShaderNodeBsdfPrincipled")
    ink.inputs["Base Color"].default_value = (0.80, 0.80, 0.77, 1); ink.inputs["Roughness"].default_value = 0.30
    _inp(ink, "Specular IOR Level", "Specular").default_value = 0.5
    img = nt.nodes.new("ShaderNodeTexImage"); img.image = bpy.data.images.load(ink_path); img.interpolation = "Cubic"
    img.image.alpha_mode = "STRAIGHT"
    uv = nt.nodes.new("ShaderNodeTexCoord"); Lk(uv.outputs["UV"], img.inputs["Vector"])
    Lk(img.outputs["Color"], ink.inputs["Base Color"])   # the ink's own colour (white legends, blue bands, orange brackets)
    mix = nt.nodes.new("ShaderNodeMixShader")
    Lk(img.outputs["Alpha"], mix.inputs["Fac"]); Lk(paint.outputs[0], mix.inputs[1]); Lk(ink.outputs[0], mix.inputs[2])
    Lk(mix.outputs[0], out.inputs["Surface"])
    return m


M_HOLE = mat("hole", (0.002, 0.002, 0.002), 0.9, spec=0.1)
M_SLOTWALL = mat("slotwall", (0.010, 0.010, 0.010), 0.6, spec=0.3)
M_CAP = mat("capgrey", (0.50, 0.49, 0.44), 0.42, spec=0.45, noise_bump=0.10)
M_ORANGE = mat("orange", (0.85, 0.22, 0.03), 0.4, spec=0.4)
M_KNOB = mat("knobgrey", (0.30, 0.295, 0.27), 0.40, spec=0.45, noise_bump=0.12)
M_KNOBTOP = mat("knobtop", (0.34, 0.335, 0.31), 0.34, spec=0.5)
M_LCDGLASS = mat("lcdglass", (0.004, 0.003, 0.003), 0.05, spec=0.8, coat=1.0)
M_BEZ = mat("bezel", (0.012, 0.012, 0.012), 0.35, spec=0.5)


def plastic(name, base, rough=0.32, emit=None, emit_s=0.0, sss=0.0):
    m = mat(name, base, rough, spec=0.5, emit=emit, emit_s=emit_s)
    b = m.node_tree.nodes["Principled BSDF"]
    if sss:
        s = _inp(b, "Subsurface Weight", "Subsurface")
        if s: s.default_value = sss
    return m


BTN_COLOURS = {"purple": (0.30, 0.22, 0.62), "cream": (0.72, 0.68, 0.54), "cream_h": (0.72, 0.68, 0.54), "white": (0.78, 0.77, 0.72), "white_w": (0.78, 0.77, 0.72),
               "lightblue": (0.30, 0.45, 0.85), "blue": (0.10, 0.20, 0.62)}


# ------------------------------------------------------------------------------------------------ geometry helpers
def plane_uv(name, w_px, h_px, m):
    bm = bmesh.new(); bm.loops.layers.uv.new("UVMap")
    bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=0.5, calc_uvs=True)
    o = mesh_obj(name, bm, m); o.scale = (w_px / 100.0, h_px / 100.0, 1); return o


def rbox(name, w_px, h_px, d, cx_px, cy_px, z0, m, bev=None):
    """A box w x h px, d units deep, its top at z0 + d, centred on the page's (cx, cy)."""
    o = box(name, w_px / 100.0, h_px / 100.0, d, (X(cx_px), Y(cy_px), z0 + d / 2), m)
    if bev: bevel(o, bev, 3)
    return o


def recess(cx, cy, w, h, depth=0.05, wall=M_SLOTWALL, floor=M_HOLE, bev=0.004):
    """A cut in the panel: its floor dark, a hint of wall at the lit edge (a thin box sunk into the plate)."""
    rbox("floor", w, h, 0.002, cx, cy, -depth, floor)
    # the walls: four thin slabs
    t = 1.2
    rbox("wn", w + 2 * t, t, depth, cx, cy - h / 2 - t / 2, -depth, wall)
    rbox("ws", w + 2 * t, t, depth, cx, cy + h / 2 + t / 2, -depth, wall)
    rbox("ww", t, h, depth, cx - w / 2 - t / 2, cy, -depth, wall)
    rbox("we", t, h, depth, cx + w / 2 + t / 2, cy, -depth, wall)


def page_plate(pg):
    """The page: the printed plate with its cuts. The plate is a slab with the holes left open (a grid of strips round them would be
    needlessly complex: the cuts are dark floors just under a plate whose holes are punched by boolean)."""
    plate = plane_uv("plate", PW, PH, printed_panel(pg["ink"]))
    plate.location = (0, 0, 0)
    cutters = []

    def cutter(cx, cy, w, h):
        c = bpy.data.objects.new("cut", bpy.data.meshes.new("cut")); bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1.0); bm.to_mesh(c.data); bm.free()
        c.scale = (w / 100.0, h / 100.0, 0.2); c.location = (X(cx), Y(cy), 0); sc.collection.objects.link(c); c.hide_render = True
        cutters.append(c)

    # give the plate thickness so a boolean can punch it
    sol = plate.modifiers.new("solid", "SOLIDIFY"); sol.thickness = 0.03; sol.offset = -1
    for sl in pg["slots"]:
        if "hx0" in sl:   # the bender's slot, across
            cx, cy, w, h = (sl["hx0"] + sl["hx1"]) / 2, sl["hy"], sl["hx1"] - sl["hx0"], sl["hh"]
            cutter(cx, cy, w, h); recess(cx, cy, w, h, depth=0.08)
            continue
        cx, cy, w, h = sl["x"], (sl["y0"] + sl["y1"]) / 2, sl["w"], sl["y1"] - sl["y0"]
        cutter(cx, cy, w, h); recess(cx, cy, w, h, depth=0.06)
    for ho in pg["holes"]:
        x, y, w, h = ho["x"], ho["y"], ho["w"], ho["h"]
        cx, cy = x + w / 2, y + h / 2
        if ho["kind"] == "ledwell":
            rbox("ledwell", w, h, 0.004, cx, cy, 0.0, M_BEZ)
        elif ho["kind"] == "well":
            cutter(cx, cy, w, h); recess(cx, cy, w, h, depth=0.08)
        elif ho["kind"] == "lcd":   # a value window: a bevelled black frame round dark glass
            fr = rbox("lcdframe", w + 8, h + 8, 0.025, cx, cy, 0.0, M_BEZ, bev=0.01)
            rbox("lcd", w, h, 0.002, cx, cy, 0.024, M_LCDGLASS)
        elif ho["kind"] == "vents":  # rows of slits
            n = int(w // 13)
            for i in range(n):
                sx = x + 6 + i * 13
                cutter(sx, cy, 6, h); recess(sx, cy, 6, h, depth=0.12)
    for c in cutters:
        b = plate.modifiers.new("cut", "BOOLEAN"); b.operation = "DIFFERENCE"; b.object = c; b.solver = "FAST"
    return plate


# ------------------------------------------------------------------------------------------------ parts
def slider_cap():
    """The slider cap: a light grey block with rounded edges and an orange mark running in from each side edge."""
    w, h = L["cap"]
    o = box("cap", w / 100.0, h / 100.0, 0.16, (0, 0, 0.08), M_CAP); bevel(o, 0.022, 4); smooth(o, 30)
    for sx in (-1, 1):   # the orange marks run from each side edge in (the photos: no centre groove, the marks reach the edges)
        ml = w / 100.0 * 0.30
        box("mark", ml, 0.030, 0.008, (sx * (w / 200.0 - ml / 2 - 0.004), 0, 0.163), M_ORANGE)
    # the cap's stem in the slot (just a dark shadow under it)
    return o


def grey_knob(name):
    """The knob: a knurled grey skirt, a domed top, an orange line from the centre to the edge. Points up at angle 0."""
    R = L["knob_d"] / 200.0
    ribs, n = 36, 36 * 6
    bm = bmesh.new(); bot, top = [], []
    for i in range(n):
        t = 2 * math.pi * i / n
        f = 1.0 - 0.035 * (0.5 - 0.5 * math.cos(ribs * t)) ** 2
        bot.append(bm.verts.new((R * f * math.sin(t), R * f * math.cos(t), 0)))
        top.append(bm.verts.new((R * 0.93 * f * math.sin(t), R * 0.93 * f * math.cos(t), R * 0.62)))
    bm.faces.new(list(reversed(bot))); bm.faces.new(top)
    for i in range(n):
        j = (i + 1) % n; bm.faces.new((bot[i], bot[j], top[j], top[i]))
    body = mesh_obj(name, bm, M_KNOB); smooth(body, 35); bevel(body, R * 0.05, 3)
    dome = cylinder(name + "d", R * 0.80, R * 0.08, R * 0.60, M_KNOBTOP, 128, R * 0.70, body); smooth(dome); bevel(dome, R * 0.04, 3)
    line = box(name + "l", R * 0.08, R * 0.62, 0.006, (0, R * 0.40, R * 0.69), M_ORANGE); line.parent = body
    return body


def glow_plastic(name, base, lit):
    """The small buttons: translucent light grey plastic with a lamp behind; lit, it glows red from the centre out (a spherical
    gradient on the cap's own coordinates drives the emission), the edges staying the plastic's colour."""
    m = bpy.data.materials.new(name); m.use_nodes = True; nt = m.node_tree; Lk = nt.links.new
    b = nt.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*base, 1); b.inputs["Roughness"].default_value = 0.22
    _inp(b, "Specular IOR Level", "Specular").default_value = 0.55
    _inp(b, "Coat Weight", "Clearcoat").default_value = 0.4
    s_ = _inp(b, "Subsurface Weight", "Subsurface")
    if s_: s_.default_value = 0.25
    if lit:
        tc = nt.nodes.new("ShaderNodeTexCoord"); mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs["Scale"].default_value = (2.1, 2.3, 0.0)   # object space: the cap is a unit cube scaled
        gr = nt.nodes.new("ShaderNodeTexGradient"); gr.gradient_type = "SPHERICAL"
        Lk(tc.outputs["Object"], mp.inputs["Vector"]); Lk(mp.outputs["Vector"], gr.inputs["Vector"])
        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].position = 0.0; ramp.color_ramp.elements[0].color = (0, 0, 0, 1)
        ramp.color_ramp.elements[1].position = 0.92; ramp.color_ramp.elements[1].color = (1, 1, 1, 1)
        Lk(gr.outputs["Fac"], ramp.inputs["Fac"])
        pk = nt.nodes.new("ShaderNodeMath"); pk.operation = "POWER"; pk.inputs[1].default_value = 1.2   # peaked: bright core, long soft tail
        Lk(ramp.outputs["Color"], pk.inputs[0])
        mul = nt.nodes.new("ShaderNodeMath"); mul.operation = "MULTIPLY"; mul.inputs[1].default_value = 3.4
        Lk(pk.outputs[0], mul.inputs[0])
        _inp(b, "Emission Color", "Emission").default_value = (1.0, 0.03, 0.012, 1)
        Lk(mul.outputs[0], b.inputs["Emission Strength"])
        # the plastic itself: grey at the rim, a light translucent red through the middle, a deep red core
        tint = nt.nodes.new("ShaderNodeValToRGB"); cr = tint.color_ramp
        cr.elements[0].position = 0.0; cr.elements[0].color = (*base, 1)
        cr.elements[1].position = 0.95; cr.elements[1].color = (0.78, 0.02, 0.015, 1)
        mid = cr.elements.new(0.30); mid.color = (0.92, 0.28, 0.25, 1)
        Lk(gr.outputs["Fac"], tint.inputs["Fac"]); Lk(tint.outputs["Color"], b.inputs["Base Color"])
    return m


def led_mat(lit):
    if lit:
        return mat("ledon", (0.9, 0.04, 0.02), 0.15, spec=0.8, emit=(1.0, 0.025, 0.01), emit_s=2.6)
    return mat("ledoff", (0.13, 0.012, 0.01), 0.12, spec=0.8, coat=0.8)


def button(style, lit):
    if style == "small":
        w, h = L["btn_s"]
        o = box("btn", w / 100.0, h / 100.0, 0.13, (0, 0, 0.065), glow_plastic("btn", (0.66, 0.66, 0.64), lit))
        bevel(o, 0.03, 5); smooth(o, 30)
        return o
    w, h = {"cream_h": L["btn_h"], "white_w": L["btn_w"]}.get(style, L["btn_l"])
    m = plastic("btn" + style, BTN_COLOURS.get(style, (0.4, 0.4, 0.4)), 0.30)
    _inp(m.node_tree.nodes["Principled BSDF"], "Coat Weight", "Clearcoat").default_value = 0.25
    o = box("btn", w / 100.0, h / 100.0, 0.16, (0, 0, 0.08), m); bevel(o, 0.04, 6); smooth(o, 30)
    # the LED: a small rectangle recessed into the cap's top, a third of the way down, in a dark bezel
    ly = h / 100.0 * 0.5 - 0.11
    lw_, lh_ = (0.14, 0.055)
    if style == "white_w":   # the wide trigger: its LED centred, a little wider
        ly, lw_, lh_ = 0.0, 0.34, 0.07
    dz = -0.015 if lit else 0.0
    if lit:
        o.location.z += dz
    if style != "white_w":   # the wide LFO-2 trigger has no lamp
        box("ledbz", lw_ + 0.04, lh_ + 0.035, 0.012, (0, ly, 0.158 + dz), M_BEZ)
        box("led", lw_, lh_, 0.012, (0, ly, 0.162 + dz), led_mat(lit))
    return o


def lone_led(lit):
    w, h = L["led"]
    o = box("led", w / 100.0, h / 100.0, 0.03, (0, 0, 0.015), led_mat(lit)); bevel(o, 0.008, 3)
    return o


def lever():
    """The bender's handle: a black moulded lever head, ribbed across, seen from above."""
    lw = L["lever_w"]
    o = box("lever", lw / 100.0, 0.46, 0.20, (0, 0, 0.10), bakelite("leverk", (0.012, 0.012, 0.013))); bevel(o, 0.05, 6); smooth(o, 30)
    for i in range(-3, 4):
        box("rib", lw / 100.0 * 0.86, 0.018, 0.012, (0, i * 0.055, 0.203), mat("rib", (0.03, 0.03, 0.032), 0.5))
    return o


def kb_key(w, h, lit):
    m = plastic("key", (0.60, 0.58, 0.50) if not lit else (0.45, 0.43, 0.37), 0.34)
    o = box("key", (w - 8) / 100.0, (h - 8) / 100.0, 0.14, (0, 0, 0.07 - (0.03 if lit else 0)), m); bevel(o, 0.035, 4); smooth(o, 30)
    return o


# ------------------------------------------------------------------------------------------------ rendering
PAINT = satin_paint()


def clear():
    for o in list(bpy.data.objects):
        if o.type in ("MESH",):
            bpy.data.objects.remove(o, do_unlink=True)


def shoot(path, w_px, h_px):
    sc.render.resolution_x, sc.render.resolution_y = int(w_px), int(h_px)
    cam_d.ortho_scale = max(w_px, h_px) / 100.0
    sc.render.filepath = path; bpy.ops.render.render(write_still=True)


def render_page(pg):
    clear(); sc.render.film_transparent = False
    page_plate(pg)
    set_view(PW / 2, PH / 2, PW, PH)
    sc.render.filepath = os.path.join(OUT, "bg_%s.png" % pg["name"]); bpy.ops.render.render(write_still=True)
    print("done page", pg["name"])


def render_part(name, make, w_px, h_px, poses=None):
    """make() builds the part at the origin; poses: a list of (suffix, pose(o)) for film-strip frames."""
    clear(); sc.render.film_transparent = True
    pl = plane_uv("catch", 2000, 2000, PAINT); pl.is_shadow_catcher = True
    o = make()
    cam.location = (0, 0, 20)
    if poses is None:
        shoot(os.path.join(OUT, name + ".png"), w_px, h_px)
    else:
        for suffix, pose in poses:
            pose(o); shoot(os.path.join(OUT, "%s_%s.png" % (name, suffix)), w_px, h_px)
    print("done part", name)


what = MODE   # "all", "pages", "parts"
if what in ("all", "pages"):
    for pg in L["pages"]:
        render_page(pg)
    render_page(L["kb_page"])
    os.replace(os.path.join(OUT, "bg_kb.png"), os.path.join(OUT, "kb_panel.png"))
if what in ("all", "parts"):
    cw, ch = L["cap"]
    render_part("cap", slider_cap, cw + 36, ch + 36)
    kb = L["knob_box"]
    render_part("knob", lambda: grey_knob("k"), kb, kb, [("%02d" % i, (lambda a: lambda o: turn(o, a))(a)) for i, a in enumerate(L["knob_angles"])])
    for key, angles in L["stepped"].items():
        render_part(key, lambda: grey_knob("k"), kb, kb, [("%02d" % i, (lambda a: lambda o: turn(o, a))(a)) for i, a in enumerate(angles)])
    for style in L["styles"]:
        w, h = {"small": L["btn_s"], "cream_h": L["btn_h"], "white_w": L["btn_w"]}.get(style, L["btn_l"])
        for lit in (False, True):
            render_part("btn_%s_%s" % (style, "on" if lit else "off"), (lambda s, l: lambda: button(s, l))(style, lit), w + 4, h + 4)
    lw, lh = L["led"]
    for lit in (False, True):
        render_part("led_%s" % ("on" if lit else "off"), (lambda l: lambda: lone_led(l))(lit), lw + 8, lh + 8)
    render_part("lever", lever, L["lever_w"] + 24, 64)
    sizes = sorted({(k[4], k[5]) for k in L["kb"]})
    for w, h in sizes:
        for lit in (False, True):
            render_part("key_%dx%d_%s" % (w, h, "on" if lit else "off"), (lambda w, h, l: lambda: kb_key(w, h, l))(w, h, lit), w, h)
print("done all")
