# Working in this XDS project

This folder is an XDS project: social-media slides made of three layers, back to front: the
**scene** (a Blender scene: the products, their set, lights and camera), 2D images and drawn
ornaments, and text (drawn by the browser), exported as PNG. You edit the files; the `xds`
command renders, checks, audits and exports them. **Blender owns the scene**: everything 3D lives
in `scene.blend`, and project.json only names which scene each slide shows (§5). A layout is said with **relations** (a
block pinned to the margin, stacked a gap under another, a column that flows), not coordinates,
so the same slide is right in every format (§4.4).

**Everything you need is in this file and in `xds` output.** Stay inside this project folder. Run
`xds` commands (all take `--json`), but never read or edit files outside the project. Device
models, the brand logos and fonts belong to xds and are referenced with `xds:` paths. You don't
need to look at them, and you must never copy them in.

If the XDS editor is open, it reloads your edits as soon as you save. The file on disk is the
truth.

---

## Before you start: settle the brief

A question asked up front costs one message; a wrong guess costs several render rounds. Read the
brief once for these gaps and ask about all of them **in one message**, each with your default
answer so a quick "yes" is enough:

- **Where it's shown, and which way up.** That picks the format preset (`xds formats`), which sets
  the type sizes and contrast the audit expects. An aspect ratio alone is ambiguous: "4:3" may be
  1440 × 1080 landscape or 1080 × 1440 portrait (`instagram-portrait-3x4`).
- **Compositions you can't picture with certainty** ("the products looking outwards from the
  viewer", "the phone in front of the door"): ask for a 10-second sketch or a reference image.
- **The copy.** If you're asked to write lines, offer a few options per slide and ask which lines
  they love and which they hate before you lay them out.
- **Real material** (§3, §6): what the product is made of, ideally a photo, and real photos for
  anything a screen shows (a doorbell's camera view needs a real porch photo, not a stock cat).

## 1. Files

| Path | What it is |
| --- | --- |
| `project.json` | the 2D design: format, brand, slides, their text and images, and each slide's scene name |
| `scene.blend` | the 3D: one Blender scene per slide (products, set, lights, camera, render settings), §5 |
| `scenes/*.blend` | optional: a slide's own scene file, when it shouldn't share `scene.blend` |
| `screens/<id>/index.html` | UI pages shown on device screens, see §6 |
| `assets/` | images, and the 3D model files you brought in yourself (§5.4) |
| `sources/` | yours: scripts, originals, other `.blend` files. XDS ignores it |
| `cache/`, `export/`, `.migrate-backup/`, `.snapshots/` | generated; never edit (`.snapshots/` holds restorable copies: `xds snapshot . --list`) |

## 2. The loop

```bash
xds guide . --json      # the numbers for this format: margin, spacing unit, type sizes. Read first.
xds layout list --json  # slide layouts written in relations (no coordinates); `xds layout show ID` for one
xds layout apply . ID --mode new --json   # a slide after the first from it (fill: re-place your text by level)
# edit project.json / screens
xds check . --json      # fast: schema, references, the slides' scene names (no browser)
xds measure . --json    # seconds, no scene: where each text block lands (lines, heights, stacks) + text checks
xds render . --json     # slide PNGs + cache/<hash>/contact-sheet.png. Look at them.
xds audit . --json      # render + measure + design rules → findings, each with a `fix`
#   look at cache/<hash>/annotated/*.png
xds fix . --json        # apply the findings' structured fixes (`edits`: positions, sizes, gaps); --dry-run to look first
xds export . --json     # writes export/<stamp>/*.png (refuses while audit errors are open)
xds export . --pdf --json   # the deck as one PDF instead, a page per slide (LinkedIn carousel)
xds export . --format PRESET --json   # the same deck in another format (export/<stamp>-<preset>/; the source is untouched)
xds reflow . --check --json           # how the deck survives other orientations; fix a class with a node's variants.<class>
xds snapshot . --label "before the rewrite" --json   # a restorable copy of the sources (.snapshots/)
xds restore . ID --json     # put one back; the state before is snapshotted first
```

- Fix every audit **error**, then review the **warnings**. Ignore `info` until the slide is done.
- **The audit doesn't judge the product.** Its rules are about text, images, spacing and
  composition; how the product looks (its light, its materials, how it stands out from the
  set) is yours to judge by eye: crop the product and compare it with a photo of the real one.
- **The scene renders in Blender**, with the scene's own engine and settings (Cycles: about
  10 s per slide with a product). Each render is cached by the scene file and the screens it
  shows, so editing text, images or relations re-renders nothing, and saving the .blend renders
  again only what it changed. When tuning a product's look, render one slide at a time
  (`xds render . --slide s2 --json`) and change one thing per render.
- **Don't guess where text wraps.** Fonts differ in width (a wide display face wraps much earlier
  than you'd think). `xds measure` lays out the text alone, without the scene, and
  reports each block's real lines, its ink top and bottom, the `box.h` it needs (`fitH`), widows,
  and the text-only audit findings. Get the text right with it, then render. Pin, stack and
  align blocks (§4.4) instead of computing positions.
- **Before a big rewrite**, `xds snapshot . --label "…"`. A save that changes the format, adds or
  removes a slide or changes many nodes snapshots on its own; `xds snapshot . --list` shows them
  and `xds restore . ID` puts one back (the state before is snapshotted first).
- `xds grid . FILE` writes a copy of an image (a photo, a rendered slide) with a labeled % grid, so
  you can read positions off it: where the cat is in a camera frame, where the product's edge is.
- `xds rules` explains every rule and its principle; `xds formats` lists the formats.
- Don't add exceptions just to pass the audit. An exception needs a real artistic reason that a
  person would agree with: `"exceptions": [{ "rule": "RULE_ID", "reason": "…" }]` on the node
  (or on the slide for composition rules).

A finding looks like this. Apply its `fix` and audit again:

```json
{ "rule": "LOW_CONTRAST", "severity": "error", "slideId": "s2", "nodes": ["price"],
  "message": "'Price' reads at Lc 38 over the gradient; headline-sized text needs Lc ≥ 45.",
  "fix": "Set data.color to 'ink' (Lc 71 here), or move the block to y ≤ 40 %." }
```

## 3. Design rules of thumb

- **One message and one subject per slide.** One top-level text block; supporting text is
  clearly smaller.
- **Type sizes come from levels.** Every role belongs to a level: `expressive`, `display`,
  `headline`, `subhead`, `body` or `caption`. Each level has a size range for this format, and
  `xds guide` prints them. Start at the level's default and change it only for a reason, as a
  `scale` of the default (1.2 = a fifth larger) rather than a px `size`, so it holds in every
  format. Two sizes on one slide should differ by at least 1.25×.
- **Spacing on the unit scale** (`u`, `2u`, `3u`, … from `xds guide`), and **content inside the
  margin `m`** and outside the platform's safe zones (also in `xds guide`). Say it with relations
  (§4.4): a block pinned to the margin can't miss it by a pixel, a stacked block's gap is in `u`.
- **Start from a layout** (`xds layout list`, `xds layout apply . ID --mode new`): a slide written
  in relations, with slots for your text by level. Then change words, not coordinates.
- **One source, several formats.** `xds export . --format PRESET` ships the deck in another preset
  without touching it; `xds reflow . --check` shows what would break per orientation class
  (portrait, square, landscape, story), and a node's `variants.<class>` fixes that class alone
  (§4.4). Change the project's own format only with `xds reflow . --format PRESET`.
- **Expressive type is declared, never baked.** A skewed, outlined, extruded or repeated word is
  treatments on a text node (§4.6), drawn by the renderer and checked for coherence: one angle,
  one slant, one stroke, one light, one family of ornaments per project.
- **Contrast**: text must stand out from whatever is behind it, at its weakest point. The minimum
  (APCA Lc) depends on the text's **size**, not its role: `xds guide` prints the size cutoffs in
  this format's px (on a 1440 × 1080 custom size: above 24 px Lc 45, 16–24 px Lc 60, below 16 px
  Lc 75). Exactly 24 px is still in the 16–24 band. `xds measure` shows each block's minimum.
- **Keep the set simple** and put text where it is calm: the audit measures the contrast of
  each line against the real pixels behind it (the scene and the images), at its weakest point.
- **Ask what the product is made of** before you set its materials: which parts are metal,
  plastic, 3D-printed, rubber, glass, and their colors. Better, ask for a photo of the real thing.
  Don't infer materials from a marketing render, which may show a similar product, not this one.

## 4. `project.json`

Unknown fields are rejected, so spell keys exactly as below (camelCase). `xds check` reports any
mistake with its JSON path.

### 4.1 Top level

```jsonc
{
  "schemaVersion": 5,
  "id": "launch",                    // [a-z0-9-]+
  "name": "Launch", "description": "",
  "format": { "preset": "instagram-portrait", "width": 1080, "height": 1350 },  // `xds formats`;
                                     // no preset: a custom size shown 1:1 (`xds init --size 1440x1080`)
  "brand": {
    "colors": [ { "name": "ink", "hex": "#16171a" }, { "name": "paper", "hex": "#f2f1ee" } ],
    "typography": { "headline": { "level": "headline", "font": "Satoshi", "weight": 700 } }
  },
  "fonts": [ … ],                    // written by `xds fonts fetch` (§7); don't hand-edit
  "assets": [ { "id": "hero", "path": "assets/hero.jpg", "kind": "image" } ],   // image | svg
  "screens": [ … ],                  // written by `xds screen add` (§6)
  "blend": "scene.blend",            // the scene file (§5)
  "rules": { "set": { "wordsPerSlide": 50 }, "off": ["RULE_ID"] },   // audit tuning; rarely needed
  "slides": [ … ]                    // array order is slide order
}
```

Colors are referenced by token **name** (`"ink"`).

### 4.2 Type roles (`brand.typography`)

A role is a named text style. Name roles for what they do (`kicker`, `headline`, `price`, `cta`).

```jsonc
"kicker": {
  "level": "caption",       // expressive | display | headline | subhead | body | caption: which size range applies
  "font": "Satoshi",        // a family in `fonts` (fetch it first, §7)
  "weight": 600,            // 100..900, default 400
  "scale": 1.1,             // × the level's default for this format (holds in every format); or "size": 30 in px
  "color": "accent",        // brand color token
  "lineHeight": 1.2, "letterSpacing": 0.08, "uppercase": true, "italic": false,  // all optional
  "wrap": "pretty"          // normal | balance (even line lengths: headlines) | pretty (no lone last word)
}
```

`"wrap": "balance"` on headline roles and `"pretty"` on body roles prevent most `WIDOW` findings
without hand-placed `\n`.

### 4.3 Slides

```jsonc
{ "id": "s1", "name": "Hero",
  "scene": "s1",                   // the Blender scene behind this slide (§5)
  "blend": "scenes/hero.blend",    // optional: a scene file of its own (default: the project's `blend`)
  "groups": { "intro": { "direction": "column", "gap": 3 } },      // optional flow groups (§4.4)
  "master": false,                 // optional: leave the project's master nodes off this slide (§4.4)
  "nodes": [ … ],
  "exceptions": [] }
```

The **scene** paints every pixel behind the 2D layers, so there is no background node and no
page color: a slide's background is its scene's set (§5.5).

### 4.4 Nodes

Every node has `id` (unique in the project), `name`, `layer` (`type` or `image`), and
optionally `hidden: true` and `exceptions`. Within one layer, later nodes are in front. The layers
always stack the same way: the scene at the back, then images, then text.

The 2D layers have a **box**, in **percent of the format**, origin top-left, y down:
`{ "x": 5.93, "y": 4.74, "w": 60, "h": 18, "rotation": 0, "opacity": 1 }`. `xds guide --json`
gives the margin and unit as percentages too, so you don't need to convert.

```jsonc
// text
{ "id": "h1", "name": "Headline", "layer": "type",
  "box": { "x": 5.93, "y": 4.74, "w": 60, "h": 18 },
  "data": { "text": "Light that\nfollows you",   // "\n" forces a line break
            "role": "headline",
            "align": "left", "valign": "top",     // left|center|right, top|middle|bottom
            "group": "intro",                      // blocks that belong together (headline + subhead)
            // optional per-node overrides of the role:
            "color": "accent", "size": 64, "weight": 800, "italic": false,
            "lineHeight": 1.05, "letterSpacing": 0, "uppercase": false, "wrap": "balance",
            "decorative": false } }               // true: graphic lettering, exempt from legibility rules

// the same headline said with relations: pinned to the margin, the box as tall as its text
{ "id": "h1", "name": "Headline", "layer": "type",
  "box": { "x": 5.93, "y": 4.74, "w": 60, "h": 18 },   // x/y/h are then written by the layout
  "layout": { "pin": { "left": { "to": "margin" }, "top": { "to": "margin" } }, "fit": "text" },
  "data": { "text": "Light that\nfollows you", "role": "headline" } }

// the subhead 3u under h1's last line, left edges shared: nothing to calculate
{ "id": "sub", "name": "Subhead", "layer": "type",
  "box": { "x": 0, "y": 0, "w": 60, "h": 12 },
  "layout": { "stack": { "below": "h1", "gap": 3 }, "align": [{ "node": "h1", "edge": "left" }], "fit": "text" },
  "data": { "text": "…", "role": "subhead" } }

// image
{ "id": "photo", "name": "Photo", "layer": "image",
  "box": { "x": 0, "y": 50, "w": 100, "h": 50 },
  "data": { "asset": "hero", "fit": "cover" } }  // cover | contain | fill

// a drawn ornament on the 2D layer (§4.6): no file, a stroke in u
{ "id": "star", "name": "Star", "layer": "image",
  "box": { "x": 70, "y": 10, "w": 5.93, "h": 4.74 },
  "data": { "shape": "star-8", "stroke": { "width": 0.5 } } }
```

The products are not nodes: they are in the slide's Blender scene (§5).

Text style is resolved as: node override → its role → the level's default for this format; the
size as `data.size` → `data.scale` × the role's size → `role.size` → `role.scale` × the level's
default → the default.

**Relations (`layout`).** Any 2D node may carry a `layout` next to its `box`. Each relation
decides a box field, and the renderer writes the numbers; `xds measure` and `xds check` report
what they resolved to. The box fields a relation decides are ignored (the editor keeps them in
step); the others still apply.

| Relation | Writes | Meaning |
| --- | --- | --- |
| `"pin": { "left": { "to": "margin", "offset": 2 } }` | that edge | an edge or center (`left` `right` `top` `bottom` `cx` `cy`) on a line of the format: `edge`, `safe`, `margin`, `center`, `third`, `two-thirds`, plus an offset in `u`. Left and right (or top and bottom) together size the box; a center and an edge on one axis is an error |
| `"stack": { "below": "h1", "gap": 3 }` | y (or x) | the block `gap` units below, `above`, `rightOf` or `leftOf` another block, **ink to ink**, the way the audit measures spacing; it follows that block wherever it wraps. Chain them (kicker → headline → body) |
| `"align": [{ "node": "h1", "edge": "left" }]` | x (or y) | share an edge (`left` `center` `right`; `top` `middle` `bottom`) with another block on the slide, plus an offset in `u`; at most one per axis |
| `"fit": "text"` | h | the box as tall as its laid-out text |
| `"group": "intro"` | x and y | a member of the slide's flow group `groups.intro` |

An anchor must be a 2D node on the same slide (`xds check`: `STACK_ANCHOR`, `ALIGN_TARGET`), no
loops (`STACK_CYCLE`), and not both a stack and an align on one axis (`LAYOUT_CONFLICT`). A stack
wins over an align on its axis, both over a pin. Keep related blocks unrotated. (A person in the
editor attaches blocks by dragging a knob on a block's edge onto another block or a line; the
result is these same fields.)

**Groups.** `"groups": { "intro": { "direction": "column", "gap": 3, "align": "start",
"padding": 0, "pin": { "left": { "to": "margin" }, "top": { "to": "margin" } } } }` on the slide
lays its members (nodes with `"layout": { "group": "intro" }`, in their z-order) out along the
direction with `gap` units between their ink, cross-aligned by `align`, inside a box the pins
place (`padding` insets it); unpinned, the group packs where its members are. A member's own
stack or align is overridden; its `fit` still applies; nothing stretches.

**Masters.** Nodes every slide shows (the logo, a footer, a frame) go once into
`"master": { "nodes": [ … ] }` at the top level, with project-unique ids; they draw behind each
slide's own nodes of their layer. A slide leaves them off with `"master": false`, or lists the ids
to leave off. Master nodes relate only to master nodes.

**Variants.** `"variants": { "landscape": { "box": { "w": 45 }, "data": { "scale": 0.9 } } }` on a
node overrides those fields when the format is in that orientation class (`portrait`, `square`,
`landscape`, `story`; `xds formats` prints each preset's class). Objects merge key by key and a
`null` drops a key (`"layout": null` frees the block there). Use it after `xds reflow . --check`
shows what breaks in a class; the base keeps the other classes' values.

### 4.5 The logo (cortextech)

These slides are cortextech's. **Every slide shows the full cortextech logo**: the mark and the
wordmark together, as **one image**, small, in a corner, inside the margin, in the same place on
every slide. The logo is always one of these files that ship with xds, never an image you make,
trace, redraw or recolor:

| Logo id | Size (w × h) | Use |
| --- | --- | --- |
| `cortextech/full-logomark` | 4419 × 983 | for **dark** backgrounds: white wordmark, transparent |
| `cortextech/full-logomark-white-bg` | 4419 × 983 | for **white or light** backgrounds: black wordmark, transparent |

Never show the mark and the name separately: no mark-only logo, and no "cortextech" typed as a
text node next to (or instead of) the logo. The full logo already contains the name.

```bash
xds logo library                                  # the same list, plus the brand color
xds logo add . cortextech/full-logomark           # registers asset "cortextech-full-logomark"
```

`xds logo add` registers the logo **by reference** (`"kind": "svg", "path":
"xds:brands/cortextech/full-logomark.svg"`). Place it on every slide with an image node, a box
with the logo's aspect (4.5 : 1) and `"fit": "contain"`:

```jsonc
{ "id": "logo-s1", "name": "Logo", "layer": "image",
  "box": { "x": 5.93, "y": 91.3, "w": 22, "h": 3.9 },  // 1080 × 1350: 22% = 238 px wide; 238 / 4.5 = 53 px = 3.9% tall
  "data": { "asset": "cortextech-full-logomark", "fit": "contain" } }
```

Pick the variant by what is behind it: `full-logomark` on dark or saturated backgrounds,
`full-logomark-white-bg` on white or light ones. Both are transparent. The logo's blue is `#4266AF`;
add it to `brand.colors` only if the design uses it.

### 4.6 Expressive type and ornaments

A poster word (skewed, outlined, extruded, repeated, with stars around it) is **treatments on the
node**, never an image, so the renderer draws it and the audit checks it. Declare the project's
expression system once, then draw from it:

```jsonc
// brand.expression: the few values every treatment and ornament uses (xds guide prints it)
"expression": { "angles": [12], "skews": [12], "strokeWidths": [0.5], "extrudeAngle": 135,
                "radii": [1], "ornaments": ["star-4", "star-8", "sparkle"], "maxTreatments": 2 }

// a role at the expressive level: size up to half the short edge, tight leading, no measure
"shout": { "level": "expressive", "font": "Satoshi", "weight": 900, "lineHeight": 0.85 }

// the word: rotated and skewed on the system's angle, outlined, with an extrusion behind it,
// sized to fill its box width
{ "id": "shift", "name": "Shift", "layer": "type",
  "box": { "x": 5.93, "y": 8, "w": 88, "h": 22, "rotation": -12 },
  "data": { "text": "SHIFT", "role": "shout", "fitWidth": true,
            "skew": 12,                                    // degrees
            "fill": "none", "stroke": { "width": 0.5, "color": "paper" },   // outline text; width in u
            "extrude": { "depth": 2, "angle": 135 },       // u; degrees clockwise from the right, y down
            "repeat": { "count": 3, "dx": 0, "dy": 1, "outline": true, "fade": true },  // copies behind, in u
            "plate": { "padding": 2, "radius": 1, "fill": "ink" } } }   // a rounded plate behind the ink

// an ornament: a shape node on the 2D layer (star-4, star-8, sparkle, ring, rings, lens, ellipse,
// rect, line, plus, arc, grid), stroked at the system's width, sized on the u scale
{ "id": "rings", "layer": "image", "box": { "x": 8, "y": 30, "w": 20, "h": 8 },
  "data": { "shape": "rings", "stroke": { "width": 0.5 }, "params": { "count": 3, "spread": 1, "angle": 90 } } }
```

The `expression` rules check **coherence, not taste**: a second angle family, a second skew, a
stroke off the system (or off the quarter-unit scale), extrusions in two directions, mixed
ornament families, radii off the system or more than `maxTreatments` kinds on a slide are
findings whose fix names the nearest system value. An `expressive` block that is meant to be
read must stay clear of other text and keep its copies within a line height
(`EXPRESSIVE_UNREADABLE`); mark it `"decorative": true` when the word is a graphic. The floors
(collisions, contrast, safe zones, clipping) judge expressive work on its pixels like anything
else, and a deliberate break still gets an exception with a reason.

## 5. The scene (Blender)

Everything 3D is a Blender scene, and **Blender owns it**: the products and how they stand, the
set (floor, wall, sweep, background color), the lights, the world, the camera, and the render
settings (engine, samples, color management). project.json holds none of it. `scene.blend` at
the project root has one Blender scene per slide, and a slide's `"scene"` names the one behind
it. xds renders that scene's camera at the slide's format size: the editor shows a quick EEVEE
preview, and `xds render` a final with the scene's own engine and settings.

```bash
xds scene list . --json                     # the scene files, their scenes, cameras, screens, and the slides using each
xds scene open . --slide s2                 # Blender's window on s2's scene: change it, save (Ctrl+S), xds re-renders
xds scene new . s3 --from s2                # a copy of scene s2 for a new slide; then set the slide's "scene": "s3"
xds scene add-model . s2 --library iphone-17-pro --name Phone --screen app-home   # a model into a scene (§5.3, §5.4)
xds scene run . sources/turn.py --save      # any Python with bpy, the scene file open (§5.2)
```

`xds check` reports a slide whose scene isn't in its file (`UNKNOWN_SCENE`) and a screen mesh
showing a screen the project doesn't have (`UNKNOWN_SCREEN`). A slide from `xds layout apply
--mode new` shows the same scene as the slide it came from; give it its own with `xds scene new`.
Each scene has its own objects, lights and camera; the copies share meshes and materials, so the
file stays small. A slide may use a scene file of its own (`"blend": "scenes/<name>.blend"`).

### 5.1 Blender's conventions

- **Meters, Z up**, the floor at `z = 0`. A product's front faces **−Y**; the camera usually sits
  on −Y looking towards +Y.
- **Name what you add** (`Phone`, `Podium`, `Key light`): names are how you find things again in
  a script.
- **The camera is the frame.** The slide is the camera's view at the slide's aspect; move or
  turn the camera (or change its focal length) to place the product on the slide. Leave room
  for the text where the layout puts it, and read positions off a render with `xds grid`.
- If the file is open in Blender while an xds command changes it, use File ▸ Revert in Blender
  before saving there, or Blender's save overwrites the change.

### 5.2 Changing a scene with a script

`xds scene run . SCRIPT --save` runs a Python script inside Blender with the scene file open
(`bpy` imported, library models relinked) and saves the file. Keep scripts in `sources/`. One
change per run, then render the slide and look:

```python
# sources/turn.py: turn the phone on slide s2 by 20° and light it from the left
import math, bpy
s2 = bpy.data.scenes["s2"]
s2.objects["Phone"].rotation_euler.z += math.radians(20)
s2.objects["Key light"].location.x = -abs(s2.objects["Key light"].location.x)
```

Without `--save` the script runs and nothing is written (`print` to read the scene: objects,
their bounds, the camera).

### 5.3 Device models that ship with xds

```bash
xds model library        # each model, its screen size and its parts
```

| Library id | Model | Screen device preset | Parts |
| --- | --- | --- | --- |
| `iphone-17-pro` | iPhone 17 Pro, upright | `iphone-17-pro` (402 × 874 @3) | `Body`, `Display`, `Screen` |
| `macbook-pro-14` | MacBook Pro 14″, lid open ~110° | `macbook` (1512 × 982 @2) | `Base`, `Lid`, `Screen` |

```bash
xds scene add-model . s2 --library iphone-17-pro --name Phone [--screen app-home]
```

The model is **linked** from the xds library, never copied: the scene gets an editable override
of it under an empty named `Phone` at the origin. Move, turn and scale that empty, or the parts
(a lid about its hinge). Never copy a library model into `assets/`. In Blender, the library is
also in the asset browser as "xds models" (`xds scene open` adds it).

### 5.4 Your own models

```bash
xds model inspect path/to/thing.glb --json   # parts, clips, screen meshes, convention warnings
xds scene add-model . s1 path/to/thing.glb --id bottle --name Bottle   # also .gltf
```

`add-model` converts `.gltf` to `.glb` (Collada `.dae` isn't accepted: export glTF), checks it,
copies it to `assets/models/<id>.glb`, and imports it into the scene under an empty named
`--name`. Its lights and cameras are dropped (the scene has its own).

**Check the size it prints against the real product.** A model exported in the wrong units (a
6.6 m doorbell), with its origin in the middle, or facing backwards makes every pose a
calculation. Fix the file once as you add it:

```bash
xds scene add-model . s1 sources/doorbell.glb --id doorbell --height 0.16 --front back
```

`--height` scales it to that real height in meters (or `--scale F`), `--front` names where its
front faces in the file (`back`, `left`, `right`, `up`, `down`) and turns it to face the front,
and either one also puts the origin at the bottom center, on the floor (`--ground` does only
that). Ask for the real dimensions if you don't know them. Make models to these conventions (the
inspect warnings name any break):

- real-world **meters**; **Y-up** on glTF export; **origin at the bottom center**, resting on the floor;
- **transforms applied** (rotation and scale identity); **front faces +Z** in glTF (Blender −Y);
- **Principled BSDF** materials; **textures packed** in the GLB, ≤ 2048 px;
- ≤ 20 MB and ≤ 500 k triangles;
- **moving parts** are separate, uniquely named objects, with each origin on its joint (a lid's
  origin on its hinge);
- a **device screen** is its own mesh named `Screen`, with UVs filling 0–1 the right way up.

**Materials**: you set them in the scene, as for any Blender object.

- `metallic` is **1 for metal, 0 for everything else** (plastic, 3D prints, rubber, silicone).
  In-between values look like neither.
- **Metal shows only what it reflects** (§5.5): its base color is the color of its reflections.
  Very dark metal reflecting a dark-gray studio reads as a flat hole. Give black anodized metal a
  charcoal base color (around linear 0.2) with roughness around 0.5.
- **Black plastic** stays near black (linear around 0.02). A gray base color reads as gray, not
  black. Its shape comes from a low-ish roughness (around 0.3), so faces facing the light pick up
  a sheen.

**CAD exports** (STEP/URDF/STL turned into GLB) are built for manufacturing, not rendering, and
need preparing before they look real:

- **Merge by distance first.** CAD meshes often come unwelded, every face a separate island, and
  nothing else (bevels, smooth shading, finding parts) works until they're welded.
- **Split parts that need different materials.** A CAD link often fuses a servo into its bracket,
  or discs into a base plate, in one mesh with one material. Separate them, or assign
  materials per face.
- **Round the hard edges** (a Bevel modifier of about 0.5 mm at real scale, limited by angle,
  with harden normals) and add **surface detail** (UVs plus a fine normal or roughness texture).
  Razor-sharp, perfectly smooth surfaces are what make a part look "rendered", and dark parts
  suffer most.

### 5.5 Light and the set

The light, the world and the set are ordinary Blender objects and settings in each scene; a new
project's scene is a paper-colored studio with soft area lights. Some things to predict a change
instead of guessing:

- **Area lights are softboxes.** A large light close to the product gives soft shadows and broad
  highlights; a small or far one gives hard shadows. Size and place lights in proportion to the
  product, so a ring and a chair get the same light.
- **Reflections show the studio**: the lights and the world around them. Metal and glass look
  like what they reflect. A dark world makes metal dark; two tall strip lights at the sides draw
  crisp edge highlights; a rim light behind separates a dark product from a dark set.
- **Exposure** (Color Management) brightens highlights and shadows together and never adds
  shape. Don't raise it to rescue a flat or dark product; fix the material or the lights.
- **A flat color behind the product**: the world color, seen directly by the camera, with a
  plane under the product marked as a shadow catcher (Object ▸ Visibility ▸ Shadow Catcher) so
  its shadow falls on the color. The scene's view transform changes how a color comes out; under
  `Standard` (look `None`, exposure 0) a color seen directly shows exactly as its hex.
- **A studio sweep** (a floor curving up into a wall) gives a photographic look: the product sits
  on a real floor with a real shadow, and the wall shades with the light.
- **A transparent film** (Render ▸ Film ▸ Transparent) leaves the background out of the scene;
  then put the background on the 2D layers.

## 6. Device screens: an app UI on the phone or laptop

```bash
xds screen add . app-home --device iphone-17-pro    # 1. creates screens/app-home/index.html
# 2. write the UI in screens/app-home/index.html
xds screen render . app-home                         # 3. look at the PNG it prints
xds scene add-model . s2 --library iphone-17-pro --name Phone --screen app-home   # 4. the phone, showing it
xds render .                                         # 5. look at the slide
```

**A phone on its side** (a camera view, a video): make a landscape page instead of rotating the
HTML inside a portrait one.

```bash
xds screen add . porch-cam --device iphone-17-pro --landscape   # 874 × 402, its top on the left
```

Design the page upright at 874 × 402, then turn the phone in its scene a quarter turn
counter-clockwise as the camera sees it, so its top is on the left (`--landscape right` for the
other way round). The page is drawn upright on it. The safe area moves to the sides (the Dynamic
Island) and the bottom; iOS shows no status bar in landscape.

**Pictures inside a screen** (a camera frame with detection boxes around the visitors): put the
photo next to `index.html`, run `xds grid . screens/<id>/photo.jpg` to read where each subject is
in % of the photo, and position the boxes in % over an element with the photo's aspect ratio.
Ask for a real photo of the place the product is used; stock photos rarely fit the story.

**Which screen a mesh shows** is the object's custom property `xds_screen` in the scene (in
Blender: Object properties ▸ Custom Properties), set by `--screen`. To show another screen on a
later slide's phone, set that scene's screen mesh to it, in Blender or with a script:
`bpy.data.scenes["s3"].objects["Screen.001"]["xds_screen"] = "settings"` (`xds scene list`
names each scene's screen meshes). For the laptop, use `--device macbook` and `--library
macbook-pro-14`. Other presets: `iphone` (393 × 852),
`iphone-max` (430 × 932), `android` (412 × 915), `ipad` (820 × 1180), `desktop` (1440 × 900), or
`--width W --height H --scale S`. Use the preset the model names (`xds model library`): a page
of another shape is stretched to fit the screen mesh.

**Toolkit** (no build step, works offline):

- **Tailwind CSS v4** utility classes;
- **Basecoat UI** components: shadcn-style buttons, cards, inputs, tabs, badges and tables as
  plain HTML + Tailwind (`class="btn"`, `class="btn-icon-outline"`, `class="card"`, …);
- **Lucide** icons as `<i data-lucide="bell"></i>`;
- the project's fonts, with `font-sans` / `--font-sans` set to the body role's font.

The page gets the CSS variables `--safe-top/right/bottom/left` and `data-device` on `<html>`.
`<xds-include src="status-bar"></xds-include>` (and `home-indicator`) includes
`screens/<id>/partials/<name>.html`. Network requests are blocked, so use only local files.

**Rules for convincing UI**: the screen is the product in use, not a second slide.

- **Two voices.** The slide's text is the brand talking to the viewer: it makes the claim
  ("Footage stays on the door."). The screen is the app talking to its owner: labels, values,
  states and actions about *their* things ("On this doorbell · 41 of 64 GB", "Keep clips for
  14 days"). It shows the evidence, and the viewer connects the two. Never put the slide's
  message, or a paraphrase of it, on the screen.
- **Would the product team ship this string?** Every word on the screen must be one the app would
  really show if marketing didn't exist. So no "we", "us" or "our" from the company; no taglines
  or explainer cards; no rows about what the product doesn't do or doesn't charge ("Monthly fee:
  None", "Account required: No"); no company entry in the owner's own data ("GateMan · That's
  us").
- **Show the point through state.** Pick the moment in the app where the claim is visibly true:
  the clips stored on the doorbell, the people who can watch, the door that just locked. What
  isn't there can carry it too: no cloud plan, no upgrade banner.
- **Real content**: plausible names, numbers, dates and times for this product and this person.
  Never lorem ipsum.
- Design at the **logical size** (402 px wide for the iPhone 17 Pro), with the real type scale:
  body 15–17 px, titles 28–34 px, tap targets ≥ 44 px.
- Keep the **status bar and home indicator** from the starter, and respect the safe area.
- **One clear state**: one screen of the app, one primary action, a visible hierarchy, brand colors
  for accents only.
- **Large and simple**: the screen is small on the slide, so pick a screen whose own content is
  big (a number the app really leads with, a title, few rows) rather than shrinking a dense one.
  Big type is not a license for statement cards. Check the rendered slide: if you can't read it
  there, neither can the viewer.
- **Colors come out as designed**: the screen is drawn as light, not lit, and corrected for the
  renderer's tone curve, so the page's own colors show (the brightest, most saturated reds and
  blues come out a little darker, never paler).

## 7. Fonts

```bash
xds fonts fetch . "General Sans"    # any Fontshare family
```

This downloads the family once into xds's shared font library and registers its styles in
`fonts` with `xds:fonts/…` paths. Roles can then use it. Don't put font files in the project
yourself. `xds fonts library` lists the families already available offline.

## 8. Don'ts

- Don't edit `cache/`, `export/`, `.migrate-backup/` or `.snapshots/`, and don't hand-edit the
  `fonts` or `screens` entries. Use the commands.
- Don't move a related block by its box: change its gap, offset or pin, or remove the relation.
  Don't compute coordinates a relation or a layout can say.
- Don't copy device models, logos or fonts into the project, and don't leave this folder.
- Don't fake the set with a full-canvas image node: build it in the scene, where the product
  stands in it and shadows it.
- Don't describe 3D in project.json; it has no fields for it. The scene is the .blend.
- Don't use lorem ipsum, and don't add exceptions just to pass the audit.
