# Agent guide

This page is for an LLM agent (or a person working like one) building slides without the
editor. Everything here goes through files and the `xds` CLI. Every command takes `--json`.

> Agents working **in a project** never read this page: they read only the project's `AGENTS.md`
> (from `xds/resources/template/AGENTS.md`) and `xds` output, and stay inside the project folder.
> That file must therefore carry everything here that an agent needs. When you change this page,
> change the template too. `tests/test_project.py` checks it stays self-contained.

---

## 1. The loop

```text
xds guide PROJECT --json      know the numbers for this format before designing
xds layout list --json        start a slide from a layout written in relations (no coordinates)
xds layout apply PROJECT ID --mode new|fill|replace --json
edit project.json             (and screens/, assets/); the 3D in scene.blend (§3)
xds check PROJECT --json      fast: schema, references, the slides' scene names; no browser, no Blender
xds measure PROJECT --json    seconds: real line breaks, heights and stacks, text-only rules; no scene
xds audit PROJECT --json      render (scenes in Blender, cached) + measure + rules → findings with fixes
  look at cache/<hash>/annotated/*.png and contact-sheet.png
xds fix PROJECT --json        apply the findings' structured fixes (`edits`); then read what is left
  apply each remaining finding's `fix` by hand, or record a deliberate exception with a reason
repeat until no errors, then review the warnings
xds export PROJECT --json     writes export/<stamp>/*.png (--pdf: one PDF)
xds export PROJECT --format PRESET --json   the same deck in another format (a target: export/<stamp>-<preset>/)
xds reflow PROJECT --check --json           how well the deck survives other orientations (the fluidity check)
```

Rules of the road:

- Settle the brief before the first render, in one message with a default for each question:
  where it's shown and which way up (an aspect like "4:3" alone doesn't pick a preset), a sketch
  or reference for any composition you can't picture, which lines of copy they love or hate, and
  real photos (the product, and anything a screen shows).
- Read [design rules](./design-rules.md) once. `xds guide` gives the numbers, and `xds rules`
  gives every rule's principle.
- Start each slide from a layout ([layouts](./layouts.md)): `xds layout list` for the intents,
  `xds layout apply PROJECT hero-left --mode new` for a slide after the current one, `--mode
  fill` to re-place the text you already wrote by level. Then change words, not coordinates.
- Pick type sizes from the band defaults first. Change them only for a reason, and prefer a
  `scale` (a factor of the band default) over a px `size`: it holds in every format.
- To ship a deck in another format, don't change the project: `xds export PROJECT --format PRESET`
  renders a **target** (the source reflowed to that preset, under `cache/targets/`) into
  `export/<stamp>-<preset>/`. Run `xds reflow PROJECT --check` first: it reflows to one preset per
  orientation class and lists what breaks; fix a class with a `variants.<class>` override on the
  node (§2), never by moving the source. `xds reflow PROJECT --format PRESET` changes the source
  itself (boxes relative to the margins, sizes to the new bands) when the project really moves.
- Put spacing on the unit scale (`u`, `2u`, `3u`, …) and content inside the margin. Say it with
  relations rather than coordinates ([data models §2.5a](./data-models.md#25a-layout-relations-that-resolve-to-a-box)):
  pin a block's edge to the margin, align it with another block, stack it a gap below (or beside)
  another block, and fit a text box to its text. A related layout survives a format change and
  can't miss the margin by a pixel. Check wrapping with `xds measure` before rendering: a wide
  display face wraps earlier than it looks.
- One message per slide: one top-level text block, one subject.
- Blender owns the 3D. project.json names each slide's Blender scene (`"scene"`); the products,
  set, lights, camera and render settings are in `scene.blend` (§3), never in project.json.
- The audit doesn't judge the product: its light, materials and separation from the set are
  for the eye. Judge the 3D against a photo of the real one, and when tuning its look render one
  slide at a time (`xds render PROJECT --slide s2 --json`), one change per render. A scene renders
  in Blender with its own engine and settings (Cycles: about 10 s for a product on Apple silicon)
  and is cached by the .blend, its linked libraries, the scene name, the size and the screens it
  shows, so text and 2D edits re-render nothing.
- Ask what the product is made of (metal, plastic, 3D print, rubber, glass, and their colors)
  before setting materials, ideally with a photo. A marketing render may show a different product.
- Don't write exceptions to make the audit pass. An exception needs a real artistic reason,
  in words a person would agree with.
- If the editor is open, it reloads your edits immediately. The file is the truth, and unsaved
  editor edits are replaced (see [dataflow §2](./dataflow.md#2-input-an-agent-editing-files)).

---

## 2. Editing `project.json`

The full schema is in [data models](./data-models.md). The most common edits:

```jsonc
// a headline, top-left inside the margin of a 1080×1350 post (m = 64 px ≈ 5.93 %)
{ "id": "h1", "name": "Headline", "layer": "type",
  "box": { "x": 5.93, "y": 4.74, "w": 60, "h": 18 },
  "data": { "text": "Light that\nfollows you", "role": "headline", "group": "intro" } }

// the same headline pinned to the margin: it stays there in every format (box.x/y are then written by the layout)
{ "id": "h1", "name": "Headline", "layer": "type",
  "box": { "x": 5.93, "y": 4.74, "w": 60, "h": 18 },
  "layout": { "pin": { "left": { "to": "margin" }, "top": { "to": "margin" } }, "fit": "text" },
  "data": { "text": "Light that\nfollows you", "role": "headline", "group": "intro" } }

// the subhead, 3 units under the headline's last line, wherever that ends up, left edges shared
{ "id": "sub", "name": "Subhead", "layer": "type",
  "box": { "x": 5.93, "y": 0, "w": 60, "h": 10 },
  "layout": { "stack": { "below": "h1", "gap": 3 }, "align": [{ "node": "h1", "edge": "left" }] },
  "data": { "text": "…", "role": "subhead", "group": "intro" } }

// the logo 2 units right of the headline's ink, pinned to the margin's bottom edge
{ "id": "logo", "layer": "image", "box": { "x": 0, "y": 0, "w": 12, "h": 6 },
  "layout": { "stack": { "rightOf": "h1", "gap": 2 }, "pin": { "bottom": { "to": "margin" } } },
  "data": { "asset": "logo" } }

// a column: the headline, subhead and call to action flow with 3u between them, pinned to the
// margin's top-left (members join with layout.group; their own stacks and aligns are overridden)
"groups": { "intro": { "direction": "column", "gap": 3, "align": "start",
                       "pin": { "left": { "to": "margin" }, "top": { "to": "margin" } } } }
{ "id": "cta", "layer": "type", "box": { "x": 0, "y": 0, "w": 40, "h": 6 },
  "layout": { "group": "intro", "fit": "text" }, "data": { "text": "Pre-order", "role": "cta" } }

// the logo on every slide: a master node (project level, behind each slide's own nodes)
"master": { "nodes": [
  { "id": "logo", "layer": "image", "box": { "x": 0, "y": 0, "w": 12, "h": 6 },
    "layout": { "pin": { "right": { "to": "margin" }, "bottom": { "to": "margin" } } },
    "data": { "asset": "logo" } } ] }
// a slide without it: "master": false   (or the ids to leave off: "master": ["logo"])

// one source, several formats: a variant for an orientation class overrides fields there only
// (portrait | square | landscape | story; a null drops a key, so "layout": null frees the block)
{ "id": "h1", "layer": "type", "box": { "x": 5.93, "y": 4.74, "w": 60, "h": 12 },
  "layout": { "pin": { "left": { "to": "margin" }, "top": { "to": "margin" } } },
  "data": { "text": "Launch day", "role": "headline" },
  "variants": { "landscape": { "box": { "w": 45 }, "data": { "scale": 0.9 } },
                "story": { "layout": { "pin": { "top": { "to": "safe", "offset": 2 } } } } } }

// a whole slide from a layout: `xds layout apply . split-left --mode new --json` writes the column,
// its group and the roles it needs, and reports where to frame the product (`xds layout show` prints it)

// a slide shows a Blender scene: "scene" names it in scene.blend ("blend" picks a file of its own);
// the products are not nodes, only `image` and `type` are
{ "id": "s2", "name": "App", "scene": "s2", "nodes": [ … ] }
```

`box` values are percentages of the format. `xds guide --json` also gives the margin and unit
as percentages, so you don't have to convert by hand.

### 2.0 Expressive type

A poster word (skewed, outlined, extruded, repeated, with ornaments around it) is written as
**treatments on the node**, never baked into an image, so the renderer draws it and the audit
can check it. Declare the project's expression system first, then draw from it:

```jsonc
// brand: the few values every treatment and ornament uses (design-rules §8)
"expression": { "angles": [12], "skews": [12], "strokeWidths": [0.5], "extrudeAngle": 135,
                "ornaments": ["star-4", "star-8", "sparkle"], "maxTreatments": 2 }

// a role at the expressive level: a wide size band, tight leading, no measure
"shout": { "level": "expressive", "font": "Satoshi", "weight": 900, "lineHeight": 0.85 }

// the word: rotated and skewed on the system's angle, with a stacked extrusion behind it
{ "id": "shift", "name": "Shift", "layer": "type",
  "box": { "x": 5.93, "y": 8, "w": 88, "h": 22, "rotation": -12 },
  "data": { "text": "SHIFT", "role": "shout", "skew": 12,
            "extrude": { "depth": 2, "angle": 135 } } }

// an ornament on the 2D layer, stroked at the system's width, 8u across
{ "id": "star", "name": "Star", "layer": "image",
  "box": { "x": 70, "y": 10, "w": 5.93, "h": 4.74 },
  "data": { "shape": "star-8", "stroke": { "width": 0.5 } } }
```

The expression rules check **coherence, not taste**: a second angle, a second skew, a stroke off
the scale, extrusions in two directions, mixed ornament families or too many treatments on one
slide are findings with the nearest system value as the fix. An `expressive` block that is meant
to be read still must not be covered by other text (`EXPRESSIVE_UNREADABLE`); mark it
`decorative` when the word is a graphic. `xds guide` prints the declared system.

### 2.1 The brand logo

The cortextech logos ship with xds in `xds/library/brands/cortextech/` as transparent SVGs. Like the library models, **a project references them and never copies
them**: `xds logo add PROJECT cortextech/full-logomark` registers an `svg` asset with the path
`xds:brands/cortextech/full-logomark.svg`, and an image node places it (`"fit": "contain"`, a box
with the logo's aspect). `xds logo library` lists the logos, their sizes and which background each
is for; `brand.json` in the folder is where that is written. In the studio, **New image… →
Library** registers and places one in a single undo step.

The project template's `AGENTS.md` tells project agents that every slide shows the full logo (mark and
wordmark as one image, never the mark alone or the name as text) and which variant to use, since
they can't read this guide. Only the two `full-logomark` files are listed in `brand.json`; the
`brain-x` mark files stay in the folder but aren't offered.

---

## 3. The scene and its models

Everything 3D is a Blender scene, and **Blender owns it**: the products and how they stand, the
set, the lights, the world, the camera and the render settings. `scene.blend` at the project root
holds one Blender scene per slide; a slide's `"scene"` names the one behind it, and `"blend":
"scenes/<name>.blend"` gives a slide a file of its own. xds renders the scene camera's view at the
format size: an EEVEE preview in the editor, a final with the scene's own engine and settings. The
details are in [scene](./scene.md).

```bash
xds scene list PROJECT --json               # the scene files, their scenes, cameras, screens, the slides using each
xds scene open PROJECT --slide s2           # Blender's window on s2's scene; save there and xds re-renders
xds scene new PROJECT s3 --from s2          # a copy of scene s2 for a new slide; then set its "scene": "s3"
xds scene add-model PROJECT s2 --library iphone-17-pro --name Phone [--screen app-home]   # §3.0
xds scene add-model PROJECT s1 sources/bottle.glb --id bottle --name Bottle               # §3.3
xds scene run PROJECT sources/turn.py [--save]   # any Python with bpy, the file open; what it prints comes back
```

`xds check` reports a slide whose scene isn't in its file (`UNKNOWN_SCENE`) and a screen mesh
showing a screen the project doesn't have (`UNKNOWN_SCREEN`). A slide from `xds layout apply
--mode new` shows the same scene as the slide it came from; give it its own with `xds scene new`.
Blender's conventions: meters, Z up, the floor at `z = 0`, a product's front facing −Y. The camera
is the frame: move or turn it to place the product on the slide. `xds scene run` evaluates every
scene first, so world matrices are current.
If the file is open in Blender while an xds command changes it, use File ▸ Revert there before
saving, or Blender's save overwrites the change.

### 3.0 Library models: devices that ship with xds

xds ships ready-made device models. They already follow the conventions below, their screen mesh
is named `Screen`, and each declares the screen size that fits it. **A project links a library
model; it never copies it**, so every project shows the same device and the files stay with xds.

```bash
uv run xds model library            # what ships, with each model's screen device preset
```

| Library id | Model | Screen device preset | Parts |
| --- | --- | --- | --- |
| `iphone-17-pro` | iPhone 17 Pro, upright | `iphone-17-pro` (402 × 874 @3) | `Body`, `Display`, `Screen` |
| `macbook-pro-14` | MacBook Pro 14″ (M5), lid open ~110° | `macbook` (1512 × 982 @2) | `Base`, `Lid` (`rotateX` −25…110, 110 closes it), `Screen` |

`xds scene add-model PROJECT SCENE --library ID --name NAME [--screen SCREEN]` links the model's
collection from `xds/library/models/<id>/model.blend` and makes a library override of it under an
empty named `NAME` at the origin. Pose the empty, or the parts (the lid about its hinge); the
meshes and materials stay in the library. `xds scene open` also offers the library in Blender's
asset browser as "xds models". `model.blend` is built from `model.glb` and `model.json` on demand
and isn't committed; when a project moves to another machine, its links are pointed at that xds's
copy.

The library models are built from their raw downloads by `scripts/build_library_models.py`
(Blender), which splits out and orients the screen, grounds and centers the model, names and pivots
moving parts, and compresses it. New library models go through the same script.

### 3.1 Conventions for the model

| Convention | Why |
| --- | --- |
| **Real-world meters** (a 33 cl can is about 0.115 m tall) | a Blender scene is in meters; `xds model inspect` warns outside 1 cm – 10 m (`MODEL_UNITS_SUSPECT`) |
| **Y-up** on export (Blender's glTF exporter does this by default with `export_yup=True`) | glTF is Y-up; the importer turns it into Blender's Z-up |
| **Origin at the bottom center**, resting on the floor (Blender: object sits on `z = 0`, origin at its base) | `add-model` puts it at the origin, so it stands on the floor |
| **Apply all transforms** before export (rotation and scale = identity) | poses start from a clean state |
| **Principled BSDF materials only**: base color, metallic, roughness, normal, emission, alpha, transmission | these map 1:1 to glTF PBR; procedural node trees do not export and must be **baked** to textures |
| **Textures packed** into the GLB, ≤ 2048 px | one file, no missing textures |
| **Reasonable size**: ≤ 20 MB, ≤ 500 k triangles | quick to import and render |
| **Front of the product faces +Z** (Blender −Y) | it faces a camera on −Y, where a scene's camera usually sits |
| **Moving parts are separate, named objects, parented in a hierarchy, with each origin on its joint** (a lid's origin on its hinge line) | a part turns about its own origin; a wrong origin swings it around the wrong point |
| **Optional joint limits** as custom properties on the part, exported with `export_extras=True`: `xds.limits = {"rotateX": [-110, 0]}` | `xds model inspect` lists them with the parts |
| **A device screen is its own mesh named `Screen`** (or `Screen.*`), with UVs filling 0–1 the right way up and the display's aspect ratio | a [screen](#4-device-screens) is mapped onto it as a texture |

**Materials render as imported.** `add-model` imports the GLB into the scene as it is (only lights
and cameras are dropped; the scene has its own), so the realism has to be in the file, or set
afterwards in Blender like any material:

- `metallic` is **1 for metal, 0 for everything else** (plastic, 3D prints, rubber, silicone).
  In-between values look like neither.
- **Metal shows only what it reflects**: the scene's lights and world. Very dark metal reads as a
  flat hole: give black anodized metal a charcoal base color (around linear 0.2) with roughness
  around 0.5.
- **Black plastic** stays near black (linear around 0.02); a gray base color reads as gray. Its
  shape comes from a low-ish roughness (around 0.3), so faces toward the light pick up a sheen.

**CAD exports** (STEP/URDF/STL turned into GLB) are built for manufacturing, not rendering.
Prepare them in Blender first:

- **Merge by distance first.** CAD meshes often come unwelded, and nothing else (bevels, smooth
  shading, separating parts) works until they're welded.
- **Split parts that need different materials** (a servo fused into its bracket), or assign
  materials per face.
- **Round the hard edges** (Bevel modifier, about 0.5 mm at real scale, limited by angle, with
  harden normals) and add **surface detail** (UVs plus a fine normal or roughness texture).
  Razor-sharp, perfectly smooth surfaces look "rendered", dark parts most. Export with
  `export_apply=True` so the bevel is baked in.

### 3.2 Exporting headlessly from Blender

```bash
blender -b sources/bottle.blend --python-expr "
import bpy
bpy.ops.export_scene.gltf(
    filepath='sources/bottle.glb', export_format='GLB',
    export_yup=True, export_apply=True, export_texcoords=True, export_normals=True,
    export_materials='EXPORT', export_extras=True, use_selection=False)
"
```

Keep `.blend` files and scripts in the project's `sources/` folder (XDS ignores it) or anywhere
outside the project.

### 3.3 Adding it to a scene

```bash
uv run xds scene add-model ~/xd-projects/launch s1 sources/bottle.glb --id bottle --name Bottle
```

This one command:

0. **converts** the file if needed. It keeps the original in `sources/`:
   - `.gltf` (+ `.bin` + textures) is packed into one `.glb` with `@gltf-transform/cli copy`, which
     changes nothing else;
   - `.dae` (Collada) is refused: Blender dropped Collada in version 5. Export glTF from the
     source tool (Blender 4.x still imports `.dae` and exports `.glb`);
1. **inspects** the GLB (`xds/models3d.py`, standard library only: it reads the GLB header and
   JSON chunk): glTF 2.0, required extensions supported, bounds from the `POSITION` accessors'
   `min`/`max`;
2. **normalizes** it when asked: `--height M` (or `--scale F`) scales it to its real height,
   `--front back|left|right|up|down` turns its front to +Z, and either one (or `--ground` alone)
   puts the origin at the bottom center. The scene's roots are wrapped in one unnamed node with
   that transform (`models3d.normalize`: the GLB's JSON chunk is rewritten, the binary chunk is
   untouched), so parts, clips and compression survive. The command prints the model's size: check
   it against the real product. A 6.6 m doorbell is within the 1 cm – 10 m that
   `MODEL_UNITS_SUSPECT` accepts, but it makes every pose a calculation;
3. **warns** about convention breaks: `MODEL_UNITS_SUSPECT` (bounds < 1 cm or > 10 m),
   `MODEL_NOT_GROUNDED` (min y not ≈ 0), `MODEL_OFF_CENTER` (x/z center far from the origin),
   `MODEL_HEAVY` (size or triangle count), `MODEL_UNSUPPORTED_EXTENSION`,
   `MODEL_DUPLICATE_PART_NAMES` (parts must have unique names to be addressable);
4. **copies** it to `assets/models/bottle.glb` (project.json doesn't list it: its asset kinds are
   `image` and `svg`);
5. **imports** it into scene `s1` under an empty named `Bottle` at the origin, dropping its lights
   and cameras.

`xds model inspect FILE --json` runs steps 0, 1 and 3 without changing the project. It also lists the
model's **parts** (the node tree with names, pivots and limits), its **animation clips** with
durations, and any **screen meshes** with their aspect ratio and a recommended screen size.
`--replace` overwrites `assets/models/<id>.glb`; scenes that imported the old file keep their copy
until you import it again.

### 3.4 Posing

Pose a model in its scene: move, turn and scale the empty `add-model` made, and turn a part about
its own origin (the MacBook's `Lid` about its hinge). Set pieces (a podium, a plinth, a floor disc)
are ordinary Blender objects. Do it in Blender (`xds scene open`) or with a script, one change per
run, then render the slide and look:

```python
# sources/turn.py: xds scene run PROJECT sources/turn.py --save
import math, bpy
bpy.data.scenes["s1"].objects["Laptop"].rotation_euler.z += math.radians(-20)
```

Without `--save` the script runs and nothing is written; `print` to read the scene (objects, their
bounds, the camera).

---

## 4. Device screens

Device models (a phone, a laptop) are fixed assets. The UI on their screens is a small HTML page
that you write. XDS renders the page to an image and maps it onto the device's screen mesh, unlit,
so the colors stay exact.

### 4.0 Recipe: an app UI on the iPhone (or MacBook)

```bash
P=~/xd-projects/launch
uv run xds screen add $P app-home --device iphone-17-pro        # 1. the screen page, sized for the model
#                                                                 2. write screens/app-home/index.html (§4.3–4.4)
uv run xds screen render $P app-home                             # 3. look at it flat
uv run xds scene add-model $P s2 --library iphone-17-pro --name Phone --screen app-home   # 4. the phone, showing it
uv run xds render $P                                             # 5. look at the slide
```

Step 4 links the phone into scene `s2` and sets `xds_screen` to `app-home` on its `Screen` mesh
(§4.2). For the laptop use `--device macbook` and `--library macbook-pro-14`. A product shot and an
app shot are just different slides: one slide's scene shows the product model, the next the phone.

### 4.1 Create a screen

```bash
uv run xds screen add ~/xd-projects/launch app-home --device iphone   # or: --width 393 --height 852 --scale 3
```

This creates `screens/app-home/index.html` from the starter and registers it in `project.screens`.
The `--device` presets set the logical size, scale and safe area:

| Device preset | Logical size | Scale | Safe area (top / bottom) |
| --- | --- | --- | --- |
| `iphone` (6.1″ Pro) | 393 × 852 | 3 | 59 / 34 |
| `iphone-17-pro` (library model) | 402 × 874 | 3 | 62 / 34 |
| `iphone-max` | 430 × 932 | 3 | 59 / 34 |
| `android` | 412 × 915 | 2.625 | 24 / 24 |
| `ipad` | 820 × 1180 | 2 | 24 / 20 |
| `macbook` (14″) | 1512 × 982 | 2 | 32 (menu bar) / 0 |
| `desktop` | 1440 × 900 | 2 | 0 / 0 |

Treat these as starting values and check them against the device model you were given:
`xds model inspect` prints the screen mesh's aspect ratio and a recommended screen size.

`--landscape` (or `--landscape right`) makes a landscape page for a device on its side: the
preset's size swapped (874 × 402), the safe area on both sides and the bottom, no status bar.
Design it upright; the page is drawn upright on the portrait screen mesh once you turn the device
in its Blender scene a quarter turn counter-clockwise as the camera sees it, so its top is on the
left (for `right`, the other way round).

For pictures inside a screen (a camera frame with boxes around what it detected),
`xds grid PROJECT screens/<id>/photo.jpg` writes a copy with a labeled % grid to read positions
from.

### 4.2 Put it on a device

A mesh shows a screen when its Blender object has the custom property `xds_screen` set to the
screen id (Object properties ▸ Custom Properties). `--screen` sets it; by hand or in a script:

```python
bpy.data.scenes["s3"].objects["Screen.001"]["xds_screen"] = "settings"
```

`xds scene list` names each scene's screen meshes. Different slides can show different screens on
the same device.

### 4.3 Writing the UI: toolkit

Screens are plain HTML, rendered offline. No React and no build step to set up. The toolkit is
provided by the workspace and compiled by `xds` at render time:

| Library | Why |
| --- | --- |
| **Tailwind CSS v4** | utility classes; only the classes you use are compiled |
| **Basecoat UI** | shadcn/ui-style components (buttons, cards, inputs, tabs, badges, tables) as plain HTML + Tailwind, no React |
| **Lucide icons** (`lucide-static`) | write `<i data-lucide="bell"></i>`; replaced with the inline SVG at render time |
| The project's fonts (`xds fonts fetch`) | the brand fonts, so the UI matches the slide's type |

The page receives CSS variables `--safe-top/right/bottom/left` from the screen's `safeArea`, and
`data-device="iphone"` on `<html>`. `--font-sans` is the project's body-role font. Partials are
included with `<xds-include src="status-bar"></xds-include>`, which is replaced with
`screens/<id>/partials/status-bar.html` (falling back to the starter's copy). The project's fonts
(including `xds:` library fonts) and relative URLs resolve locally; any other network request is blocked, so a screen
renders the same offline.

`--screen` marks a model's screen meshes: a library model's are those its `model.json` lists; in
your own model, a mesh whose name, before any `.suffix`, ends in "screen" (`Screen`, `Screen.001`,
`CoverScreen`). It needs UVs (`TEXCOORD_0`); `xds model inspect` warns `MODEL_SCREEN_NO_UV` when
they are missing.

### 4.4 Rules for convincing UI

- **Design at the logical size** (393 px wide for a phone), not the texture size. Use the device's
  real type scale: phone body 15–17 px, titles 28–34 px, tap targets ≥ 44 px.
- **The screen is the product in use, not a second slide.** The slide's text is the brand talking
  to the viewer and makes the claim; the screen is the app talking to its owner, with labels,
  values, states and actions about their things, and shows the evidence. Never put the slide's
  message, or a paraphrase of it, on the screen.
- **Would the product team ship this string?** No "we/us/our" from the company, no taglines or
  explainer cards, no rows about what the product doesn't do or doesn't charge ("Monthly fee:
  None"), no company entry in the owner's data. Show the point through the moment in the app
  where it's visibly true, or through what isn't there (no cloud plan, no upgrade banner).
- **Use real content.** Plausible names, numbers, dates and times for this product and this
  person, never lorem ipsum.
- **Include the system chrome**: the starter has a status bar (time, signal, battery) and a home
  indicator partial. Respect `--safe-top`/`--safe-bottom`.
- **One clear screen state**: one primary action, a visible hierarchy, and brand colors for the
  accents only.
- **Large and simple beats dense.** On the slide, the phone screen is maybe 25 % of the canvas
  width, so 13 px UI text becomes tiny. Pick a screen whose own content is big (a number the app
  really leads with, a title, few rows) rather than shrinking a dense one; big type is not a
  license for statement cards. Check it on the rendered slide: if the body text can't be read
  there, enlarge the device or simplify the screen.
- Check it flat first: `xds screen render PROJECT app-home` writes the PNG so you can look at it
  before checking it on the device with `xds audit`.

---

## 5. Light and the set

The set (floor, wall, sweep, background color), the lights and the world are ordinary Blender
objects and settings in each scene; a new project's scene is a paper-colored studio with soft area
lights. Change them in Blender or with `xds scene run`, like anything else in the scene
([scene](./scene.md)). The project template's `AGENTS.md` (§5.5) gives project agents the rules
of thumb for predicting a change.

---

## 6. Reading a finding

```json
{ "rule": "LOW_CONTRAST", "severity": "error", "slideId": "s2", "nodes": ["price"],
  "message": "'Price' reads at Lc 38 over the gradient; headline-sized text needs Lc ≥ 45.",
  "measured": { "lc": 38.2, "displayedPx": 25 }, "expected": { "lcMin": 45 },
  "fix": "Set data.color to 'ink' (Lc 71 here), or move the block to y ≤ 40 % where the wall is lighter.",
  "edits": [{ "slideId": "s2", "nodeId": "price", "path": "data.color", "value": "ink" }],
  "principle": "Text must stand out from the pixels behind it, at its weakest point." }
```

`edits` is the fix as field writes, when the fix is one value: `xds fix . --json` applies them all
(errors and warnings; `--dry-run` to look first, `--rule` or `--slide` to narrow), validates, and
writes project.json once. A finding without `edits` is advice: apply it by hand. Then re-run
`xds audit`. Don't chase `info` findings unless the slide is otherwise done.
