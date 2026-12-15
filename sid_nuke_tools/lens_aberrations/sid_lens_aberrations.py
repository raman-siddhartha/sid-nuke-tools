# Sid Lens Aberrations for Nuke -- adds distortion, lateral chromatic aberration and vignetting to any image
# (Task 07A; Source = Manual / Lens Preset / Traced Lens) and, in 07B / 07C, spherical aberration, coma, field
# curvature, focus shift, diffraction and longitudinal CA (the Focus and Coma / Diffraction tabs).
#
# For every output pixel the three colour channels read the source at a radius scaled by the distortion polynomial and
# by a per-channel lateral CA factor: one STMap warp map per channel (written by an Expression node), one STMap per
# channel. Alpha follows the green map. Vignetting is then multiplied on rgb. Reference maths (the same formulas as the
# TCL expressions, used by the tests): source_radius, vignette_gain, ca_factors.
#
# The whole graph is built by ONE nuke.tcl() call; Python only reads and writes the Group's own knobs. A helper NoOp,
# aberGeo, evaluates the sizes and factors once; every node reads aberGeo.<knob>. TCL {{ }} expressions have no spaces.
#
# Install (menu.py):
#     import sid_lens_aberrations
#     sid_lens_aberrations.install_menu()
#
# Strict ASCII.

import nuke

import sid_lens_optics as optics

GEO = "aberGeo"
PAD = "aberPad"
FILTERS = ["Impulse", "Bilinear", "Cubic", "Keys", "Simon", "Rifman", "Mitchell", "Parzen", "Notch", "Lanczos4",
           "Lanczos6", "Sinc4"]                    # the order of Nuke's STMap filter menu
VIEWS = ["Result", "Distortion Map", "CA Difference", "Vignette Matte", "Blur Map"]
CA_MODES = ["Green fixed", "Centre average"]
DEFAULTS = {"distK1": 0.05, "distK2": 0.0, "caRed": 0.1, "caBlue": -0.1, "vigV1": 0.3, "vigV2": 0.0, "vigFalloff": 1.0,
            "overscan": 0.0, "mix": 1.0}
SOURCES = ["Manual", "Lens Preset", "Traced Lens"]
CUSTOM = "Custom"
VALUE_KNOBS = ("distK1", "distK2", "caRed", "caBlue", "vigV1", "vigV2")   # the sliders a Source mode computes
LENS_KNOBS = ("lensPreset", "lensFocal", "lensSensor", "lensFstop", "lensStrength")   # the Lens tab inputs of Lens Preset
TRACED_KNOBS = ("lensPreset", "lensSensor", "lensStrength", "customPrescription")      # ... and of Traced Lens
TRACE_SAMPLES = 12
# 07B / 07C: sliders of the softness stages that Lens Preset also fills (tuned for character, not measured; amounts in px).
EXTRA_KNOBS = ("sphAmount", "comaAmount", "fcAmount", "lcaRed", "lcaBlue")
EXTRA_RANGE = {"sphAmount": (0.0, 1.0), "comaAmount": (0.0, 100.0), "fcAmount": (0.0, 60.0), "lcaRed": (0.0, 50.0),
               "lcaBlue": (0.0, 50.0)}
PRESET_EXTRA = {
    "50mm f/2 Double-Gauss": {"sphAmount": 0.08, "comaAmount": 2.0, "fcAmount": 1.5, "lcaRed": 0.4, "lcaBlue": 0.4},
    "24mm f/2.8 Retrofocus": {"sphAmount": 0.12, "comaAmount": 8.0, "fcAmount": 4.0, "lcaRed": 1.0, "lcaBlue": 1.0},
    "85mm f/1.8 Portrait": {"sphAmount": 0.15, "comaAmount": 1.0, "fcAmount": 1.0, "lcaRed": 0.3, "lcaBlue": 0.3},
}
DEPTH = "Depth"                   # the optional Depth input (number 2), present only while Focus Shift reads it
DEPTH_FROM = ["Fixed", "Depth Input"]
BLUR_LEVELS = 4                   # blur widths Max Blur / 8, / 4, / 2, 1; the softness is interpolated between them
COMA_TAPS = 7
BLUR_SIZE_PER_SIGMA = 1.0 / 0.4247   # Nuke's Blur size is the FWHM: sigma = 0.4247 size
VALUE_RANGE = {"distK1": (-1.0, 1.0), "distK2": (-1.0, 1.0), "caRed": (-2.0, 2.0), "caBlue": (-2.0, 2.0),
               "vigV1": (0.0, 2.0), "vigV2": (-2.0, 2.0)}
# Tuned for lens character, NOT measured from a product: mild barrel on the 50, strong barrel on the retrofocus 24,
# slight pincushion on the 85; the wider the lens, the more corner darkening and colour fringing.
PRESET_VALUES = {
    "50mm f/2 Double-Gauss": {"distK1": 0.02, "distK2": 0.0, "caRed": 0.05, "caBlue": -0.05, "vigV1": 0.35, "vigV2": 0.0},
    "24mm f/2.8 Retrofocus": {"distK1": 0.12, "distK2": 0.02, "caRed": 0.12, "caBlue": -0.12, "vigV1": 0.55, "vigV2": 0.0},
    "85mm f/1.8 Portrait": {"distK1": -0.02, "distK2": 0.0, "caRed": 0.03, "caBlue": -0.03, "vigV1": 0.25, "vigV2": 0.0},
}
# The focal length (mm) and F-number each PRESET_VALUES row was tuned for, on a REF_SENSOR wide sensor.
PRESET_REF = {"50mm f/2 Double-Gauss": (50.0, 2.0), "24mm f/2.8 Retrofocus": (24.0, 2.8), "85mm f/1.8 Portrait": (85.0, 1.8)}
REF_SENSOR = 36.0
_FIELD_POWER = {"distK1": 2, "distK2": 4, "caRed": 2, "caBlue": 2, "vigV1": 2, "vigV2": 4}   # power of q each value follows


# -- Reference maths (plain Python; the TCL below evaluates the same formulas) -----------------------------

def preset_values(name, strength, focal=None, sensor=REF_SENSOR, fstop=None):
    """The slider values of preset `name` for a lens of `focal` mm and F-number `fstop` on a `sensor` mm wide sensor
    (None = the preset's own), scaled by Strength (clamped to 0..2).

    q = how much wider the field is than the preset's: (sensor / focal) / (REF_SENSOR / preset focal). Distortion and CA
    follow the field angle (k1 and CA by q^2, k2 by q^4); vignetting also follows it (v1 q^2, v2 q^4) and is further
    reduced by stopping down (times min(1, preset F-number / fstop))."""
    ref_focal, ref_fstop = PRESET_REF[name]
    q = (sensor / (focal or ref_focal)) / (REF_SENSOR / ref_focal)
    stop = min(1.0, ref_fstop / (fstop or ref_fstop))
    s = max(0.0, min(2.0, strength))
    out = {}
    for knob, value in PRESET_VALUES[name].items():
        value = value * q ** _FIELD_POWER[knob] * s
        if knob in ("vigV1", "vigV2"):
            value *= stop
        lo, hi = VALUE_RANGE[knob]
        out[knob] = max(lo, min(hi, value))
    return out


def source_radius(r, k1, k2):
    """The radius the source is read at for the output pixel at normalised radius r (1 = the half diagonal)."""
    return r * (1.0 + k1 * r * r + k2 * r ** 4)


def vignette_gain(r, v1, v2, falloff=1.0):
    q = r * r
    return max(0.0, 1.0 - v1 * q - v2 * q * q) ** falloff


def ca_factors(red, blue, mode):
    """Radial read factors (R, G, B). red / blue are Scale % (> 0: that colour's image is larger than green's); mode 1
    (Centre average) moves the mean of the three scales to zero."""
    ref = (red + blue) / 3.0 if mode == 1 else 0.0
    return tuple(1.0 / (1.0 + (s - ref) / 100.0) for s in (red, 0.0, blue))


def preset_extra(name, strength):
    """The Focus / Coma / CA slider values of preset `name`, scaled by Strength (clamped to 0..2)."""
    s = max(0.0, min(2.0, strength))
    return dict((k, max(EXTRA_RANGE[k][0], min(EXTRA_RANGE[k][1], v * s))) for k, v in PRESET_EXTRA[name].items())


def blur_sigma(r, fc, fs_ratio, diff, fs_amount=1.0):
    """Blur width (sigma, px) at normalised radius r: field curvature fc r^2, focus shift fs_amount * fs_ratio
    (fs_ratio = |1 - F / Z|) and diffraction `diff` add as variances."""
    return (((fc * r * r) ** 2) + ((fs_amount * fs_ratio) ** 2) + diff * diff) ** 0.5


def diffraction_sigma(fnumber, sensor_mm, width_px, strength=1.0):
    """Gaussian sigma (px) matching the Airy disk of an f-number: 0.42 lambda N (lambda 0.55 um) over the pixel pitch."""
    return strength * 0.231 * fnumber * width_px / (sensor_mm * 1000.0)


def blur_weight(sigma, k, top):
    """Weight of blur level k (1..BLUR_LEVELS) in the sequential lerp that interpolates the levels: 0 below the
    previous level's sigma, 1 above this level's. Level k has sigma top / 2^(BLUR_LEVELS - k); level 0 is the image."""
    hi = top / 2.0 ** (BLUR_LEVELS - k)
    lo = 0.0 if k == 1 else top / 2.0 ** (BLUR_LEVELS - k + 1)
    return max(0.0, min(1.0, (sigma - lo) / (hi - lo)))


def coma_weights():
    """Tap weights of the coma smear (tap 0 is the image itself) and the factor that normalises their sum."""
    w = [(COMA_TAPS - k) / float(COMA_TAPS) for k in range(1, COMA_TAPS)]
    return w, 1.0 / (1.0 + sum(w))


# -- TCL ---------------------------------------------------------------------------------------------------

def _g(name):
    return "%s.%s" % (GEO, name)


def geo_tcl():
    """The aberGeo NoOp: half diagonal, centre, polynomial and CA factors (all 0 / 1 when a stage is off)."""
    knobs = [
        ("hd", "hypot(Source.width,Source.height)/2"),
        ("cx", "parent.centre.x+(%s.width-Source.width)/2" % PAD),
        ("cy", "parent.centre.y+(%s.height-Source.height)/2" % PAD),
        ("k1", "parent.distEnable*parent.distK1"),
        ("k2", "parent.distEnable*parent.distK2"),
        ("ref", "parent.caEnable*(parent.caMode==1?(parent.caRed+parent.caBlue)/3:0)"),
        ("sc_r", "1/(1+(parent.caEnable*parent.caRed-%s)/100)" % _g("ref")),
        ("sc_g", "1/(1+(0-%s)/100)" % _g("ref")),
        ("sc_b", "1/(1+(parent.caEnable*parent.caBlue-%s)/100)" % _g("ref")),
        ("v1", "parent.vigEnable*parent.vigV1"),
        ("v2", "parent.vigEnable*parent.vigV2"),
        ("mapOff", "(abs(%s)+abs(%s)+abs(%s-1)+abs(%s-1)+abs(%s-1))<0.000000001"
         % (_g("k1"), _g("k2"), _g("sc_r"), _g("sc_g"), _g("sc_b"))),
        ("sphMix", "parent.sphEnable*parent.sphAmount"),
        ("sphBs", "parent.sphSize"),
        ("comaLen", "parent.comaEnable*parent.comaAmount"),
        ("comaOn", "%s>0" % _g("comaLen")),
        ("fcA", "parent.fcEnable*parent.fcAmount"),
        ("fsA", "parent.fsEnable*parent.fsAmount"),
        ("fsF", "parent.fsFocus+parent.fsShift"),
        ("fsDepth", "parent.fsEnable*(parent.fsFrom==1)"),
        ("dfS", "parent.diffEnable*parent.diffAmount*0.231*parent.diffFstop*Source.width/(parent.diffSensor*1000)"),
        ("lcR", "parent.lcaEnable*parent.lcaRed"),
        ("lcB", "parent.lcaEnable*parent.lcaBlue"),
        ("mx", "max(parent.blurMax,0.01)"),
        ("blurOn", "(%s+%s+%s+%s+%s)>0" % (_g("fcA"), _g("fsA"), _g("dfS"), _g("lcR"), _g("lcB"))),
        ("lcaOn", "(%s+%s)>0" % (_g("lcR"), _g("lcB"))),
    ] + [("s%d" % k, "%s/%d" % (_g("mx"), 2 ** (BLUR_LEVELS - k))) for k in range(1, BLUR_LEVELS + 1)] + \
        [("bs%d" % k, "%s*%.6f" % (_g("s%d" % k), BLUR_SIZE_PER_SIGMA)) for k in range(1, BLUR_LEVELS + 1)]
    lines = ["push $pad", "NoOp {", " name %s" % GEO, " addUserKnob {20 User}"]
    for name, expr in knobs:
        lines.append(" addUserKnob {7 %s}" % name)
        lines.append(" %s {{%s}}" % (name, expr))
    lines.append("}")
    return "\n".join(lines)


def _map_tcl(ch):
    """One warp map: red = u, green = v of the position the channel `ch` reads at (the image's own pixel centres)."""
    return """
push $pad
Expression {
 temp_name0 dx
 temp_expr0 {(x+0.5-%(cx)s)/%(hd)s}
 temp_name1 dy
 temp_expr1 {(y+0.5-%(cy)s)/%(hd)s}
 temp_name2 q
 temp_expr2 {dx*dx+dy*dy}
 temp_name3 f
 temp_expr3 {%(sc)s*(1+%(k1)s*q+%(k2)s*q*q)}
 expr0 {(%(cx)s+dx*%(hd)s*f)/width}
 expr1 {(%(cy)s+dy*%(hd)s*f)/height}
 expr2 0
 expr3 0
 name aberMap%(up)s
}
set map%(ch)s [stack 0]
""" % {"cx": _g("cx"), "cy": _g("cy"), "hd": _g("hd"), "sc": _g("sc_" + ch), "k1": _g("k1"), "k2": _g("k2"),
       "up": ch.upper(), "ch": ch}


def _stmap_tcl(ch, prev, channels):
    return """
push $map%(ch)s
push %(prev)s
STMap {
 inputs 2
 channels %(channels)s
 uv rgb
 filter {{parent.aberFilter}}
 disable {{%(off)s}}
 name aberSt%(up)s
}
set st%(ch)s [stack 0]
""" % {"ch": ch, "prev": prev, "channels": channels, "up": ch.upper(), "off": _g("mapOff")}


def _view_tcl():
    """Three check views, all built on the padded canvas: displacement, red-minus-blue read position, vignette gain."""
    dxdy = """ temp_name0 dx
 temp_expr0 {(x+0.5-%(cx)s)/%(hd)s}
 temp_name1 dy
 temp_expr1 {(y+0.5-%(cy)s)/%(hd)s}
 temp_name2 q
 temp_expr2 {dx*dx+dy*dy}
""" % {"cx": _g("cx"), "cy": _g("cy"), "hd": _g("hd")}
    dist = ("push $pad\nExpression {\n" + dxdy +
            " temp_name3 f\n temp_expr3 {%s*q+%s*q*q}\n"
            " expr0 {dx*%s*f/50+0.5}\n expr1 {dy*%s*f/50+0.5}\n expr2 0.5\n expr3 1\n name aberViewDist\n}\n"
            "set viewDist [stack 0]\n") % (_g("k1"), _g("k2"), _g("hd"), _g("hd"))
    ca = ("push $pad\nExpression {\n" + dxdy +
          " temp_name3 f\n temp_expr3 {(%s-%s)*(1+%s*q+%s*q*q)}\n"
          " expr0 {dx*%s*f/10+0.5}\n expr1 {dy*%s*f/10+0.5}\n expr2 0.5\n expr3 1\n name aberViewCA\n}\n"
          "set viewCA [stack 0]\n") % (_g("sc_r"), _g("sc_b"), _g("k1"), _g("k2"), _g("hd"), _g("hd"))
    vig = ("push $pad\nExpression {\n" + dxdy +
           " temp_name3 gn\n temp_expr3 {pow(max(0,1-%s*q-%s*q*q),parent.vigFalloff)}\n"
           " expr0 gn\n expr1 gn\n expr2 gn\n expr3 1\n name aberViewVig\n}\n"
           "set viewVig [stack 0]\n") % (_g("v1"), _g("v2"))
    return dist + ca + vig


def _pad_reformat(name):
    return """Reformat {
 type "to box"
 box_width {{Source.width+2*floor(Source.width*parent.overscan/200+0.5)}}
 box_height {{Source.height+2*floor(Source.height*parent.overscan/200+0.5)}}
 box_fixed true
 resize none
 name %s
}""" % name


def depth_tcl():
    """The Depth stand-in (a black Constant), the Dot every reader uses, and the depth on the padded canvas."""
    return """
Constant { inputs 0 channels rgba color {0 0 0 0} name %(off)s xpos 800 ypos 0 }
Dot { name %(dot)s }
set in_depth [stack 0]
%(pad)s
set depthpad [stack 0]
""" % {"off": DEPTH + "Off", "dot": DEPTH + "Src", "pad": _pad_reformat("aberDepthPad")}


def spherical_tcl():
    """Spherical aberration: a soft glow around the sharp core (a blur of the image mixed in by Amount)."""
    return """
push $stb
Blur {
 channels rgba
 size {{%(sz)s}}
 name aberSphBlur
}
set sphblur [stack 0]
push $sphblur
push $stb
Merge2 {
 inputs 2
 operation copy
 also_merge all
 mix {{%(mix)s}}
 disable {{%(mix)s==0}}
 name aberSph
}
set sph [stack 0]
""" % {"sz": _g("sphBs"), "mix": _g("sphMix")}


def coma_tcl():
    """Coma: the image smeared outward along the radius, longer toward the corners (taps of the image read nearer the
    centre, STMap each, weighted to fall off), switched out when the length is 0."""
    weights, norm = coma_weights()
    out = []
    for k in range(1, COMA_TAPS):
        out.append("""
push $pad
Expression {
 temp_name0 dx
 temp_expr0 {(x+0.5-%(cx)s)/%(hd)s}
 temp_name1 dy
 temp_expr1 {(y+0.5-%(cy)s)/%(hd)s}
 expr0 {(x+0.5-dx*%(ln)s*%(t).6f)/width}
 expr1 {(y+0.5-dy*%(ln)s*%(t).6f)/height}
 expr2 0
 expr3 0
 name aberComaMap%(k)d
}
push $sph
STMap {
 inputs 2
 channels rgba
 uv rgb
 filter {{parent.aberFilter}}
 name aberComaSt%(k)d
}
set tap%(k)d [stack 0]
""" % {"cx": _g("cx"), "cy": _g("cy"), "hd": _g("hd"), "ln": _g("comaLen"), "t": k / float(COMA_TAPS - 1), "k": k})
    out.append("set acc $sph")
    for k in range(1, COMA_TAPS):
        out.append("""
push $tap%(k)d
push $acc
Merge2 {
 inputs 2
 operation plus
 also_merge all
 mix %(w).6f
 name aberComaSum%(k)d
}
set acc [stack 0]
""" % {"k": k, "w": weights[k - 1]})
    out.append("""
push $acc
Multiply {
 channels rgba
 value %.6f
 name aberComaNorm
}
set comafx [stack 0]
push $comafx
push $sph
Switch {
 inputs 2
 which {{%s}}
 name aberComaPick
}
set pre [stack 0]
""" % (norm, _g("comaOn")))
    return "".join(out)


def blur_tcl():
    """Field curvature, focus shift, diffraction and longitudinal CA as one variable blur: a sigma image (R, G, B = the
    blur width per colour, in px), BLUR_LEVELS shared Blur levels, and per colour a chain of Merge2 copies masked by the
    weight of each level (a piecewise linear interpolation between the levels). R / B chains only run while
    longitudinal CA is on."""
    out = ["""
push $depthpad
Expression {
 temp_name0 dx
 temp_expr0 {(x+0.5-%(cx)s)/%(hd)s}
 temp_name1 dy
 temp_expr1 {(y+0.5-%(cy)s)/%(hd)s}
 temp_name2 q
 temp_expr2 {dx*dx+dy*dy}
 temp_name3 zz
 temp_expr3 {abs(1-%(f)s/max((%(dm)s?r:parent.fsSubject),0.0001))}
 expr0 {sqrt(pow(%(fc)s*q,2)+pow(%(fs)s*zz,2)+%(df)s*%(df)s+%(lr)s*%(lr)s)}
 expr1 {sqrt(pow(%(fc)s*q,2)+pow(%(fs)s*zz,2)+%(df)s*%(df)s)}
 expr2 {sqrt(pow(%(fc)s*q,2)+pow(%(fs)s*zz,2)+%(df)s*%(df)s+%(lb)s*%(lb)s)}
 expr3 0
 name aberSigma
}
set sigma [stack 0]
""" % {"cx": _g("cx"), "cy": _g("cy"), "hd": _g("hd"), "f": _g("fsF"), "dm": _g("fsDepth"), "fc": _g("fcA"),
       "fs": _g("fsA"), "df": _g("dfS"), "lr": _g("lcR"), "lb": _g("lcB")}]
    for k in range(1, BLUR_LEVELS + 1):
        out.append("""
push $pre
Blur {
 channels rgba
 size {{%s}}
 name aberBlur%d
}
set lvl%d [stack 0]
""" % (_g("bs%d" % k), k, k))
    for ch in "rgb":
        out.append("set chain%s $pre" % ch)
        for k in range(1, BLUR_LEVELS + 1):
            lo = "0" if k == 1 else _g("s%d" % (k - 1))
            hi = _g("s%d" % k)
            out.append("""
push $sigma
Expression {
 expr0 0
 expr1 0
 expr2 0
 expr3 {clamp((%(ch)s-%(lo)s)/(%(hi)s-%(lo)s),0,1)}
 name aberW%(up)s%(k)d
}
push $lvl%(k)d
push $chain%(ch)s
Merge2 {
 inputs 2+1
 operation copy
 also_merge all
 maskChannelMask rgba.alpha
 name aberBlend%(up)s%(k)d
}
set chain%(ch)s [stack 0]
""" % {"ch": ch, "lo": lo, "hi": hi, "up": ch.upper(), "k": k})
    out.append("""
push $chainr
push $chaing
Copy {
 inputs 2
 from0 rgba.red
 to0 rgba.red
 name aberCopyR
}
set cr [stack 0]
push $chainb
push $cr
Copy {
 inputs 2
 from0 rgba.blue
 to0 rgba.blue
 name aberCopyB
}
set both [stack 0]
""")
    out.append("""
push $both
push $chaing
Switch {
 inputs 2
 which {{%(lca)s}}
 name aberLcaPick
}
set blurred [stack 0]
push $blurred
push $pre
Switch {
 inputs 2
 which {{%(on)s}}
 name aberBlurPick
}
set soft [stack 0]
push $sigma
Expression {
 expr0 g/%(mx)s
 expr1 g/%(mx)s
 expr2 g/%(mx)s
 expr3 1
 name aberViewBlur
}
set viewBlur [stack 0]
""" % {"lca": _g("lcaOn"), "on": _g("blurOn"), "mx": _g("mx")})
    return "".join(out)


def build_tcl():
    """Source -> overscan pad -> three warp maps + STMaps (R, G+alpha, B) -> spherical glow -> coma -> variable blur
    (field curvature, focus shift, diffraction, longitudinal CA) -> vignette -> output view -> Mask / Mix."""
    parts = ["""
Input { inputs 0 name Source xpos 0 ypos 0 }
set in_src [stack 0]
Input { inputs 0 name Mask number 1 xpos 400 ypos 0 }
set in_mask [stack 0]
push $in_src
Reformat {
 type "to box"
 box_width {{Source.width+2*floor(Source.width*parent.overscan/200+0.5)}}
 box_height {{Source.height+2*floor(Source.height*parent.overscan/200+0.5)}}
 box_fixed true
 resize none
 name %s
}
set pad [stack 0]
""" % PAD, geo_tcl()]
    for ch in "rgb":
        parts.append(_map_tcl(ch))
    parts.append(_stmap_tcl("r", "$pad", "red"))
    parts.append(_stmap_tcl("g", "$str", "{rgba.green rgba.alpha}"))
    parts.append(_stmap_tcl("b", "$stg", "blue"))
    parts.append(depth_tcl())
    parts.append(spherical_tcl())
    parts.append(coma_tcl())
    parts.append(blur_tcl())
    vig = []
    for i, ch in enumerate("rgb"):
        vig.append(" expr%d {%s*(1-(1-gn)*parent.vigTint.%s)}" % (i, ch, ch))
    parts.append("""
push $soft
Expression {
 temp_name0 dx
 temp_expr0 {(x+0.5-%(cx)s)/%(hd)s}
 temp_name1 dy
 temp_expr1 {(y+0.5-%(cy)s)/%(hd)s}
 temp_name2 q
 temp_expr2 {dx*dx+dy*dy}
 temp_name3 gn
 temp_expr3 {pow(max(0,1-%(v1)s*q-%(v2)s*q*q),parent.vigFalloff)}
%(rows)s
 expr3 {a}
 name aberVig
}
set result [stack 0]
""" % {"cx": _g("cx"), "cy": _g("cy"), "hd": _g("hd"), "v1": _g("v1"), "v2": _g("v2"), "rows": "\n".join(vig)})
    parts.append(_view_tcl())
    parts.append("""
push $viewBlur
push $viewVig
push $viewCA
push $viewDist
push $result
Switch {
 inputs 5
 which {{parent.outputMode}}
 name aberPick
}
set picked [stack 0]
push $in_mask
push $picked
push $pad
Merge2 {
 inputs 2+1
 operation copy
 also_merge all
 invert_mask {{parent.invertMask}}
 mix {{parent.mix}}
 name finalMerge
}
Output { name Output1 }
""")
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
    source = _enum(nk, "lensSource", "Source", SOURCES, 0,
                   "Manual: use the sliders. Lens Preset: a typical look for the chosen lens (tuned for character, not "
                   "measured). Traced Lens: traced through the lens prescription. In the last two the sliders show the "
                   "values and are greyed out; Bake to Manual keeps them and unlocks the sliders.")
    lens = _enum(nk, "lensPreset", "Lens", list(optics.PRESET_NAMES) + [CUSTOM], 0,
                 "The lens for Lens Preset and Traced Lens. Custom (Traced Lens only) uses the prescription below.")
    custom = nk.Multiline_Eval_String_Knob("customPrescription", "Custom Prescription")
    custom.setValue(optics.format_prescription(optics.preset(optics.PRESET_NAMES[0])))
    custom.setTooltip("Traced Lens with Lens = Custom. Rows: radius thickness n_d V_d coated, and one 'STOP semi_diameter "
                      "thickness' row. Lines starting with # are comments. Avoid [ ] and $ (the knob evaluates TCL).")
    note = nk.Text_Knob("lensNote", "", "")
    ref_focal, ref_fstop = PRESET_REF[optics.PRESET_NAMES[0]]
    focal = _double(nk, "lensFocal", "Focal Length", 8.0, 400.0, ref_focal,
                    "Lens Preset: the focal length in mm. Wider than the preset's own = more distortion, fringing and vignetting. "
                    "Choosing another Lens resets it to that lens.")
    sensor = _double(nk, "lensSensor", "Sensor Width", 5.0, 70.0, REF_SENSOR,
                     "Sensor width in mm (36 = full frame). A bigger sensor at the same focal length sees a wider field. "
                     "Traced Lens: the field runs from the axis to the corner of a sensor this wide.")
    fstop = _double(nk, "lensFstop", "F-number", 0.7, 32.0, ref_fstop,
                    "Lens Preset: stopping down reduces the vignetting (no effect below the preset's own F-number). "
                    "Choosing another Lens resets it to that lens.")
    strength = _double(nk, "lensStrength", "Strength", 0.0, 2.0, 1.0, "Scales every value the Source computes.")
    bake_knob = nk.PyScript_Knob("bake", "Bake to Manual",
                                 "import sid_lens_aberrations\nsid_lens_aberrations.bake(nuke.thisNode())")
    bake_knob.setTooltip("Switch to Manual and keep the current values so you can adjust them.")
    dist_on = _bool_knob(nk, "distEnable", "Enable", True)
    k1 = _double(nk, "distK1", "Distortion", -1.0, 1.0, d["distK1"],
                 "k1 of r' = r (1 + k1 r^2 + k2 r^4), r = 1 at the half diagonal. Positive = barrel, negative = pincushion.")
    k2 = _double(nk, "distK2", "Distortion 2", -1.0, 1.0, d["distK2"], "k2: the r^4 term (wavy / mustache distortion).")
    centre = nk.XY_Knob("centre", "Centre")
    centre.setValue([width / 2.0, height / 2.0])
    centre.setTooltip("The optical centre in plate px (distortion, CA and vignetting are centred here).")
    over = _double(nk, "overscan", "Overscan %", 0.0, 100.0, d["overscan"],
                   "Grows the output frame by this percent so distortion that pushes content past the edge is kept. "
                   "Crop afterwards.")
    ca_on = _bool_knob(nk, "caEnable", "Enable", True)
    red = _double(nk, "caRed", "Red Scale %", -2.0, 2.0, d["caRed"],
                  "Lateral CA: above 0 the red image is larger than green (fringe further out toward the corners).")
    blue = _double(nk, "caBlue", "Blue Scale %", -2.0, 2.0, d["caBlue"], "Same for blue.")
    ca_mode = _enum(nk, "caMode", "Reference", CA_MODES, 0,
                    "Green fixed: green is untouched. Centre average: the mean of the three colours stays put, so the "
                    "overall size of the image does not change.")
    lca_on = _bool_knob(nk, "lcaEnable", "Longitudinal CA", True)
    lca_r = _double(nk, "lcaRed", "Red Blur (px)", 0.0, 50.0, 0.0,
                    "Longitudinal CA: red focuses at a different distance from green, so it is a little out of focus "
                    "everywhere (a magenta / green fringe on blurred highlights). The blur width in px, added in quadrature.")
    lca_b = _double(nk, "lcaBlue", "Blue Blur (px)", 0.0, 50.0, 0.0, "Same for blue.")
    vig_on = _bool_knob(nk, "vigEnable", "Enable", True)
    v1 = _double(nk, "vigV1", "Vignette", 0.0, 2.0, d["vigV1"],
                 "v1 of gain = 1 - v1 r^2 - v2 r^4. 0.3 darkens the corners by 30 percent.")
    v2 = _double(nk, "vigV2", "Vignette 2", -2.0, 2.0, d["vigV2"], "v2: the r^4 term (tighter or looser falloff).")
    fall = _double(nk, "vigFalloff", "Falloff", 0.1, 5.0, d["vigFalloff"], "Power on the gain: above 1 darker, below 1 lighter.")
    tint = nk.Color_Knob("vigTint", "Colour Tint")
    tint.setValue([1.0, 1.0, 1.0])
    tint.setTooltip("1 = the vignette darkens every channel equally; lower a channel to vignette it less.")
    sph_on = _bool_knob(nk, "sphEnable", "Spherical Aberration", True)
    sph_a = _double(nk, "sphAmount", "Amount", 0.0, 1.0, 0.0, "A soft glow around the sharp image: the blurred image mixed in by this much.")
    sph_s = _double(nk, "sphSize", "Size (px)", 1.0, 100.0, 12.0, "The width of the glow (the blur size in plate px).")
    fc_on = _bool_knob(nk, "fcEnable", "Field Curvature", True)
    fc_a = _double(nk, "fcAmount", "Amount (px)", 0.0, 60.0, 0.0,
                   "The blur width at the corner of the frame (sharp in the centre, growing with the square of the distance).")
    fs_on = _bool_knob(nk, "fsEnable", "Focus Shift", True)
    fs_from = _enum(nk, "fsFrom", "Distance From", DEPTH_FROM, 0,
                    "Fixed: every pixel is at Subject Distance. Depth Input: a Depth input (its red channel, in the same "
                    "units as Focus Distance) is added to the node; connect it.")
    fs_subject = _double(nk, "fsSubject", "Subject Distance", 0.01, 100000.0, 10.0,
                         "Fixed: how far the picture is from the lens, in the units you use for Focus Distance.")
    fs_focus = _double(nk, "fsFocus", "Focus Distance", 0.01, 100000.0, 10.0, "Where the lens is focused. Animate it for a rack focus.")
    fs_shift = _double(nk, "fsShift", "Focus Shift", -1000.0, 1000.0, 0.0,
                       "Added to Focus Distance: the focus plane drifting away from where the lens is set.")
    fs_amount = _double(nk, "fsAmount", "Max Defocus (px)", 0.0, 100.0, 0.0,
                        "The blur width for something far out of focus. Blur = this x |1 - Focus / Distance|.")
    depth_note = nk.Text_Knob("depthNote", "", "")
    blur_max = _double(nk, "blurMax", "Max Blur (px)", 1.0, 200.0, 24.0,
                       "The widest blur the field curvature, focus shift, diffraction and longitudinal CA can make. "
                       "Blur is built from 4 levels up to this width.")
    coma_on = _bool_knob(nk, "comaEnable", "Coma", True)
    coma_a = _double(nk, "comaAmount", "Length (px)", 0.0, 100.0, 0.0,
                     "The length of the comet-shaped smear at the corner of the frame. It points away from the centre and "
                     "grows with the distance from it.")
    diff_on = _bool_knob(nk, "diffEnable", "Diffraction", True)
    diff_f = _double(nk, "diffFstop", "F-number", 1.0, 64.0, 8.0, "The aperture. Diffraction softens more as it closes (f/16 is softer than f/4).")
    diff_sensor = _double(nk, "diffSensor", "Sensor Width (mm)", 5.0, 70.0, 36.0, "Sets the pixel size: a smaller sensor is softer at the same f-number.")
    diff_a = _double(nk, "diffAmount", "Strength", 0.0, 20.0, 0.0,
                     "1 = the physical softness of an Airy disk at this f-number, sensor and resolution. 0 = off. Above 1 exaggerates.")
    out = _enum(nk, "outputMode", "Output", VIEWS, 0,
                "Check views: Distortion Map = read displacement (0.5 grey = none, 50 px per unit), CA Difference = "
                "red minus blue read position (10 px per unit), Vignette Matte = the gain, Blur Map = the blur width as a "
                "fraction of Max Blur.")
    filt = _enum(nk, "aberFilter", "Filter", FILTERS, 2, "Resampling filter of the warp.")
    inv = nk.Boolean_Knob("invertMask", "Invert Mask")
    inv.setValue(False)
    mix = _double(nk, "mix", "Mix", 0.0, 1.0, d["mix"])
    credit = nk.Text_Knob("credit", "", "<span style='color:#777; font-size:11px;'>Made by Sid (www.sidmanvfx.com)</span>")
    knobs = [nk.Tab_Knob("tabLens", "Lens"), source, lens, custom, note, focal, sensor, fstop, strength, bake_knob,
             nk.Tab_Knob("tabDist", "Distortion"), dist_on, k1, k2, centre, over,
             nk.Tab_Knob("tabCA", "Chromatic Aberration"), ca_on, red, blue, ca_mode, lca_on, lca_r, lca_b,
             nk.Tab_Knob("tabVig", "Vignetting"), vig_on, v1, v2, fall, tint,
             nk.Tab_Knob("tabFocus", "Focus"), sph_on, sph_a, sph_s, fc_on, fc_a, fs_on, fs_from, fs_subject, fs_focus,
             fs_shift, fs_amount, depth_note, blur_max,
             nk.Tab_Knob("tabComa", "Coma and Diffraction"), coma_on, coma_a, diff_on, diff_f, diff_sensor, diff_a,
             nk.Tab_Knob("tabOut", "Output"), out, filt, inv, mix,
             nk.Text_Knob("creditDivider", "", ""), credit]
    for k in knobs:
        group.addKnob(k)


def _has_node(name):
    try:
        nuke.tcl("knob %s.name" % name)
        return True
    except Exception:
        return False


def depth_wanted(group):
    return bool(group["fsEnable"].value()) and group["fsFrom"].value() == "Depth Input"


def sync_depth(group):
    """Create the Depth input (number 2) while Focus Shift reads it, remove it when it is not wanted (no hanging pipe),
    and say in the Focus tab when it is chosen but nothing is connected. Python only touches the group's own knobs and
    nuke.tcl inside the group."""
    wanted = depth_wanted(group)
    with group:
        has = _has_node(DEPTH)
        if wanted and not has:
            nuke.tcl("Input { inputs 0 name %s number 2 xpos 800 ypos 0 }" % DEPTH)
            nuke.tcl("input %sSrc 0 %s" % (DEPTH, DEPTH))
        elif has and not wanted:
            nuke.tcl("input %sSrc 0 %sOff" % (DEPTH, DEPTH))
            nuke.tcl("delete %s" % DEPTH)
    note = ""
    if wanted:
        try:
            connected = str(nuke.tcl("input %s 2" % group.name())) != "0"
        except Exception:
            connected = True
        if not connected:
            note = "<span style='color:#d0a040'>Depth input is not connected: Subject Distance is used.</span>"
    group["depthNote"].setValue(note)


def _traced_values(group):
    """The slider values traced through the chosen lens (or the custom prescription), scaled by Strength."""
    if group["lensPreset"].value() == CUSTOM:
        lens = optics.parse_prescription(group["customPrescription"].value())
    else:
        lens = optics.preset(group["lensPreset"].value())
    fit = optics.fit_aberrations(optics.field_samples(lens, group["lensSensor"].value(), TRACE_SAMPLES))
    s = max(0.0, min(2.0, group["lensStrength"].value()))
    return dict((knob, value * s) for knob, value in fit.items())


def apply_source(group):
    """Fill the sliders from the Source (Lens Preset table or Traced Lens) and grey them out; Manual unlocks them.
    A lens that cannot be used (Custom in Lens Preset, a bad prescription, a ray that cannot be traced) leaves the
    sliders as they were and says why in the Lens tab."""
    mode = group["lensSource"].value()
    manual = mode == "Manual"
    message = ""
    try:
        values = {}
        if mode == "Lens Preset":
            if group["lensPreset"].value() == CUSTOM:
                raise ValueError("Custom needs Traced Lens: a preset table has no values for it")
            values = preset_values(group["lensPreset"].value(), group["lensStrength"].value(), group["lensFocal"].value(),
                                   group["lensSensor"].value(), group["lensFstop"].value())
            values.update(preset_extra(group["lensPreset"].value(), group["lensStrength"].value()))
        elif mode == "Traced Lens":
            values = _traced_values(group)
        for knob, value in values.items():
            lo, hi = VALUE_RANGE.get(knob) or EXTRA_RANGE[knob]
            group[knob].setValue(max(lo, min(hi, value)))
    except ValueError as err:                  # PrescriptionError and TraceError are ValueErrors
        message = "<font color='#e08040'>%s: the sliders keep their last values</font>" % err
    group["lensNote"].setValue(message)
    for knob in VALUE_KNOBS:
        group[knob].setEnabled(manual)
    for knob in EXTRA_KNOBS:
        group[knob].setEnabled(mode != "Lens Preset")
    active = {"Lens Preset": LENS_KNOBS, "Traced Lens": TRACED_KNOBS}.get(mode, ())
    for knob in set(LENS_KNOBS) | set(TRACED_KNOBS):
        group[knob].setEnabled(knob in active)
    group["bake"].setEnabled(not manual)


def bake(group):
    group["lensSource"].setValue("Manual")
    apply_source(group)


def _on_knob_changed():
    k = nuke.thisKnob()
    if k is None:
        return
    try:
        node = nuke.thisNode()
        if k.name() == "lensPreset" and k.value() in PRESET_REF:
            focal, fstop = PRESET_REF[k.value()]
            node["lensFocal"].setValue(focal)
            node["lensFstop"].setValue(fstop)
        if k.name() in ("lensSource", "lensPreset", "lensFocal", "lensSensor", "lensFstop", "lensStrength",
                        "customPrescription"):
            apply_source(node)
        if k.name() in ("fsEnable", "fsFrom"):
            sync_depth(node)
    except Exception as err:
        print("Lens Aberrations: could not update the panel: %s" % err)


# -- Create / menu -----------------------------------------------------------------------------------------

def make_lens_aberrations():
    selected = None
    try:
        selected = nuke.selectedNode()
    except ValueError:
        pass
    group = nuke.createNode("Group", inpanel=False)
    group.setName("LensAberrations")
    with group:
        nuke.tcl(build_tcl())
    fmt = selected.format() if selected is not None else nuke.root().format()
    _add_knobs(group, fmt.width(), fmt.height())
    group["label"].setValue("Lens Aberrations")
    group["knobChanged"].setValue("import sid_lens_aberrations\nsid_lens_aberrations._on_knob_changed()\n")
    group["onCreate"].setValue("import sid_lens_aberrations\nsid_lens_aberrations.apply_source(nuke.thisNode())\n"
                               "sid_lens_aberrations.sync_depth(nuke.thisNode())\n")
    apply_source(group)
    sync_depth(group)
    if selected is not None:
        try:
            group.setInput(0, selected)
        except Exception:
            pass
    if nuke.GUI:
        group.showControlPanel()
    return group


def install_menu():
    nuke.menu("Nodes").addMenu("Sid", icon=None).addCommand("Lens Aberrations", make_lens_aberrations)
