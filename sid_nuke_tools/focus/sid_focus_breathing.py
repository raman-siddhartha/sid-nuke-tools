# Sid Focus Breathing for Nuke -- makes an element swell the way a plate does on a rack focus (Task 12; this file is
# 12-1: the breathing bulge).
#
# A local bulge around a pivot: each output pixel reads the source at a point pulled toward the pivot, so the middle of
# the bulge is magnified most and the effect fades to nothing at the bulge radius. Straight edges bow outward, rims and
# floor lines curve, everything outside the radius is untouched. One Focus value (0 = rest, 1 = fully racked, keyframed
# along the rack) drives it, and every value is an ordinary knob, so every value can be animated.
#
# The warp map is written by one Expression node and applied by one STMap. The whole graph is built by ONE nuke.tcl()
# call; Python only reads and writes the Group's own knobs. A helper NoOp, fbGeo, evaluates the pivot, radius and
# effective amounts once; the map reads fbGeo.<knob>. TCL {{ }} expressions have no spaces. Reference maths (the same
# formulas as the TCL expressions, used by the tests): focus_ease, bulge_source.
#
# Install (menu.py):
#     import sid_focus_breathing
#     sid_focus_breathing.install_menu()
#
# Strict ASCII.

import nuke

GEO = "fbGeo"
FILTERS = ["Impulse", "Bilinear", "Cubic", "Keys", "Simon", "Rifman", "Mitchell", "Parzen", "Notch", "Lanczos4",
           "Lanczos6", "Sinc4"]                    # the order of Nuke's STMap filter menu
VIEWS = ["Result", "Bulge Map"]
DEFAULTS = {"focus": 0.0, "focusCurve": 1.0, "radius": 300.0, "bulgeW": 0.3, "bulgeH": 0.15, "mix": 1.0}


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


# -- TCL ---------------------------------------------------------------------------------------------------

def _g(name):
    return "%s.%s" % (GEO, name)


def geo_tcl():
    """The fbGeo NoOp: pivot, radius, eased Focus, the effective width / height amounts and the pass-through test."""
    knobs = [
        ("cx", "parent.pivot.x"),
        ("cy", "parent.pivot.y"),
        ("rad", "max(1,parent.radius)"),
        ("f", "pow(max(0,min(1,parent.focus)),parent.focusCurve)"),
        ("ax", "parent.bulgeEnable*parent.bulgeW*%s" % _g("f")),
        ("ay", "parent.bulgeEnable*parent.bulgeH*%s" % _g("f")),
        ("mapOff", "(abs(%s)+abs(%s))<0.000000001" % (_g("ax"), _g("ay"))),
    ]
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


def build_tcl():
    """Source -> bulge map -> STMap -> output view -> Mask / Mix."""
    parts = ["""
Input { inputs 0 name Source xpos 0 ypos 0 }
set src [stack 0]
Input { inputs 0 name Mask number 1 xpos 400 ypos 0 }
set in_mask [stack 0]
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
push $viewMap
push $result
Switch {
 inputs 2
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
""" % {"temps": _dxdy(), "cx": _g("cx"), "cy": _g("cy"), "ax": _g("ax"), "ay": _g("ay"), "off": _g("mapOff")})
    return "\n".join(parts)


# -- Knobs -------------------------------------------------------------------------------------------------

def _double(nk, name, label, lo, hi, value, tip=None):
    k = nk.Double_Knob(name, label)
    k.setRange(lo, hi)
    k.setValue(value)
    if tip:
        k.setTooltip(tip)
    return k


def _bool_knob(nk, name, label, value):
    """A checkbox that keeps its state when the script is saved and reopened: a Boolean_Knob made with a True constructor
    default is not written to the script and comes back off, so the value is set after construction."""
    k = nk.Boolean_Knob(name, label)
    k.setValue(bool(value))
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
                    "The rack. 0 = the element is at rest, 1 = fully racked. Keyframe it along the rack focus.")
    curve = _double(nk, "focusCurve", "Focus Curve", 0.1, 5.0, d["focusCurve"],
                    "Focus is raised to this power. 1 = linear. Above 1 holds back at first, below 1 moves early.")
    enable = _bool_knob(nk, "bulgeEnable", "Bulge Enable", True)
    enable.setTooltip("Off passes the element through unchanged.")
    pivot = nk.XY_Knob("pivot", "Pivot")
    pivot.setValue([width / 2.0, height / 2.0])
    pivot.setTooltip("The centre of the bulge, in plate px. Place it on the part of the plate that swells.")
    radius = _double(nk, "radius", "Radius", 1.0, 4000.0, d["radius"],
                     "Where the bulge fades to nothing, in px. Anything further from the pivot does not move.")
    bw = _double(nk, "bulgeW", "Bulge Width", -1.0, 2.0, d["bulgeW"],
                 "How much the centre of the bulge is magnified along x at Focus 1 (0.3 = 30 percent). Negative squeezes.")
    bh = _double(nk, "bulgeH", "Bulge Height", -1.0, 2.0, d["bulgeH"], "The same along y.")
    out = _enum(nk, "outputMode", "Output", VIEWS, 0,
                "Bulge Map: the read displacement (0.5 grey = none, 50 px per unit), for checking the pivot and radius.")
    filt = _enum(nk, "fbFilter", "Filter", FILTERS, 2, "Resampling filter of the warp.")
    inv = nk.Boolean_Knob("invertMask", "Invert Mask")
    inv.setValue(False)
    mix = _double(nk, "mix", "Mix", 0.0, 1.0, d["mix"])
    credit = nk.Text_Knob("credit", "", "<span style='color:#777; font-size:11px;'>Made by Sid (www.sidmanvfx.com)</span>")
    knobs = [nk.Tab_Knob("tabBulge", "Breathing"), focus, curve, enable, pivot, radius, bw, bh,
             nk.Tab_Knob("tabOut", "Output"), out, filt, inv, mix,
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
