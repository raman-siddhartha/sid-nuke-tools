Sid Nuke Tools
==============

Contents
--------
sid_nuke_tools/            the plugin folder (copy this into Nuke)
  init.py                  puts the tool folders below on Nuke's plugin path
  menu.py                  registers every tool under Nodes > Sid
  match/                   sidee_cc.py - Neutralize, Match Black,
                           Match White, Match Colour
  edge/                    sid_alpha_edge.py - Alpha Edge
                           sid_edge_extend.py - Edge Extend Blur
                           sid_light_wrap.py - Light Wrap
  lens_flare/              sid_lens_flare.py - Lens Flare, with its helpers
                           sid_lens_optics.py, sid_flare_elements.py,
                           sid_flare_dirt.py, sid_flare_inputs.py and
                           sid_flare_presets.py (keep them together)
  connect/                 connect_node.py - Connect node: a live pointer to
                           another node, with Favourites panel
  focus/                   sid_focus_breathing.py - Focus Breathing
  lens_aberrations/        sid_lens_aberrations.py - Lens Aberrations (needs
                           sid_lens_optics.py from lens_flare/)
docs/                      design specs and plans

Install
-------
1. Copy the sid_nuke_tools folder into your Nuke user directory (usually
   ~/.nuke), or into any folder on NUKE_PATH.
2. Add this line to the init.py in that same directory (create the file if
   it does not exist):

       nuke.pluginAddPath('sid_nuke_tools')

   If the folder is somewhere else, give the full path instead.
3. Restart Nuke. Nodes > Sid will list all the tools. There is no menu.py to
   merge: Nuke loads the one inside sid_nuke_tools by itself.

Upgrading from the old flat layout: delete the old sid_*.py files,
connect_node.py and the Sid lines of menu.py from ~/.nuke first, otherwise the
old copies are found before the new ones.

Connect Node (connect_node.py)
-----------------------------
A Connect node is a live, named pointer to another node. Connecting a node
makes a parent (plate_parent, attached to the source) and a child (plate_child,
plate_child1 ...) you can drop anywhere in the graph. A parent and all of its
children share one UUID. Each node keeps its target in saved knobs and re-wires
itself from them whenever anything changes, a paste or a load included, so a
copied child finds its parent again (by name, then by UUID if the parent was
renamed). Sources that are 3D (Camera, Axis, Card ...) get
round Dot nodes; the tile colour mixes the role colour with the source's.

Ctrl+Tab opens Quick Connect in two columns. Left: type a name and press
Enter to connect the selected node (or pick an existing Connect to add a
child, placed where the mouse is). Right: the other Connect actions. Tab
switches column. Registered by menu.py as Nodes > Sid > Connect.

- Create Child and Add to Favourites buttons on every Connect node.
- A Connect node that has a wire never loses it: if the saved source name no
  longer matches (the source was renamed), the name follows the wire. A node
  with no source shows NOT CONNECTED in bold on a red tile, and a render stops
  with an error naming every unwired Connect node. For the farm, init.py (the
  repo's, or yours) must import connect_node and call
  connect_node.install_render_check().
- Check All Connect Nodes (top of the Ctrl+Tab right column, bold; Shift+Alt+C) lists every Connect node that has
  no source, in the script and inside Groups. The render check only looks at nodes
  that carry all of Connect's own identity knobs and never stops a render on an
  error of its own.
- List All Connects: one group per parent with its children below; Broken
  Nodes filters it; Repair Selected / Repair All Broken re-wire a child to the
  parent with its UUID.
- Tidy (Shift+Alt+T) works on any selected nodes: align them on a row and / or a column,
  space them with equal gaps between the first and last, never overlap, and
  optionally wrap them in a Backdrop (each Read gets its own, titled with the
  version in its file path, e.g. v003; every Backdrop is at least 3x the width and
  2x the height of what it wraps and is drawn over the other Backdrops; Backdrops
  are spaced so they never overlap, and a Read already inside a Backdrop only gets
  one if you ask). Select Backdrops to tidy the nodes inside each (they stay in their own
  Backdrop); each is resized to fit, then the Backdrops are aligned and spaced as units.
  Live Preview (off by default) shows the result, Backdrops included, while you change options. Open Source Properties opens the
  properties of any selected node (a Connect opens its real source).
- Maintenance > Update Old Connect Nodes brings nodes made by earlier versions
  up to date (run it once on an old script).
- Favourites panel: a tree with each Connect parent and its favourited children
  nested below it ("instance 3 of 5"), plain nodes beside them. Add Child and
  Duplicate make another child of a Connect favourite, Connect makes the
  parent / child pair for a plain node, and Auto zooms to a row as you pick it.
  Stored by UUID in ~/.nuke/sid_favourites.json.
- A copy of a parent pasted into a graph that still has the original becomes
  another child of it (a parent pasted into a script without it stays a parent).
You can also paste the file into the Script Editor to open the same popup.

Match Tools (sidee_cc.py)
---------------------------------
Each node takes Source (input 0), Target (input 1), and an optional
Mask (input 2).

- Neutralize    : matches Source's tonal bands to Target's band
                   mean/stddev.
- Match Black    : two-point affine solve pinned at white, matching
                   Source's dark point to Target's.
- Match White    : two-point affine solve pinned at black, matching
                   Source's bright point to Target's.
- Match Colour   : per-channel quantile/histogram match of Source to
                   Target.

Common controls on all four:
- Mode (Live/Locked): Live re-samples automatically when inputs or
  key knobs change; Locked only updates when you click Set Reference.
- Analyze: re-runs the match now.
- Reference Frame + Set Reference: pick a specific frame of Target to
  lock onto.
- Reset: clears the current match back to neutral.
- Mask Applies To (Target/Source/Both): when a Mask is connected,
  restricts which side's sampling is weighted by the mask.
- View Mask: swaps the Output to show the raw Mask input, for
  checking coverage.
- Clamp (Min/Max per channel, plus an All multiplier): limits the
  corrected output range.
- Range: shows the lowest/highest sampled values on the node.

Neutralize and Match Colour also have a Preserve Saturation toggle
(off by default). With it off, both match per channel exactly as
before. With it on, brightness and saturation-strength are matched as
two separate quantities, which stays correct even when Target has had
its Saturation or Gamma adjusted after the original grade.

Alpha Edge (sid_alpha_edge.py)
-------------------------------
Alpha-only processor - grow/shrink (in sub-pixel 0.1 px steps), edge smoothing, contrast, and
blur. Takes a Mask input and a Mix slider for standard masked/partial
application.


Edge Extend Blur (sid_edge_extend.py)
--------------------------------------
Cleans the RGB edge of a keyed or rotoed element so it blends into a new
background without a dark or bright rim. Alpha is never changed.
Inputs: Source, Sample, Mask, Omit.
- Method: Clean Core Extend, Eroded Inner Ring Sample, or Dark / Bright
  Fringe Kill Only.
- Clean Bias, Clear Dark / Clear White and All-Edge Strength set how much of
  a contaminated edge is replaced. Edge Blend feathers where the cleaned
  zone meets the original.
- Recover Grain + Grain Softness bring the original texture back, no blur.
- Use Sample (checkbox): draw an area on the Sample input and its colour is
  mixed over Clean Core only inside that area (a KeyMix).
- Omit: connect an alpha to skip the edge clean there.
- Show Edge Matte (checkbox) shows the treated band. Edge Blur is a final
  colour-only blur in 0.1 steps.
- Premult Input / Output are off by default.

Light Wrap (sid_light_wrap.py)
---------------------------------
Light wrap that follows the shape of the foreground, built on normals.
Inputs: FG, BG, Mask, Normals (optional).
- Normals cover the whole FG. Normal Source: Alpha Dome (silhouette only),
  Image Detail + Dome (default: the FG's own luminance, bright = raised, adds
  the surface detail) or Image Detail Only. Normal Blur, Normal Smooth,
  Normal Height, Detail Strength, Detail Smoothing, Flip Normals and
  Normal Strength adjust them; View Normals shows them as colour.
- The wrap colour is the diffuse BG picked up along the normal (BG Reach).
- Coverage: Edge Only (Edge Width), Grow Inwards (Wrap Depth) or Whole
  Object. Controls that do nothing in the current mode are greyed out.
  Wrap Softness smooths where the wrap ends.
- Relight (checkbox): the same normals light the FG with a direction,
  elevation, colour, intensity, softness and ambient; the wrap is applied on
  top of the relit FG.
- Output Mode: FG Only, FG Over BG, LightWrap Only (solo on black) or
  Normals (raw, -1..1 float RGB with the FG alpha, for use in other relight
  setups). Use Normals Input swaps in a normal map of your own (encoded 0..1
  or raw -1..1, green = up).
- Blend Modes: Add, Screen, SoftLight, BG Bleed. Premult Input / Output are
  off by default.
- The normals come from the alpha and the image luminance, not true depth;
  a real normal map on the Normals input is more accurate.

Lens Flare (sid_lens_flare.py + sid_lens_optics.py + the sid_flare_*.py files)
--------------------------------------------------------------------------------
An image-driven, physically traced lens flare. Every highlight in the
plate flares. Ghosts come from tracing light through a real lens
prescription: each reflection between two glass surfaces gives a ghost
whose position, flip, size, coating colour and colour fringing are
computed, then the highlights are convolved with the actual aperture
shape. Also: diffraction starburst (spike count follows the blades:
even n gives n spikes, odd n gives 2n) and veiling glare.

- Lens: 50mm f/2 double-Gauss, 24mm f/2.8 retrofocus, 85mm f/1.8, or
  paste a Custom prescription (radius thickness n_d V_d coated, plus
  one "STOP semi_diameter thickness" row, the stop in air). Errors
  show in the Status line and keep the previous solve.
- Source Gain is in stops (default 12): real light sources are far
  brighter than a clipped plate.
- F-Stop, Ghost Count and Coatings re-trace the lens and cannot be
  animated.
- Flare Resolution Half (default) renders about 4x faster than Full.
- Output: Flare over Plate, Flare Only, Highlights, Aperture.
- Preset row (Lens tab): four built-in looks (Clean Prime, Vintage
  Uncoated, Anamorphic Sci-Fi, Sun Flare) plus your own, which are saved
  as JSON files in ~/.nuke/sid_flare_presets. Applying a preset re-traces
  the lens once.
- Squeeze (Aperture section, up to 2x) stretches the aperture-shaped
  ghosts, Iris, Multi-Iris, Caustic and Ring / Halo (Light) into ovals
  the way an anamorphic lens does; above 1x the first Streak gets a blue
  default.

Lens Flare panel tabs
- Lens: lens, F-Stop, sensor, source threshold/gain, aperture, output.
  Overscan % (default 25) pads the working canvas so shapes are not
  cropped at the frame edge and light does not wrap across it.
- Ghosts & Glare: Master (Intensity, Saturation, Tint, Flicker Amount /
  Speed / Seed), then Ghosts,
  Starburst and Veiling Glare, each with its
  own on/off switch. Starburst shape: Length (plate px at f/4, no
  minimum), Thickness, Falloff (1 soft tail, 2 Gaussian, higher = hard
  needle), Rotation, Chromatic Spread, Irregularity + Seed.
- Elements: Optical Centre, Hotspot Radius, then the elements, all off
  by default. Each has Enable, Intensity, Tint, Offset and Source:
    All highlights - every bright pixel drives the element.
    Hotspot        - one point per light (found every frame with native
                     nodes; set Hotspot Radius to at least the radius of
                     your biggest light). Keeps rays crisp on big lights.
  Centred on each light (they follow the light, not the optical centre):
    Streak      anamorphic streak (Length, Thickness, Angle, Falloff)
    Spike Ball  many thin random rays (Rays, Length, Variation, Seed)
    Shimmer     flickering fine rays (Rays, Length, Speed, Seed)
    Sparkle     small twinkling star (Points 4/6/8, Size, Twinkle Speed)
    Glint       intense core + cross spikes (Size, Spike Length, Angle)
    Bloom       soft multi-scale glow (Size, Falloff)
  Along the flare axis (move with both the light and the Optical Centre;
  Position: 1 = at the light, 0 = optical centre, -1 = mirror point):
    Iris        one aperture-shaped ghost (follows Blades/Roundness)
    Multi-Iris  up to 8 aperture ghosts spread along the axis
    Rings       up to 4 thin circular ghosts
    Caustic     ghost with a bright cusped edge
  Ring / Halo (Rainbow Ring, Ring / Halo, Orbis / Orbital flare):
    Centre = Optical Centre: a ring around the optical centre, lit from
    the side facing the light (Arc 0 = evenly lit, 1 = facing arc only).
    Centre = Light: a halo ring around each light.
  Fixed to the glass / frame:
    Lens Orbs        dust on the front glass that lights up near a light
    Overscreen Wash  frame-wide veil that lifts the blacks (Spread, Bias)
  Ring colour (Ghosts, Iris, Multi-Iris, Rings, Caustic, Ring / Halo):
    Colour Mode Tint / Spectrum (rainbow: violet inside, red outside) /
    Ramp (4 colour stops), Colour Width, Light Colour (1 = take the
    light's colour), Noise + Noise Scale + Noise Speed.
  Use Offset (per element, off by default) shows that element's Offset
  handle and moves it in plate px on top of its physical position; the
  handles of elements you are not moving stay hidden.

Lens Dirt (Dirt tab)
  Dirt on the lens, lit by the flare: the flare and the bright highlights
  are blurred (Spread, Response) and multiplied by the dirt, so dirt only
  shows where light hits it. Added before Master.
  - Source: Procedural or Input texture (Fill / Fit). Connecting the Dirt
    input appears when Input texture is chosen.
  - Procedural layers, each with its own Enable (all off), Amount, Count,
    Size, Softness, Variation and Use Breakup: Specks, Smudges, Floaters,
    Fibres, Scratches, Fingerprint.
  - Placement: All over, Centre, Edges or Mask (plus Invert). The DirtMask
    input appears when Mask is chosen.
  - Breakup and Internal Breakup: fractal noise with Type, Size, Z,
    Octaves, Lacunarity, Gain, Gamma, Translate; a global Softness.

Custom shape inputs (Lens Flare)
  Optional inputs that exist only while chosen, so the node has no unused
  pipes. Connect an image and its shape is used instead of the procedural
  one; unconnected = procedural (a Status line says so).
  - Caustic: Caustic Shape = Input.
  - Ring: Rings or Ring / Halo Shape = Input.
  - Aperture: Aperture Shape = Input (ghosts, Iris, Multi-Iris).
  Image kernels are centred on the pixel and keep their colour balance.

Line elements (Streak, Spike Ball, Shimmer, Sparkle, Glint)
  Thickness and Softness use an exact coverage profile, so thin lines do
  not vanish. Multi-Streak: up to 8 streaks (Streak Count with + / -
  buttons), each slot with its own settings and offset. Shimmer has a
  Speed for the flicker.

Lens Aberrations (sid_lens_aberrations.py)
------------------------------------------
Adds the flaws of a real lens to a clean image. Inputs: Source, Mask, and a
Depth input that appears when Focus Shift takes its distance from Depth.
Every new amount defaults to 0, so a fresh node passes the image through.

- Source: Manual (set every slider), Lens Preset (three lenses, the values
  are filled in and greyed; Bake to Manual unlocks them) or Traced Lens
  (a prescription is traced through the glass and the sliders are fitted;
  Custom takes your own table, a bad table shows a message and changes
  nothing).
- Distortion, Chromatic Aberration (lateral, plus Longitudinal CA as a red
  and blue blur), Vignette, Overscan and Mix.
- Focus tab: Spherical Aberration (glow round a sharp core), Field Curvature
  (blur growing to the corners), Focus Shift (Fixed distances, or from a Depth
  input: the depth value is read from the red channel) and Max Blur.
- Coma and Diffraction tab: Coma (a tail pointing away from the centre) and
  Diffraction softness from F-number and sensor width.
- Output shows Result, Distortion Map, CA Difference, Vignette Matte or Blur
  Map.

Focus Breathing (sid_focus_breathing.py)
----------------------------------------
Makes an element swell the way a plate does on a rack focus, so an added
element (a sign on a tower, for example) follows the far element when it
balloons. Source (input 0); Mask, Bokeh and Depth are optional inputs.

- Focus: 0 = at rest, 1 = fully racked. Keyframe it along the rack.
- Focus Curve: Focus is raised to this power (1 = linear).
- Pivot / Radius: the centre of the bulge and where it fades to nothing.
- Bulge Width / Bulge Height: how much the centre is magnified along each axis
  at Focus 1. Negative values squeeze.
- Output > Bulge Map shows the read displacement (0.5 grey = none).
- Output > Overlay draws over the result: a grid bent by the bulge (its width,
  height and fade), the radius ring and pivot cross, and a rack graph of Focus
  over the frame range in the corner.

Defocus tab: Blur Drive = Focus (blur = Blur Size x Focus) or Distance (blur from
Focus Distance and Element Distance). Bokeh Shape: Disc, Polygon (Blades, Blade
Rotation), Anamorphic Oval (Oval Stretch) or Custom Image (the Bokeh input). A
Depth input with Use Depth Input sets the blur per pixel (Distance drive only).
Inputs: Source, Mask, Bokeh, Depth. Every value can be animated.
