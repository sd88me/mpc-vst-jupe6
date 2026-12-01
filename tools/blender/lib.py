"""(From mpc-vst-analogspice tools/blender/lib.py, the same author's; PW / PH set for Jovian-6's pages.)
Shared scene for rendering the chain skin's panels in Blender (Cycles, orthographic, top-down, 1 Blender unit = 100 px):
studio lights, materials, printed legends, rack plates with slots, screws, toggles, lamps, and the runner that renders a panel
(full / bg) or its moving parts' film strips (parts, each over a shadow catcher). Panel scripts import this and define build() and JOBS.
   docker run --rm -u $(id -u) -e SCALE=2 -v ~/mpc-vst-analogspice:/w -v ~/mpc-vst-mono101/tools/fonts:/fonts:ro -v ~/mpc-vst-profit5/skin/fonts:/fonts2:ro \
       analogspice-blender blender -b -P tools/blender/<panel>.py -- OUTDIR full|bg|parts|look [samples] [part ...]"""
import bpy, bmesh, math, os, sys
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT = argv[0] if argv else "/w/build/blender"
MODE = argv[1] if len(argv) > 1 else "full"
SAMPLES = int(argv[2]) if len(argv) > 2 else 96
os.makedirs(OUT, exist_ok=True)
FONT = "/fonts/TitilliumWeb-SemiBold.ttf"
FONT_SANS = "/fonts2/LiberationSans-Bold.ttf"
PW, PH = 1280, 628
K = 1.0


def X(px): return px / 100.0 - PW / 200.0
def Y(py): return PH / 200.0 - py / 100.0
def P(x, y): return (x * K, y * K)


# ------------------------------------------------------------------------------------------------ scene
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "CYCLES"
sc.cycles.device = "CPU"
sc.cycles.samples = SAMPLES
sc.cycles.use_adaptive_sampling = True
sc.cycles.use_denoising = True           # the official build has OpenImageDenoise
try:
    sc.cycles.denoiser = "OPENIMAGEDENOISE"
except Exception:
    sc.cycles.use_denoising = False
sc.view_settings.view_transform = "Standard"
sc.view_settings.look = "None"
sc.render.image_settings.file_format = "PNG"
sc.render.image_settings.color_mode = "RGBA"
SCALE = int(os.environ.get("SCALE", "2")); sc.render.resolution_percentage = 100 * SCALE   # rendered large, scaled down after: crisp edges

world = bpy.data.worlds.new("studio"); sc.world = world; world.use_nodes = True
wn = world.node_tree.nodes; bgn = wn["Background"]; bgn.inputs[1].default_value = 1.0
tc = wn.new("ShaderNodeTexCoord"); sep = wn.new("ShaderNodeSeparateXYZ"); ramp = wn.new("ShaderNodeValToRGB")
world.node_tree.links.new(tc.outputs["Generated"], sep.inputs[0]); world.node_tree.links.new(sep.outputs[2], ramp.inputs[0])
ramp.color_ramp.elements[0].color = (0.01, 0.01, 0.012, 1); ramp.color_ramp.elements[1].color = (0.12, 0.12, 0.13, 1)
world.node_tree.links.new(ramp.outputs[0], bgn.inputs[0])


def area_light(name, loc, rot, size, energy, color=(1, 1, 1)):
    d = bpy.data.lights.new(name, "AREA"); d.size = size; d.energy = energy; d.color = color
    o = bpy.data.objects.new(name, d); o.location = loc; o.rotation_euler = rot; sc.collection.objects.link(o); return o


# key: a softbox up and to the left; fill from the right; a broad light catching edges from the top
area_light("key", (-7.0, 6.0, 8.0), (math.radians(-38), math.radians(-40), 0), 7.0, 2600)
area_light("fill", (9.0, -2.0, 7.0), (math.radians(15), math.radians(48), 0), 8.0, 160, (0.92, 0.96, 1.0))
area_light("rim", (0.0, 9.0, 4.0), (math.radians(-65), 0, 0), 14.0, 300)


def softbox(loc, size, strength):
    me = bpy.data.meshes.new("softbox"); bm = bmesh.new(); bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=size / 2); bm.to_mesh(me); bm.free()
    o = bpy.data.objects.new("softbox", me); o.location = loc
    m = bpy.data.materials.new("sb"); m.use_nodes = True; nt = m.node_tree; nt.nodes.remove(nt.nodes["Principled BSDF"])
    em = nt.nodes.new("ShaderNodeEmission"); em.inputs[1].default_value = strength; nt.links.new(em.outputs[0], nt.nodes["Material Output"].inputs[0])
    o.data.materials.append(m); sc.collection.objects.link(o)
    o.visible_camera = False; o.visible_diffuse = False; o.visible_shadow = False   # reflections only
    o.rotation_euler = (Vector((0, 0, 0)) - o.location).to_track_quat("-Z", "Y").to_euler()
    return o


softbox((-7.0, 5.0, 5.0), 6.0, 5.0)      # off to the upper left: only surfaces tilted that way catch it (bevels, domes, edges)

cam_d = bpy.data.cameras.new("cam"); cam_d.type = "ORTHO"
cam = bpy.data.objects.new("cam", cam_d); cam.location = (0, 0, 20); sc.collection.objects.link(cam); sc.camera = cam


def set_view(cx_px, cy_px, w_px, h_px):
    sc.render.resolution_x, sc.render.resolution_y = int(w_px), int(h_px)
    cam_d.ortho_scale = max(w_px, h_px) / 100.0
    cam.location = (X(cx_px), Y(cy_px), 20)


# ------------------------------------------------------------------------------------------------ materials
def _inp(b, *names):
    for n in names:
        if n in b.inputs: return b.inputs[n]
    return None


def mat(name, base, rough, metal=0.0, spec=0.5, coat=0.0, emit=None, emit_s=0.0, noise_bump=0.0, noise_col=0.0, transmission=0.0, ior=1.45):
    m = bpy.data.materials.new(name); m.use_nodes = True
    nt = m.node_tree; b = nt.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*base, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    _inp(b, "Specular IOR Level", "Specular").default_value = spec
    _inp(b, "Coat Weight", "Clearcoat").default_value = coat
    if transmission:
        _inp(b, "Transmission Weight", "Transmission").default_value = transmission; b.inputs["IOR"].default_value = ior
    if emit:
        _inp(b, "Emission Color", "Emission").default_value = (*emit, 1)
        b.inputs["Emission Strength"].default_value = emit_s
    if noise_bump or noise_col:
        tx = nt.nodes.new("ShaderNodeTexNoise"); tx.inputs["Scale"].default_value = 900.0; tx.inputs["Detail"].default_value = 6
        if noise_bump:
            bump = nt.nodes.new("ShaderNodeBump"); bump.inputs["Strength"].default_value = noise_bump; bump.inputs["Distance"].default_value = 0.002
            nt.links.new(tx.outputs["Fac"], bump.inputs["Height"]); nt.links.new(bump.outputs["Normal"], b.inputs["Normal"])
        if noise_col:
            big = nt.nodes.new("ShaderNodeTexNoise"); big.inputs["Scale"].default_value = 3.0; big.inputs["Detail"].default_value = 3
            mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = "RGBA"; mix.inputs["Factor"].default_value = noise_col
            mix.inputs[6].default_value = (*base, 1); mix.inputs[7].default_value = tuple(min(1, c * 1.25) for c in base) + (1,)
            nt.links.new(big.outputs["Fac"], mix.inputs["Factor"]); nt.links.new(mix.outputs[2], b.inputs["Base Color"])
    return m


def worn_paint(base, name="paint", rough=0.48, wear=0.55):
    """Painted steel: grain, mottling, fine scratches, convex edges rubbed lighter, a little grime where it is occluded."""
    m = mat(name, base, rough, spec=0.4, noise_bump=0.3, noise_col=0.3)
    nt = m.node_tree; b = nt.nodes["Principled BSDF"]; L = nt.links.new
    col_in = b.inputs["Base Color"].links[0].from_socket if b.inputs["Base Color"].links else None
    tcn = nt.nodes.new("ShaderNodeTexCoord"); mp = nt.nodes.new("ShaderNodeMapping"); mp.inputs["Scale"].default_value = (1.0, 60.0, 1.0)
    mp.inputs["Rotation"].default_value = (0, 0, math.radians(12))
    sn = nt.nodes.new("ShaderNodeTexNoise"); sn.inputs["Scale"].default_value = 38.0; sn.inputs["Detail"].default_value = 2
    L(tcn.outputs["Object"], mp.inputs["Vector"]); L(mp.outputs["Vector"], sn.inputs["Vector"])
    sr = nt.nodes.new("ShaderNodeMapRange"); sr.inputs["From Min"].default_value = 0.70; sr.inputs["From Max"].default_value = 0.74
    L(sn.outputs["Fac"], sr.inputs["Value"])
    geo = nt.nodes.new("ShaderNodeNewGeometry"); er = nt.nodes.new("ShaderNodeMapRange")
    er.inputs["From Min"].default_value = 0.52; er.inputs["From Max"].default_value = 0.60; L(geo.outputs["Pointiness"], er.inputs["Value"])
    wr = nt.nodes.new("ShaderNodeMath"); wr.operation = "MAXIMUM"; L(sr.outputs["Result"], wr.inputs[0]); L(er.outputs["Result"], wr.inputs[1])
    wmul = nt.nodes.new("ShaderNodeMath"); wmul.operation = "MULTIPLY"; wmul.inputs[1].default_value = wear; L(wr.outputs[0], wmul.inputs[0])
    mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = "RGBA"; L(wmul.outputs[0], mix.inputs["Factor"])
    if col_in: L(col_in, mix.inputs[6])
    else: mix.inputs[6].default_value = (*base, 1)
    mix.inputs[7].default_value = tuple(min(1, c * 2.6 + 0.02) for c in base) + (1,)
    ao = nt.nodes.new("ShaderNodeAmbientOcclusion"); ao.inputs["Distance"].default_value = 0.25
    gm = nt.nodes.new("ShaderNodeMix"); gm.data_type = "RGBA"; gm.blend_type = "MULTIPLY"
    L(mix.outputs[2], gm.inputs[6])
    inv = nt.nodes.new("ShaderNodeMath"); inv.operation = "SUBTRACT"; inv.inputs[0].default_value = 1.0; L(ao.outputs["AO"], inv.inputs[1])
    gk = nt.nodes.new("ShaderNodeMath"); gk.operation = "MULTIPLY"; gk.inputs[1].default_value = 0.7; L(inv.outputs[0], gk.inputs[0])
    L(gk.outputs[0], gm.inputs["Factor"]); gm.inputs[7].default_value = (0.35, 0.33, 0.30, 1)
    L(gm.outputs[2], b.inputs["Base Color"])
    rr = nt.nodes.new("ShaderNodeMapRange"); rr.inputs["To Min"].default_value = rough; rr.inputs["To Max"].default_value = rough * 0.6; L(wr.outputs[0], rr.inputs["Value"])
    L(rr.outputs["Result"], b.inputs["Roughness"])
    return m


def bakelite(name, base=(0.008, 0.008, 0.009)):
    m = mat(name, base, 0.12, spec=0.6, coat=0.6)
    nt = m.node_tree; n = nt.nodes.new("ShaderNodeTexNoise"); n.inputs["Scale"].default_value = 220.0; n.inputs["Detail"].default_value = 8
    r = nt.nodes.new("ShaderNodeMapRange"); r.inputs["To Min"].default_value = 0.08; r.inputs["To Max"].default_value = 0.24
    nt.links.new(n.outputs["Fac"], r.inputs["Value"]); nt.links.new(r.outputs["Result"], nt.nodes["Principled BSDF"].inputs["Roughness"])
    return m


M_PAINT = None   # Jovian-6 makes its own panel finish
M_BAKELITE = bakelite("bakelite")
M_WHITE = mat("white", (0.80, 0.80, 0.78), 0.45)
M_INK = mat("ink", (0.82, 0.83, 0.80), 0.6)
M_CHROME = mat("chrome", (0.80, 0.80, 0.80), 0.10, metal=1.0)
M_NICKEL = mat("nickel", (0.70, 0.69, 0.66), 0.25, metal=1.0)
M_DARK = mat("dark", (0.004, 0.004, 0.004), 0.8)
M_JEWEL = mat("jewel", (0.5, 0.01, 0.01), 0.05, spec=0.8, emit=(0.9, 0.02, 0.01), emit_s=1.2)


def link(o, m=None):
    sc.collection.objects.link(o)
    if m is not None:
        o.data.materials.append(m)
    return o


def smooth(o, angle=40):
    for p in o.data.polygons: p.use_smooth = True
    try:
        o.data.use_auto_smooth = True; o.data.auto_smooth_angle = math.radians(angle)
    except Exception:
        pass
    try:
        o.modifiers.new("ws", "WEIGHTED_NORMAL")
    except Exception:
        pass


def bevel(o, w, seg=3):
    b = o.modifiers.new("bevel", "BEVEL"); b.width = w; b.segments = seg; b.limit_method = "ANGLE"; return b


def mesh_obj(name, bm, m, parent=None):
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free()
    o = bpy.data.objects.new(name, me); link(o, m)
    if parent is not None: o.parent = parent
    return o


def cylinder(name, r, h, z0=0.0, m=None, segs=96, r_top=None, parent=None):
    bm = bmesh.new(); bmesh.ops.create_cone(bm, cap_ends=True, segments=segs, radius1=r, radius2=r if r_top is None else r_top, depth=h)
    bmesh.ops.translate(bm, verts=bm.verts, vec=(0, 0, z0 + h / 2))
    return mesh_obj(name, bm, m, parent)


def box(name, sx, sy, sz, loc, m=None, parent=None):
    bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1.0); o = mesh_obj(name, bm, m, parent); o.scale = (sx, sy, sz); o.location = loc; return o


# ------------------------------------------------------------------------------------------------ the plate and its print
def panel(paint=None, slots=None, slot_size=(0.40, 0.18)):
    """The 3U plate (PW x PH px), bevelled, with stadium rack slots cut through: slots = [(x_px, y_px)], slot_size in units (w, h)."""
    paint = paint or M_PAINT
    o = box("panel", PW / 100.0, PH / 100.0, 0.08, (0, 0, -0.04), paint); bevel(o, 0.04, 4)
    for (x, y) in (slots if slots is not None else [(xx, yy * K) for yy in (155, 395) for xx in (14, PW - 14)]):
        c = bpy.data.objects.new("slot", bpy.data.meshes.new("slot")); bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0); bm.to_mesh(c.data); bm.free()
        c.scale = (slot_size[0], slot_size[1], 0.5); c.location = (X(x), Y(y), 0); sc.collection.objects.link(c)
        bv = bevel(c, slot_size[1] / 2 - 0.001, 8); bv.limit_method = "NONE"; bv.affect = "EDGES"
        bo = o.modifiers.new("cut", "BOOLEAN"); bo.operation = "DIFFERENCE"; bo.object = c
        c.hide_render = True
    rail = bpy.data.objects.new("rail", bpy.data.meshes.new("rail")); bm = bmesh.new(); bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=12)
    bm.to_mesh(rail.data); bm.free(); rail.location = (0, 0, -0.6); link(rail, M_DARK)
    return o


def text(s, x_px, y_px, size_px, m=None, track=0.06, font=None, align="CENTER", rot=0.0):
    """A printed legend centred (or aligned) at (x_px, y_px); size_px = the drawn pages' legend size."""
    m = m or M_INK
    cu = bpy.data.curves.new("t", "FONT"); cu.body = s; cu.font = bpy.data.fonts.load(font or FONT, check_existing=True)
    cu.size = size_px / 100.0 * 1.38; cu.align_x = align; cu.align_y = "CENTER"; cu.space_character = 1.0 + track
    cu.extrude = 0.0004
    o = bpy.data.objects.new("t", cu); o.location = (X(x_px), Y(y_px), 0.0006); o.rotation_euler = (0, 0, math.radians(rot)); link(o, m); return o


def line(x0, y0, x1, y1, w_px=1.6, m=None, z=0.0005):
    """A printed line from (x0, y0) to (x1, y1) px."""
    m = m or M_INK
    L = math.hypot(x1 - x0, y1 - y0) / 100.0
    o = box("ln", L + w_px / 100.0, w_px / 100.0, 0.0008, (X((x0 + x1) / 2), Y((y0 + y1) / 2), z), m)
    o.rotation_euler = (0, 0, -math.atan2(y1 - y0, x1 - x0)); return o


def dot(x, y, r_px, m=None):
    o = cylinder("dot", r_px / 100.0, 0.0008, 0.0002, m or M_INK, segs=24); o.location = (X(x), Y(y), 0); return o


def dial(x, y, r_px, labels, size, a0=-140, a1=140, font=None, m=None):
    n = len(labels)
    for i, lab in enumerate(labels):
        a = math.radians(a0 + (a1 - a0) * i / (n - 1))
        if lab != "": text(lab, x + r_px * math.sin(a), y - r_px * math.cos(a), size, m=m, track=0, font=font)


# ------------------------------------------------------------------------------------------------ generic parts
def screw(x_px, y_px, r_px, ang=None, kind="slot"):
    R = r_px / 100.0
    bm = bmesh.new(); bmesh.ops.create_uvsphere(bm, u_segments=48, v_segments=16, radius=R)
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if v.co.z < 0], context="VERTS")
    o = mesh_obj("screw", bm, M_NICKEL); o.scale = (1, 1, 0.35); o.location = (X(x_px), Y(y_px), 0); smooth(o)
    ang = (x_px * 37 + y_px * 11) % 180 if ang is None else ang
    for k, a in enumerate((ang, ang + 90) if kind == "phillips" else (ang,)):
        c = bpy.data.objects.new("slotcut", bpy.data.meshes.new("sc")); bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1.0); bm.to_mesh(c.data); bm.free()
        c.scale = (R * (1.5 if kind == "phillips" else 2.2), R * 0.22, 0.2); c.location = (X(x_px), Y(y_px), R * 0.35); c.rotation_euler = (0, 0, math.radians(a))
        sc.collection.objects.link(c); c.hide_render = True
        b = o.modifiers.new("cut%d" % k, "BOOLEAN"); b.operation = "DIFFERENCE"; b.object = c
    return o


def rack_screw(x_px, y_px, slot_h_px):
    """A rack screw in an ear's slot, as on real gear: a cup washer and a pan head wider than the slot is tall (only the slot's ends show)."""
    r = slot_h_px * 0.85
    w = cylinder("washer", r * 1.18 / 100.0, 0.012, 0, M_NICKEL, 64); w.location = (X(x_px), Y(y_px), 0); smooth(w); bevel(w, 0.004, 2)
    s = screw(x_px, y_px, r, kind="phillips"); s.location.z = 0.012
    return s


def jewel(x_px, y_px, s=1.0, mlens=None):
    bz = cylinder("bezel", 0.30 * s, 0.08 * s, 0, M_CHROME, 64, 0.26 * s); bz.location = (X(x_px), Y(y_px), 0); smooth(bz); bevel(bz, 0.02 * s, 3)
    bm = bmesh.new(); bmesh.ops.create_icosphere(bm, subdivisions=1, radius=0.20 * s)   # a faceted lens
    ln = mesh_obj("lens", bm, mlens or M_JEWEL); ln.location = (X(x_px), Y(y_px), 0.10 * s); ln.scale = (1, 1, 0.7)
    return bz


def jack(x_px, y_px, r_px=20):
    """A 1/4-inch jack: a knurled nut, a threaded collar, the dark hole."""
    R = r_px / 100.0; n = 96
    bm = bmesh.new(); bot, top = [], []
    for i in range(n):
        t = 2 * math.pi * i / n; f = 1.0 - 0.04 * (i % 2)
        bot.append(bm.verts.new((R * f * math.sin(t), R * f * math.cos(t), 0))); top.append(bm.verts.new((R * f * math.sin(t), R * f * math.cos(t), R * 0.25)))
    bm.faces.new(list(reversed(bot))); bm.faces.new(top)
    for i in range(n):
        j = (i + 1) % n; bm.faces.new((bot[i], bot[j], top[j], top[i]))
    nut = mesh_obj("jacknut", bm, M_CHROME); nut.location = (X(x_px), Y(y_px), 0); bevel(nut, R * 0.03, 2)
    col = cylinder("collar", R * 0.66, R * 0.22, R * 0.25, M_NICKEL, 64, parent=nut); smooth(col); bevel(col, R * 0.03, 2)
    hole = cylinder("hole", R * 0.36, 0.002, R * 0.47, M_DARK, 48, parent=nut)
    return nut


def bar_knob(name, r):
    """A frequency selector, after the photos: a tapered black pointer (wide at the back, narrow at the tip) on a round boss, a thin white
    stripe along the tip. Points up at angle 0."""
    R = r / 100.0
    bm = bmesh.new(); bmesh.ops.create_cone(bm, cap_ends=True, segments=96, radius1=R * 0.58, radius2=R * 0.55, depth=R * 0.26)
    bmesh.ops.translate(bm, verts=bm.verts, vec=(0, 0, R * 0.13)); me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free()
    boss = bpy.data.objects.new(name, me); link(boss, M_BAKELITE); smooth(boss); bevel(boss, R * 0.05, 4)
    # the pointer: a tapered slab, its outline from the back (wide, rounded) to the tip (narrow)
    bm = bmesh.new(); h0, h1 = R * 0.22, R * 0.66
    pts = [(-R * 0.30, -R * 0.62)] + [(R * 0.30 * math.cos(math.pi + math.pi * i / 23), -R * 0.62 + R * 0.22 * math.sin(math.pi + math.pi * i / 23)) for i in range(24)] + [(R * 0.30, -R * 0.62), (R * 0.12, R * 1.08), (-R * 0.12, R * 1.08)]
    vb = [bm.verts.new((x, y, h0)) for x, y in pts]; vt = [bm.verts.new((x * 0.86, y * 0.97, h1)) for x, y in pts]
    bm.faces.new(list(reversed(vb))); bm.faces.new(vt)
    m = len(pts)
    for i in range(m):
        j = (i + 1) % m; bm.faces.new((vb[i], vb[j], vt[j], vt[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name + "bar"); bm.to_mesh(me); bm.free()
    bar = bpy.data.objects.new(name + "bar", me); link(bar, M_BAKELITE); smooth(bar); bevel(bar, R * 0.10, 5); bar.parent = boss
    bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1.0); me = bpy.data.meshes.new(name + "tip"); bm.to_mesh(me); bm.free()
    tip = bpy.data.objects.new(name + "tip", me); tip.scale = (R * 0.055, R * 0.46, 0.008); tip.location = (0, R * 0.74, h1 + 0.003); link(tip, M_WHITE); tip.parent = boss
    return boss


# ------------------------------------------------------------------------------------------------ the strip's finishes and windows
def brushed(base=(0.035, 0.035, 0.038)):
    """Black anodised aluminium, brushed along x: anisotropic gloss, fine streaks."""
    m = mat("brushed", base, 0.34, metal=0.85, spec=0.5)
    nt = m.node_tree; b = nt.nodes["Principled BSDF"]; L = nt.links.new
    an = _inp(b, "Anisotropic")
    if an: an.default_value = 0.7
    tcn = nt.nodes.new("ShaderNodeTexCoord"); mp = nt.nodes.new("ShaderNodeMapping"); mp.inputs["Scale"].default_value = (2.0, 900.0, 1.0)
    n = nt.nodes.new("ShaderNodeTexNoise"); n.inputs["Scale"].default_value = 6.0; n.inputs["Detail"].default_value = 4
    L(tcn.outputs["Object"], mp.inputs["Vector"]); L(mp.outputs["Vector"], n.inputs["Vector"])
    bump = nt.nodes.new("ShaderNodeBump"); bump.inputs["Strength"].default_value = 0.25; bump.inputs["Distance"].default_value = 0.002
    L(n.outputs["Fac"], bump.inputs["Height"]); L(bump.outputs["Normal"], b.inputs["Normal"])
    r = nt.nodes.new("ShaderNodeMapRange"); r.inputs["To Min"].default_value = 0.28; r.inputs["To Max"].default_value = 0.42
    L(n.outputs["Fac"], r.inputs["Value"]); L(r.outputs["Result"], b.inputs["Roughness"])
    return m


M_BEZEL = mat("bezel", (0.015, 0.015, 0.017), 0.35, spec=0.5)
M_GLASS = mat("darkglass", (0.006, 0.005, 0.004), 0.04, spec=0.8, coat=1.0)
M_LCD = mat("lcd", (0.002, 0.012, 0.007), 0.05, spec=0.8, coat=1.0)


def face_material(path):
    m = bpy.data.materials.new("face"); m.use_nodes = True; nt = m.node_tree; b = nt.nodes["Principled BSDF"]
    tx = nt.nodes.new("ShaderNodeTexImage"); tx.image = bpy.data.images.load(path); tx.interpolation = "Cubic"
    nt.links.new(tx.outputs["Color"], b.inputs["Base Color"]); b.inputs["Roughness"].default_value = 0.7
    nt.links.new(tx.outputs["Color"], _inp(b, "Emission Color", "Emission")); b.inputs["Emission Strength"].default_value = 0.55   # backlit card
    return m


def window(x, y, w, h, frame, m_in, depth=0.06, r=0.04):
    """A recessed window: a bevelled frame (frame px wide) round a glass / card at the bottom of the recess."""
    o = box("frame", (w + 2 * frame) / 100.0, (h + 2 * frame) / 100.0, depth, (X(x + w / 2), Y(y + h / 2), depth / 2), M_BEZEL); bevel(o, r, 4)
    c = bpy.data.objects.new("cut", bpy.data.meshes.new("cut")); bm = bmesh.new(); bmesh.ops.create_cube(bm, size=1.0); bm.to_mesh(c.data); bm.free()
    c.scale = (w / 100.0, h / 100.0, depth * 3); c.location = (X(x + w / 2), Y(y + h / 2), 0); sc.collection.objects.link(c); c.hide_render = True
    bo = o.modifiers.new("cut", "BOOLEAN"); bo.operation = "DIFFERENCE"; bo.object = c
    bm = bmesh.new(); bm.loops.layers.uv.new("UVMap")   # calc_uvs only fills an existing UV layer
    bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=0.5, calc_uvs=True)   # a plane with UVs (the card's picture maps onto it)
    inner = mesh_obj("in", bm, m_in); inner.scale = (w / 100.0, h / 100.0, 1); inner.location = (X(x + w / 2), Y(y + h / 2), 0.004)
    return inner


# ------------------------------------------------------------------------------------------------ the runner
def catcher(paint=None):
    pl = bpy.data.objects.new("catch", bpy.data.meshes.new("catch")); bm = bmesh.new(); bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=4); bm.to_mesh(pl.data); bm.free()
    link(pl, paint or M_PAINT); pl.is_shadow_catcher = True; return pl


def run(name, build, jobs, look=None, paint=None):
    """full / bg: the panel (build(with_parts)) as <name>_full.png / <name>_bg.png; parts: each job (part, make(), frame px, values, pose(o, v)) as
    <part>_NN.png over a shadow catcher; look: a close-up (look() builds it, returns (centre x units, width units))."""
    if MODE in ("full", "bg"):
        build(with_parts=(MODE == "full"))
        set_view(PW / 2, PH / 2, PW, PH); sc.render.film_transparent = False
        sc.render.filepath = os.path.join(OUT, "%s_%s.png" % (name, MODE)); bpy.ops.render.render(write_still=True)
    elif MODE == "parts":
        catcher(paint); sc.render.film_transparent = True
        try: sc.cycles.film_transparent_glass = True     # clear parts (perspex skirts) let the panel show through
        except Exception: pass
        only = argv[3:] if len(argv) > 3 else None
        for part, make, size, vals, pose in jobs:
            if only and part not in only: continue
            before = set(bpy.data.objects); o = make(); o.location = (0, 0, 0)
            cam_d.ortho_scale = size / 100.0; cam.location = (0, 0, 20); sc.render.resolution_x = sc.render.resolution_y = size
            for i, v in enumerate(vals):
                pose(o, v); sc.render.filepath = os.path.join(OUT, "%s_%02d.png" % (part, i)); bpy.ops.render.render(write_still=True)
            for ob in set(bpy.data.objects) - before: bpy.data.objects.remove(ob, do_unlink=True)
    elif MODE == "look" and look:
        cx, w = look(); cam_d.ortho_scale = w; cam.location = (cx, 0, 20); sc.render.resolution_x, sc.render.resolution_y = int(w * 200), int(w * 100)
        sc.render.filepath = os.path.join(OUT, "%s_look.png" % name); bpy.ops.render.render(write_still=True)
    print("done", name, MODE)


def turn(o, a): o.rotation_euler = (0, 0, -math.radians(a))
def knob_angles(a0=-140, a1=140, n=33): return [a0 + (a1 - a0) * i / (n - 1) for i in range(n)]
