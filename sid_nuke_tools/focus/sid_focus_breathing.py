# Sid Focus Breathing for Nuke -- makes an element swell and go soft the way a plate does on a rack focus (Task 12).
# 12-1 is the breathing bulge, 12-2 the defocus.
#
# Bulge: a local bulge around a pivot. Each output pixel reads the source at a point pulled toward the pivot, so the
# middle of the bulge is magnified most and the effect fades to nothing at the bulge radius. Straight edges bow outward,
# rims and floor lines curve, everything outside the radius is untouched. One Focus value (0 = rest, 1 = fully racked,
# keyframed along the rack) drives it, and every value is an ordinary knob, so every value can be animated.
#
# Defocus: one Convolve2 with a generated bokeh kernel (Disc, Polygon blades, Anamorphic Oval, or a Custom image input).
# The blur radius follows Focus (Blur Drive = Focus) or the element and focus distances (Blur Drive = Distance). With a
# Depth input and Use Depth Input on, the radius follows the depth per pixel: the source is blurred at four radii and the
# five results (sharp + four blurs) are blended per pixel by the depth.
#
# The warp map is written by one Expression node and applied by one STMap. The whole graph is built by ONE nuke.tcl()
# call; Python only reads and writes the Group's own knobs. A helper NoOp, fbGeo, evaluates the pivot, radius, radii and
# kernel sizes once; every node reads fbGeo.<knob>. TCL {{ }} expressions have no spaces. Reference maths (the same
# formulas as the TCL expressions, used by the tests): focus_ease, bulge_source, coc, blur_radius, kernel_size,
# round_coverage, polygon_coverage, level_weights.
#
# Install (menu.py):
#     import sid_focus_breathing
#     sid_focus_breathing.install_menu()
#
# Strict ASCII.

import math

import nuke

GEO = "fbGeo"
FILTERS = ["Impulse", "Bilinear", "Cubic", "Keys", "Simon", "Rifman", "Mitchell", "Parzen", "Notch", "Lanczos4",
           "Lanczos6", "Sinc4"]                    # the order of Nuke's STMap filter menu
VIEWS = ["Result", "Bulge Map", "Overlay"]
DRIVES = ["Focus", "Distance"]
SHAPES = ["Disc", "Polygon", "Anamorphic Oval", "Custom Image"]
DEFAULTS = {"focus": 0.0, "focusCurve": 1.0, "radius": 300.0, "bulgeW": 0.3, "bulgeH": 0.15, "mix": 1.0,
            "blurSize": 20.0, "blades": 6.0, "bladeRot": 0.0, "ovalStretch": 2.0, "focusDist": 10.0, "elemDist": 20.0,
            "gridSpacing": 50.0, "overlayMix": 1.0}
MAX_RADIUS = 400.0                                  # the largest blur radius (px) the kernels are built for
LEVELS = 4                                          # blur levels besides the sharp one, for the Depth input
KDX = "(x-floor(width/2))"                          # kernel centre pixel = Convolve2's origin (see sid_flare_elements)
KDY = "(y-floor(height/2))"
CENTRE_FLOOR = "((%s)*(%s)+(%s)*(%s)<1?0.000001:0)" % (KDX, KDX, KDY, KDY)   # keeps every kernel sum above 0
PI = "3.14159265358979"


# -- Reference maths (plain Python; the TCL below evaluates the same formulas) -----------------------------

def focus_ease(focus, curve):
    """Focus clamped to 0..1, then raised to Curve (1 = linear)."""
    return max(0.0, min(1.0, focus)) ** curve


def bulge_source(px, py, cx, cy, radius, amount_w, amount_h, focus=1.0):
    """The point the source is read at for the output pixel (px, py): pulled toward the pivot by 1 + A f w, where
    w = (1 - d^2 / R^2)^2 inside the radius and 0 outside it. Focus 0 or any pixel outside the radius reads itself."""
    dx, dy = px - cx, py - cy
    t = max(0.0, 1.0 - (dx * dx + dy * dy) / (radius * radius))
    w = t * t
    return (cx + dx / (1.0 + amount_w * focus * w), cy + dy / (1.0 + amount_h * focus * w))


def coc(focus_dist, elem_dist):
    """Circle of confusion as a fraction of the Blur Size: |1 - focus distance / element distance| (0 when the element
    is at the focus distance, towards 1 as it goes far away)."""
    return abs(1.0 - focus_dist / max(0.0001, elem_dist))


def blur_radius(drive, f, size, focus_dist, elem_dist):
    """The defocus radius in px. Drive 0 (Focus): Blur Size times the eased Focus. Drive 1 (Distance): Blur Size times
    the circle of confusion of the manual element distance."""
    value = size * (f if drive == 0 else coc(focus_dist, elem_dist))
    return min(MAX_RADIUS, max(0.0, value))


def kernel_size(radius, stretch=1.0):
    """The (width, height) of the kernel image for a blur radius: odd, so the kernel has one centre pixel."""
    return (2 * int(math.ceil(max(1.0, radius))) + 1, 2 * int(math.ceil(max(1.0, radius * stretch))) + 1)


def round_coverage(dx, dy, radius, stretch=1.0):
    """Kernel value (0..1) of a Disc (stretch 1) or an Anamorphic Oval (taller than wide by stretch) at offset (dx, dy)."""
    return max(0.0, min(1.0, radius - math.hypot(dx, dy / stretch) + 0.5))


def polygon_coverage(dx, dy, radius, blades, rotation_deg):
    """Kernel value (0..1) of a regular polygon aperture with the given circumradius at offset (dx, dy)."""
    n = max(3, int(math.floor(blades + 0.5)))
    rr = math.hypot(dx, dy)
    ph = math.atan2(dy, dx) - math.radians(rotation_deg) + math.pi / n
    sg = 2.0 * math.pi / n
    cp = math.cos(ph - sg * math.floor(ph / sg) - math.pi / n)
    return max(0.0, min(1.0, radius * math.cos(math.pi / n) - rr * cp + 0.5))


def level_weights(t):
    """The weights of the sharp image and the four blur levels for a pixel whose blur is t (0..1) of the maximum."""
    t = max(0.0, min(1.0, t))
    return [max(0.0, 1.0 - abs(t * LEVELS - k)) for k in range(LEVELS + 1)]


# -- TCL ---------------------------------------------------------------------------------------------------

def _g(name):
    return "%s.%s" % (GEO, name)


def _level_names():
    return ["A"] + [str(k) for k in range(1, LEVELS + 1)]


def geo_tcl():
    """The fbGeo NoOp: pivot, radius, eased Focus, the effective bulge amounts, the blur radii and kernel sizes."""
    knobs = [
        ("cx", "parent.pivot.x"),
        ("cy", "parent.pivot.y"),
        ("rad", "max(1,parent.radius)"),
        ("f", "pow(max(0,min(1,parent.focus)),parent.focusCurve)"),
        ("ax", "parent.bulgeEnable*parent.bulgeW*%s" % _g("f")),
        ("ay", "parent.bulgeEnable*parent.bulgeH*%s" % _g("f")),
        ("mapOff", "(abs(%s)+abs(%s))<0.000000001" % (_g("ax"), _g("ay"))),
        # the overlay: bulge amounts it draws (full strength, or the current Focus), the rack graph's box, the playhead
        ("oax", "parent.bulgeEnable*parent.bulgeW*(parent.ovFull?1:%s)" % _g("f")),
        ("oay", "parent.bulgeEnable*parent.bulgeH*(parent.ovFull?1:%s)" % _g("f")),
        ("gbw", "min(400,max(80,Source.width*0.3))"),
        ("gbh", "%s*0.45" % _g("gbw")),
        ("gx0", "20"),
        ("gy0", "20"),
        ("fst", "root.first_frame"),
        ("lst", "max(root.first_frame+1,root.last_frame)"),
        ("cu", "(frame-root.first_frame)/(%s-%s)" % (_g("lst"), _g("fst"))),
        ("shp", "parent.bokehShape==1?1:(parent.bokehShape==3?2:0)"),
        ("ovs", "parent.bokehShape==2?max(1,parent.ovalStretch):1"),
        ("nb", "max(3,floor(parent.blades+0.5))"),
        ("useDepth", "parent.defocusEnable*parent.depthUse*(parent.blurDrive==1)"),
        ("ra", "min(%g,max(0,parent.defocusEnable*parent.blurSize*(parent.blurDrive==0?%s:abs(1-parent.focusDist/max(0.0001,parent.elemDist)))))"
         % (MAX_RADIUS, _g("f"))),
    ]
    for k in range(1, LEVELS + 1):
        knobs.append(("r%d" % k, "min(%g,max(0,parent.blurSize*%d/%d))" % (MAX_RADIUS, k, LEVELS)))
    for lv in _level_names():
        r = _g("r" + lv.lower() if lv == "A" else "r" + lv)
        knobs.append(("kw" + lv, "2*ceil(max(1,%s))+1" % r))
        knobs.append(("kh" + lv, "2*ceil(max(1,%s*%s))+1" % (r, _g("ovs"))))
    knobs.append(("offA", "%s<0.25||%s" % (_g("ra"), _g("useDepth"))))
    knobs.append(("offL", "!%s" % _g("useDepth")))
    lines = ["push $src", "NoOp {", " name %s" % GEO, " addUserKnob {20 User}"]
    for name, expr in knobs:
        lines.append(" addUserKnob {7 %s}" % name)
        lines.append(" %s {{%s}}" % (name, expr))
    lines.append("}")
    return "\n".join(lines)


def _dxdy():
    return (" temp_name0 dx\n temp_expr0 {x+0.5-%(cx)s}\n"
            " temp_name1 dy\n temp_expr1 {y+0.5-%(cy)s}\n"
            " temp_name2 wt\n temp_expr2 {pow(max(0,1-(dx*dx+dy*dy)/(%(rad)s*%(rad)s)),2)}\n"
            % {"cx": _g("cx"), "cy": _g("cy"), "rad": _g("rad")})


def _overlay_tcl():
    """Two drawing images for the Overlay view, left in $ovA / $ovB (premultiplied, over the result): A is a grid warped by
    the bulge (shows its width and height), the radius ring and the pivot cross; B is the rack graph (the Focus curve over
    the frame range, raw in grey and eased in yellow, with the current frame in cyan)."""
    cx, cy, rad = _g("cx"), _g("cy"), _g("rad")
    gs = "max(4,parent.gridSpacing)"
    su = "(%s+dx/(1+%s*wt))" % (cx, _g("oax"))
    sv = "(%s+dy/(1+%s*wt))" % (cy, _g("oay"))
    grid = ("clamp(1.25-min(abs((%(su)s/%(gs)s)-floor(%(su)s/%(gs)s+0.5))*%(gs)s,"
            "abs((%(sv)s/%(gs)s)-floor(%(sv)s/%(gs)s+0.5))*%(gs)s),0,1)*0.7*parent.ovGrid" % {"su": su, "sv": sv, "gs": gs})
    ring = "clamp(1.5-abs(hypot(dx,dy)-%s),0,1)*parent.ovRadius" % rad
    cross = "(clamp(1.5-abs(dx),0,1)*(abs(dy)<24)+clamp(1.5-abs(dy),0,1)*(abs(dx)<24))*parent.ovRadius"
    hl = "max(%s,%s)" % (ring, cross)
    a = ("""
push $src
Expression {
 temp_name0 dx
 temp_expr0 {x+0.5-%(cx)s}
 temp_name1 dy
 temp_expr1 {y+0.5-%(cy)s}
 temp_name2 wt
 temp_expr2 {pow(max(0,1-(dx*dx+dy*dy)/(%(rad)s*%(rad)s)),2)}
 temp_name3 gl
 temp_expr3 {%(grid)s}
 expr0 {max(gl,%(hl)s)*(%(hl)s>gl?1:0.15)}
 expr1 {max(gl,%(hl)s)*(%(hl)s>gl?0.85:0.9)}
 expr2 {max(gl,%(hl)s)*(%(hl)s>gl?0.1:0.95)}
 expr3 {max(gl,%(hl)s)}
 name fbOvA
}
set ovA [stack 0]
""" % {"cx": cx, "cy": cy, "rad": rad, "grid": grid, "hl": hl})
    x0, y0, gw, gh, cu = _g("gx0"), _g("gy0"), _g("gbw"), _g("gbh"), _g("cu")
    xin = "(u>=0&&u<=1)"
    yin = "(y+0.5>=%s&&y+0.5<=%s+%s)" % (y0, y0, gh)
    line_e = "clamp(1.8-abs(y+0.5-(%s+fe*%s)),0,1)*%s" % (y0, gh, xin)
    line_r = "clamp(1.4-abs(y+0.5-(%s+fr*%s)),0,1)*%s*0.5" % (y0, gh, xin)
    border = ("((abs(x+0.5-%(x0)s)<1||abs(x+0.5-%(x0)s-%(gw)s)<1)&&%(yin)s||(abs(y+0.5-%(y0)s)<1||abs(y+0.5-%(y0)s-%(gh)s)<1)&&%(xin)s)*0.6"
              % {"x0": x0, "y0": y0, "gw": gw, "gh": gh, "yin": yin, "xin": xin})
    marker = "clamp(1.4-abs(x+0.5-(%s+%s*%s)),0,1)*%s" % (x0, cu, gw, yin)
    box = "(%s&&%s)*0.55" % (xin, yin)
    on = "parent.ovGraph"
    b = ("""
push $src
Expression {
 temp_name0 u
 temp_expr0 {(x+0.5-%(x0)s)/%(gw)s}
 temp_name1 tf
 temp_expr1 {%(fst)s+u*(%(lst)s-%(fst)s)}
 temp_name2 fr
 temp_expr2 {clamp(parent.focus(tf),0,1)}
 temp_name3 fe
 temp_expr3 {pow(fr,parent.focusCurve)}
 expr0 {clamp(%(le)s+%(lr)s+%(bd)s+%(mk)s*0.3,0,1)*%(on)s}
 expr1 {clamp(%(le)s*0.85+%(lr)s+%(bd)s+%(mk)s,0,1)*%(on)s}
 expr2 {clamp(%(le)s*0.2+%(lr)s+%(bd)s+%(mk)s,0,1)*%(on)s}
 expr3 {max(%(box)s,max(%(le)s,max(%(lr)s,max(%(bd)s,%(mk)s))))*%(on)s}
 name fbOvB
}
set ovB [stack 0]
""" % {"x0": x0, "gw": gw, "fst": _g("fst"), "lst": _g("lst"), "le": line_e, "lr": line_r, "bd": border, "mk": marker,
       "box": box, "on": on})
    return a + b


def _kernel_tcl(lv):
    """The bokeh kernel of blur level `lv` ("A" = the single blur, "1".."4" = the depth levels), left in $kernel<lv>:
    Disc / Anamorphic Oval, Polygon and Custom Image kernels, one of them picked by Switch."""
    r = _g("ra" if lv == "A" else "r" + lv)
    size = ("box_width {{%s}}\n box_height {{%s}}" % (_g("kw" + lv), _g("kh" + lv)))
    zero = " expr0 0\n expr1 0\n expr2 0\n"
    return """
push $src
Reformat {
 type "to box"
 %(size)s
 box_fixed true
 resize distort
 name fbKB%(lv)s
}
Expression {
%(zero)s expr3 {clamp(%(r)s-hypot(%(dx)s,%(dy)s/%(ovs)s)+0.5,0,1)+%(cf)s}
 name fbKRound%(lv)s
}
set kRound%(lv)s [stack 0]
push $src
Reformat {
 type "to box"
 %(size)s
 box_fixed true
 resize distort
 name fbKBP%(lv)s
}
Expression {
 temp_name0 rr
 temp_expr0 {hypot(%(dx)s,%(dy)s)}
 temp_name1 ph
 temp_expr1 {atan2(%(dy)s,%(dx)s)-parent.bladeRot*0.0174532925+%(pi)s/%(nb)s}
 temp_name2 sg
 temp_expr2 {2*%(pi)s/%(nb)s}
 temp_name3 cp
 temp_expr3 {cos(ph-sg*floor(ph/sg)-%(pi)s/%(nb)s)}
%(zero)s expr3 {clamp(%(r)s*cos(%(pi)s/%(nb)s)-rr*cp+0.5,0,1)+%(cf)s}
 name fbKPoly%(lv)s
}
set kPoly%(lv)s [stack 0]
push $bokeh
Reformat {
 type "to box"
 %(size)s
 box_fixed true
 resize distort
 name fbKBC%(lv)s
}
Expression {
%(zero)s expr3 {max(0,0.2126*r+0.7152*g+0.0722*b)+%(cf)s}
 name fbKCust%(lv)s
}
set kCust%(lv)s [stack 0]
push $kCust%(lv)s
push $kPoly%(lv)s
push $kRound%(lv)s
Switch {
 inputs 3
 which {{%(shp)s}}
 name fbKSw%(lv)s
}
set kernel%(lv)s [stack 0]
""" % {"lv": lv, "size": size, "zero": zero, "r": r, "dx": KDX, "dy": KDY, "ovs": _g("ovs"), "cf": CENTRE_FLOOR,
       "pi": PI, "nb": _g("nb"), "shp": _g("shp")}


def _defocus_tcl():
    """Bulged image -> single blur, or (with a Depth input) the layered blur -> $defocused."""
    parts = ["set bulged [stack 0]"]
    for lv in _level_names():
        parts.append(_kernel_tcl(lv))
    parts.append("""
push $kernelA
push $bulged
Convolve2 {
 inputs 2
 channels rgba
 filter_channel rgba.alpha
 normalize true
 disable {{%s}}
 name fbCvA
}
set single [stack 0]
""" % _g("offA"))
    for k in range(1, LEVELS + 1):
        parts.append("""
push $kernel%(k)d
push $bulged
Convolve2 {
 inputs 2
 channels rgba
 filter_channel rgba.alpha
 normalize true
 disable {{%(off)s}}
 name fbCv%(k)d
}
set level%(k)d [stack 0]
""" % {"k": k, "off": _g("offL")})
    parts.append("set level0 $bulged")
    for k in range(LEVELS + 1):
        parts.append("""
push $depth
Expression {
 temp_name0 iz
 temp_expr0 {parent.depthInverse?r:1/max(0.000001,r)}
 temp_name1 tt
 temp_expr1 {clamp(abs(1-parent.focusDist*iz),0,1)}
 expr0 {max(0,1-abs(tt*%(n)d-%(k)d))}
 expr1 {max(0,1-abs(tt*%(n)d-%(k)d))}
 expr2 {max(0,1-abs(tt*%(n)d-%(k)d))}
 expr3 {max(0,1-abs(tt*%(n)d-%(k)d))}
 disable {{%(off)s}}
 name fbW%(k)d
}
push $level%(k)d
Merge2 {
 inputs 2
 operation multiply
 disable {{%(off)s}}
 name fbM%(k)d
}
set weighted%(k)d [stack 0]
""" % {"k": k, "n": LEVELS, "off": _g("offL")})
    # fbM<k>: B = the blur level (input 0, pushed last), A = its weight image (input 1)
    parts.append("set sum $weighted0")
    for k in range(1, LEVELS + 1):
        parts.append("push $weighted%d\npush $sum\nMerge2 {\n inputs 2\n operation plus\n disable {{%s}}\n name fbP%d\n}\nset sum [stack 0]"
                     % (k, _g("offL"), k))
    parts.append("push $sum\npush $single\nSwitch {\n inputs 2\n which {{%s}}\n name fbDefocusPick\n}\nset defocused [stack 0]"
                 % _g("useDepth"))
    return "\n".join(parts)


def build_tcl():
    """Source -> bulge map -> STMap -> defocus -> output view -> Mask / Mix."""
    parts = ["""
Input { inputs 0 name Source xpos 0 ypos 0 }
set src [stack 0]
Input { inputs 0 name Mask number 1 xpos 400 ypos 0 }
set in_mask [stack 0]
Input { inputs 0 name Bokeh number 2 xpos 500 ypos 0 }
set bokeh [stack 0]
Input { inputs 0 name Depth number 3 xpos 600 ypos 0 }
set depth [stack 0]
""", geo_tcl()]
    parts.append("""
push $src
Expression {
%(temps)s expr0 {(%(cx)s+dx/(1+%(ax)s*wt))/width}
 expr1 {(%(cy)s+dy/(1+%(ay)s*wt))/height}
 expr2 0
 expr3 0
 name fbMap
}
set map [stack 0]
push $map
push $src
STMap {
 inputs 2
 channels rgba
 uv rgb
 filter {{parent.fbFilter}}
 disable {{%(off)s}}
 name fbSt
}
""" % {"temps": _dxdy(), "cx": _g("cx"), "cy": _g("cy"), "ax": _g("ax"), "ay": _g("ay"), "off": _g("mapOff")})
    parts.append(_defocus_tcl())
    parts.append("""
set result [stack 0]
push $src
Expression {
%(temps)s expr0 {(dx/(1+%(ax)s*wt)-dx)/50+0.5}
 expr1 {(dy/(1+%(ay)s*wt)-dy)/50+0.5}
 expr2 0.5
 expr3 1
 name fbViewMap
}
set viewMap [stack 0]
%(overlay)s
push $ovA
push $result
Merge2 {
 inputs 2
 operation over
 mix {{parent.overlayMix}}
 name fbOvMergeA
}
set ovm [stack 0]
push $ovB
push $ovm
Merge2 {
 inputs 2
 operation over
 mix {{parent.overlayMix}}
 name fbOvMergeB
}
set overlay [stack 0]
push $overlay
push $viewMap
push $result
Switch {
 inputs 3
 which {{parent.outputMode}}
 name fbPick
}
set picked [stack 0]
push $in_mask
push $picked
push $src
Merge2 {
 inputs 2+1
 operation copy
 also_merge all
 invert_mask {{parent.invertMask}}
 mix {{parent.mix}}
 name finalMerge
}
Output { name Output1 }
""" % {"temps": _dxdy(), "ax": _g("ax"), "ay": _g("ay"), "overlay": _overlay_tcl()})
    return "\n".join(parts)


# -- Knobs -------------------------------------------------------------------------------------------------

def _double(nk, name, label, lo, hi, value, tip=None):
    k = nk.Double_Knob(name, label)
    k.setRange(lo, hi)
    k.setValue(value)
    if tip:
        k.setTooltip(tip)
    return k


def _bool_knob(nk, name, label, value, tip=None):
    """A checkbox that keeps its state when the script is saved and reopened: a Boolean_Knob made with a True constructor
    default is not written to the script and comes back off, so the value is set after construction."""
    k = nk.Boolean_Knob(name, label)
    k.setValue(bool(value))
    if tip:
        k.setTooltip(tip)
    return k


def _enum(nk, name, label, values, index, tip=None):
    k = nk.Enumeration_Knob(name, label, values)
    k.setValue(index)
    if tip:
        k.setTooltip(tip)
    return k


def _add_knobs(group, width, height, nk=None):
    nk = nk or nuke
    d = DEFAULTS
    focus = _double(nk, "focus", "Focus", 0.0, 1.0, d["focus"],
                    "The rack. 0 = the element is at rest, 1 = fully racked. Keyframe it along the rack.")
    curve = _double(nk, "focusCurve", "Focus Curve", 0.1, 5.0, d["focusCurve"],
                    "Focus is raised to this power. 1 = linear. Above 1 holds back at first, below 1 moves early.")
    enable = _bool_knob(nk, "bulgeEnable", "Bulge Enable", True, "Off passes the element through unchanged.")
    pivot = nk.XY_Knob("pivot", "Pivot")
    pivot.setValue([width / 2.0, height / 2.0])
    pivot.setTooltip("The centre of the bulge, in plate px. Place it on the part of the plate that swells.")
    radius = _double(nk, "radius", "Radius", 1.0, 4000.0, d["radius"],
                     "Where the bulge fades to nothing, in px. Anything further from the pivot does not move.")
    bw = _double(nk, "bulgeW", "Bulge Width", -1.0, 2.0, d["bulgeW"],
                 "How much the centre of the bulge is magnified along x at Focus 1 (0.3 = 30 percent). Negative squeezes.")
    bh = _double(nk, "bulgeH", "Bulge Height", -1.0, 2.0, d["bulgeH"], "The same along y.")

    def_on = _bool_knob(nk, "defocusEnable", "Defocus Enable", True, "Off passes the element through without blur.")
    drive = _enum(nk, "blurDrive", "Blur Drive", DRIVES, 0,
                  "Focus: the blur radius is Blur Size times Focus (0 = sharp). Distance: the blur radius is Blur Size times "
                  "|1 - Focus Distance / Element Distance|, so it is 0 when the element sits at the focus distance.")
    size = _double(nk, "blurSize", "Blur Size", 0.0, 200.0, d["blurSize"],
                   "The blur radius in px at full defocus (Focus 1, or a circle of confusion of 1). Capped at 400 px.")
    shape = _enum(nk, "bokehShape", "Bokeh Shape", SHAPES, 0,
                  "Disc: a round aperture. Polygon: a bladed aperture (Blades, Blade Rotation). Anamorphic Oval: a disc "
                  "stretched taller than wide (Oval Stretch). Custom Image: the Bokeh input, read as brightness.")
    blades = _double(nk, "blades", "Blades", 3.0, 16.0, d["blades"], "Polygon: the number of aperture blades (rounded to a whole number).")
    rot = _double(nk, "bladeRot", "Blade Rotation", -180.0, 180.0, d["bladeRot"], "Polygon: rotation of the aperture in degrees.")
    stretch = _double(nk, "ovalStretch", "Oval Stretch", 1.0, 4.0, d["ovalStretch"],
                      "Anamorphic Oval: how many times taller than wide the bokeh is (2 = a 2x anamorphic lens).")
    fdist = _double(nk, "focusDist", "Focus Distance", 0.01, 1000.0, d["focusDist"],
                    "Distance Drive: where the lens is focused, in the same units as Element Distance and the Depth input.")
    edist = _double(nk, "elemDist", "Element Distance", 0.01, 1000.0, d["elemDist"],
                    "Distance Drive: how far the element is from the camera. Used when Use Depth Input is off.")
    depth_use = _bool_knob(nk, "depthUse", "Use Depth Input", False,
                           "Distance Drive only: the Depth input (red channel) sets the blur per pixel instead of Element "
                           "Distance. Four blur levels are blended by the depth, so it costs more than a single blur.")
    depth_inv = _bool_knob(nk, "depthInverse", "Depth is 1/Distance", True,
                           "On: the Depth input holds 1/distance, the usual Nuke Z-depth. Off: it holds the distance itself.")

    out = _enum(nk, "outputMode", "Output", VIEWS, 0,
                "Bulge Map: the read displacement (0.5 grey = none, 50 px per unit). Overlay: the result with the bulge "
                "grid, radius ring, pivot cross and rack graph drawn over it (the switches below pick which).")
    ov_grid = _bool_knob(nk, "ovGrid", "Show Grid", True,
                         "Overlay: a grid bent by the bulge. Lines spread apart where the bulge magnifies, so you see its "
                         "width and height.")
    ov_rad = _bool_knob(nk, "ovRadius", "Show Radius and Pivot", True,
                        "Overlay: the ring where the bulge fades to nothing and a cross on the pivot.")
    ov_graph = _bool_knob(nk, "ovGraph", "Show Rack Graph", True,
                          "Overlay: the Focus curve over the frame range in the corner, raw in grey and with the Focus "
                          "Curve applied in yellow, with the current frame in cyan.")
    ov_full = _bool_knob(nk, "ovFull", "Grid at Full Focus", True,
                         "On: the grid and ring show the bulge at Focus 1, whatever the current Focus, so you can set the "
                         "radius, width and height without racking. Off: they follow the current Focus, like the result.")
    ov_space = _double(nk, "gridSpacing", "Grid Spacing", 8.0, 400.0, d["gridSpacing"], "Overlay: the grid spacing in plate px.")
    ov_mix = _double(nk, "overlayMix", "Overlay Opacity", 0.0, 1.0, d["overlayMix"], "How strongly the overlay is drawn.")
    filt = _enum(nk, "fbFilter", "Filter", FILTERS, 2, "Resampling filter of the warp.")
    inv = nk.Boolean_Knob("invertMask", "Invert Mask")
    inv.setValue(False)
    mix = _double(nk, "mix", "Mix", 0.0, 1.0, d["mix"])
    credit = nk.Text_Knob("credit", "", "<span style='color:#777; font-size:11px;'>Made by Sid (www.sidmanvfx.com)</span>")
    knobs = [nk.Tab_Knob("tabBulge", "Breathing"), focus, curve, enable, pivot, radius, bw, bh,
             nk.Tab_Knob("tabDefocus", "Defocus"), def_on, drive, size, shape, blades, rot, stretch, fdist, edist,
             depth_use, depth_inv,
             nk.Tab_Knob("tabOut", "Output"), out, ov_grid, ov_rad, ov_graph, ov_full, ov_space, ov_mix, filt, inv, mix,
             nk.Text_Knob("creditDivider", "", ""), credit]
    for k in knobs:
        group.addKnob(k)


# -- Create / menu -----------------------------------------------------------------------------------------

def make_focus_breathing():
    selected = None
    try:
        selected = nuke.selectedNode()
    except ValueError:
        pass
    group = nuke.createNode("Group", inpanel=False)
    group.setName("FocusBreathing")
    with group:
        nuke.tcl(build_tcl())
    fmt = selected.format() if selected is not None else nuke.root().format()
    _add_knobs(group, fmt.width(), fmt.height())
    group["label"].setValue("Focus Breathing")
    if selected is not None:
        try:
            group.setInput(0, selected)
        except Exception:
            pass
    if nuke.GUI:
        group.showControlPanel()
    return group


def install_menu():
    nuke.menu("Nodes").addMenu("Sid", icon=None).addCommand("Focus Breathing", make_focus_breathing)
