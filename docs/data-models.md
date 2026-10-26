# XDS data models

**The rules live in exactly one place:** the Pydantic models in `xds/models.py`. Three
consumers read them:

1. the **gate** (`xds/project.py`), which validates `project.json` on every load, save, audit and
   export;
2. the **type generator** (`uv run xds schema --emit-types`), which turns the models' JSON Schema
   into `packages/protocol/src/generated/project.ts` with `json-schema-to-typescript`;
3. the **migrator** (`xds/migrate/`), which uses each field's declared `default` and `aliases`
   to bring an old file up to date automatically (see §6).

The editor holds no rules of its own: it uses the generated types and shows the gate's verdict.
`uv run xds schema --check` (and `tests/test_schema_types.py`) fails when the checked-in types
no longer match the models.

---

## 1. Where data lives

```mermaid
flowchart TB
  subgraph Source["Editable source (on disk)"]
    PJ["project.json<br/><b>Project</b>"]
    SC["screens/&lt;id&gt;/<br/>device screen pages"]
    AS["assets/ · fonts/<br/>images, GLB models, font files"]
  end

  subgraph Derived["Derived (on disk, disposable)"]
    SN["cache/scene/&lt;key&gt;.png + .json<br/>Blender renders, by scene key"]
    RN["cache/&lt;hash&gt;/slides/*.png<br/>rendered slides + contact sheet"]
    AU["cache/&lt;hash&gt;/audit.json<br/>+ *.annotated.png"]
    EX["export/&lt;stamp&gt;/*.png or .pdf<br/>deliverables + export.json"]
  end

  subgraph Memory["In memory (editor only)"]
    ST["StudioState (zustand)"]
  end

  PJ & SC & AS -->|"GET /api/project"| ST
  ST -->|"POST /api/scene (preview / final)"| SN
  SN -->|"the picture + where each object landed"| ST
  ST -->|"PUT /api/project (Cmd/Ctrl+S)"| PJ
  PJ & SC & AS -->|"Blender (scene) + Playwright (2D, type)"| RN
  RN -->|"measure + rules"| AU
  RN -->|"export"| EX
```

**Key idea:** `project.json`, `screens/`, `assets/` and `fonts/` are source. Everything else is a
cache and can be deleted at any time: slide renders and the audit under the **source hash** (a
SHA-256 over all of those files), and scene renders under their **scene key** (what Blender sees
of a slide, `cache/scene/`). Two more folders hold copies of the source rather than derived data:
`.snapshots/` (restorable copies of `project.json` and `screens/`, taken by hand and before a big
save; `xds snapshot`, `xds restore`) and `cache/targets/<preset>/` (the source reflowed to another
format, rebuilt on demand by `xds export --format`; see
[design rules §1.4](./design-rules.md#14-xds-reflow)).

A project directory may also contain a `sources/` folder (`.blend` files, original `.gltf`
exports, reference images). The app ignores it: it is not validated, not hashed and never read.

---

## 2. `project.json`: `Project`

Unknown fields are rejected (`extra="forbid"`). The migrator, not the gate, handles fields that
were dropped or renamed (see §6).

| Field | Type | Notes |
| --- | --- | --- |
| `schemaVersion` | `4` | integer; bumped by every migration step |
| `id` | `string` | non-empty, `[a-z0-9-]+` |
| `name` | `string` | non-empty |
| `description` | `string` | default `""` |
| `createdAt` / `updatedAt` | ISO 8601 | `updatedAt` is set by save |
| `format` | `Format` | the deliverable size; the only canvas there is |
| `brand` | `Brand` | color tokens + type roles |
| `fonts` | `FontFile[]` | font files under `fonts/` |
| `assets` | `Asset[]` | images and GLB models under `assets/` |
| `screens` | `Screen[]` | UI mockups shown on device screens (§2.10) |
| `materials` | `Material[]` | for primitive 3D shapes only |
| `objects` | `SceneObject[]` | the shared 3D catalog |
| `backdrop` | `Backdrop` | what the scene stands in front of (§2.8a); each slide may override fields |
| `lighting` | `Lighting?` | project default; each slide may override fields |
| `render` | `RenderSettings?` | the final scene render's quality: `{ samples?: number /* 128 */; denoise?: boolean /* true */ }` |
| `rules` | `RuleOverrides?` | per-project changes to audit thresholds (see [design rules](./design-rules.md)) |
| `master` | `Master?` | nodes every slide shows (§2.11) |
| `slides` | `Slide[]` | min 1; **array order is slide order** |

Removed in v2: `canvas` (merged into `format`), `publishTarget` (now `format`), `layout` tokens
(now derived from `format`, see [design rules §1](./design-rules.md#1-numbers-derived-from-the-format)),
`scene` link, and the separate `scene-data.json` (its `objects` and `materials` now live here, and
lights and camera became `lighting` and `Slide.camera`). Removed in v4: the ground layer and its
`designs/`, `layerOrder` (the order is fixed: the scene, images, type), `Lighting.shadow`
(shadows are real) and `TypeData.stack` (it is `layout.stack`).

### 2.1 `Format`

```ts
{
  preset?: string;   // a key of the format catalog (xds/formats.py), e.g. "instagram-portrait"
  width: number;     // px, integer
  height: number;    // px, integer
}
```

A preset brings the platform's **safe zones** (where the app's UI covers the image, e.g. story
captions) and its **view width** (how wide the image appears on a phone screen). The audit
needs both (see [design rules](./design-rules.md)). A custom size with no preset uses the
`generic-screen` profile, shown 1:1 (`xds init --size 1440x1080` makes one). Every format also
falls in an **orientation class** (`portrait`, `square`, `landscape`, `story`), derived from its
size (§2.5c), which picks the nodes' variants; the guide reports it as `orientation`.

### 2.2 `Brand`

```ts
{
  colors: { name: string; hex: string }[];          // min 1, unique names, "#rrggbb"
  typography: Record<string, TypeRole>;              // keyed by role name; authored, not seeded
  expression?: Expression;                           // the expression system (§2.5d, design-rules §8)
}

TypeRole = {
  level: "expressive" | "display" | "headline" | "subhead" | "body" | "caption";  // which size band it uses
  font: string;            // a family in `fonts`
  weight?: number;         // 100..900, default 400
  italic?: boolean;
  size?: number;           // px; when absent, scale × the band default for `level` at this format
  scale?: number;          // a factor of the band default (1 = default); keeps the hierarchy in every format
  color?: string;          // brand color token
  lineHeight?: number;     // unitless; when absent, the level's default
  letterSpacing?: number;  // em
  uppercase?: boolean;
  wrap?: "normal" | "balance" | "pretty";  // CSS text-wrap; default "normal"
}
```

`level` is what the audit reasons about. Role names (`"kicker"`, `"price"`, `"cta"`) are free
for the author, but each role says which hierarchy level it belongs to. Every type node's `role`
must name a declared role.

### 2.3 `FontFile` and `Asset`

```ts
FontFile = { family: string; path: string; weight: number; italic?: boolean };   // xds:fonts/…, or under fonts/
Asset    = { id: string; path: string; kind: "image" | "svg" | "model" };       // under assets/, or xds:…
```

Paths are project-relative, must not contain `..`, and must exist. The one exception is an asset
path starting with `xds:` (`xds:models/iphone-17-pro/model.glb`,
`xds:brands/cortextech/full-logomark.svg`): it names a file in the library that ships with xds,
which projects reference instead of copying (see
[agent guide §3.0](./agent-guide.md#30-library-models-devices-that-ship-with-xds) and
[§2.1](./agent-guide.md#21-the-brand-logo)). A `model` asset is always a
binary glTF 2.0 file (`.glb`), the one 3D format the scene renderer loads. `xds model add` accepts
`.glb` and `.gltf` (with its `.bin` and textures), and converts the second to `.glb` on import (see
[agent guide §3.3](./agent-guide.md#33-wiring-it-into-the-project)); Collada (`.dae`) is not
accepted, since Blender 5 dropped it. The original file is kept in `sources/` for reference.
Fonts are files on disk rather than a network stylesheet, so a headless render is deterministic
and works offline. Like the device models, they live with xds, not in each
project: `xds fonts fetch PROJECT FAMILY` downloads a Fontshare family once into the font library
(`xds/library/fonts/<Family>/`, not committed; re-fetched on demand) and registers its styles with
`xds:fonts/<Family>/<file>` paths. Every later project that uses the family reuses the same files
offline. `xds fonts library` lists what is there, and `xds fonts vendor PROJECT [FAMILY]` copies a
project's fonts into its own `fonts/` folder when it has to travel without xds. A path under
`fonts/` works as before.

### 2.4 `Slide`

```ts
{
  id: string;                        // unique
  name: string;
  lighting?: Partial<Lighting>;      // overrides project.lighting field by field
  backdrop?: Partial<Backdrop>;      // overrides project.backdrop field by field
  camera?: Camera;                   // absent → auto-framed (see lighting doc)
  nodes: Node[];                     // this slide's content, all layers
  exceptions?: Exception[];          // waived slide-level (composition) rules, see design-rules §7
  groups?: Record<string, Group>;    // flow groups its nodes can join (§2.5b)
  master?: false | string[];         // leave the project's master nodes off (all, or these ids) (§2.11)
}
```

There is **no page color and no background node**: the backdrop (§2.8a) is part of the scene and
paints every pixel behind it. A new slide copies the previous slide's backdrop override.

Nodes are **nested under their slide**. Within one layer, array order is z-order (later is in
front); the layers always stack scene → images → type. No ordering rule spans layers, so
appending a node anywhere in `nodes` is always valid.

### 2.5 `Node`: the editable unit

A node is a discriminated union on `layer`.

```ts
// Shared by the 2D layers
Box = {
  x: number; y: number;      // percent of format, origin top-left, y down
  w: number; h: number;      // percent, > 0
  rotation?: number;         // degrees, default 0
  opacity?: number;          // 0..1, default 1
};

Exception = { rule: string; reason: string };   // see design-rules §7; reason must be non-empty

ImageNode  = { id; name; layer: "image";  box: Box; hidden?: boolean; exceptions?: Exception[];
               data: { asset: string; fit?: "cover" | "contain" | "fill" } };

TypeNode   = { id; name; layer: "type";   box: Box; hidden?: boolean; exceptions?: Exception[];
               data: TypeData };

RenderNode = { id; name; layer: "render"; hidden?: boolean; exceptions?: Exception[];
               data: RenderData };

RenderData = {
  object: string;                           // → SceneObject.id
  pose?: Pose;                              // whole-object placement on this slide
  place?: { x: number; y: number; height: number };  // canvas %: put this object there (§2.9); default 50, 55, 40
  parts?: Record<string, PartPose>;         // articulation, keyed by glTF node name (agent-only, see below)
  animation?: { clip: string; time: number };   // freeze a glTF animation clip at `time` seconds
  screens?: Record<string, string>;         // screen mesh name → Screen.id (§2.10)
};

PartPose = {
  rotate?: [x, y, z];      // degrees, added to the part's rest rotation, about its own pivot
  move?: [x, y, z];        // meters, added to the part's rest position, in its parent's space
  hidden?: boolean;
};
```

A render node has **no 2D box**: the scene always covers the whole slide, and the object's
screen position comes from its pose and the camera (or its `place`).

**Image data**: `asset` must name an asset of kind `image` or `svg` (`UNKNOWN_ASSET`).

**Type data**:

```ts
TypeData = {
  text: string;                                   // "\n" forces a line break
  role: string;                                   // → brand.typography key
  align?: "left" | "center" | "right";            // default "left"
  valign?: "top" | "middle" | "bottom";           // default "top"
  // per-instance overrides of the role; each is optional
  color?: string; size?: number; weight?: number; italic?: boolean;
  lineHeight?: number; letterSpacing?: number; uppercase?: boolean;
  group?: string;          // blocks that belong together (e.g. headline + subhead); the spacing rules use it
  decorative?: boolean;    // graphic lettering: exempt from size/legibility/reading rules, not from collisions
  wrap?: "normal" | "balance" | "pretty";  // overrides the role's; balance: even lines, pretty: no lone last word
  // scale, skew, fill, stroke, extrude, repeat, plate, fitWidth: §2.5d
};
```

**Stacked text** is one of the layout relations (§2.5a): `layout.stack` places the block a gap
in `u` below, above, right of or left of another block, ink to ink, and the block follows that
block wherever it wraps. (v3 files could carry it as `data.stack`; `xds migrate` moves it.)

**Effective type style** (the editor and the audit use the same order, and the audit reads it from
the browser rather than recomputing it): node override → `brand.typography[role]` → the
level's band default for this format (`xds/formats.py`). The size has one more step, a factor:
`data.size` → `data.scale` × the role's size → `role.size` → `role.scale` × the band default →
the band default (`effectiveSize` in `@xds/editor-core`).

**Render data**: `object` names a `SceneObject`; `pose` overrides the catalog pose on this slide
only. To hide an object on one slide, set `hidden` on its render node. To leave it out of a
slide, have no render node for it there.

**Parts are agent-only.** A multi-part model (a robot arm, a laptop lid, a watch crown) has named
nodes in its glTF hierarchy. `parts` rotates or offsets them *relative to their rest pose*, so
`{ "Lid": { "rotate": [-110, 0, 0] } }` reads as "open the lid 110°". The editor treats every model
as **one rigid object**: clicking any part selects the whole object, the gizmo moves, rotates and
scales the whole object only, and no control in the editor edits `parts` or `animation`. Saving
from the editor writes back the agent's `parts` exactly as loaded. The articulation is visible in
the editor but can only be changed by editing the file.

The gate checks that every `parts` key names a node in the GLB (`UNKNOWN_PART`), and that each
`animation.clip` exists and its `time` is within the clip's duration (`UNKNOWN_CLIP`). If the
model declares joint limits (glTF `extras.xds.limits` on a node, which Blender exports from custom
properties), it also checks them (`PART_OUT_OF_RANGE`). `xds model inspect` lists the parts, their
limits and the clips, so an agent knows what can move.

### 2.5a `Layout`: relations that resolve to a box

Every 2D node may carry a `layout` next to its `box`. A relation never replaces the box: the
layout resolves to numbers, the editor keeps `box` equal to them, and the renderer, the audit and
the handles read plain boxes. Attaching in the editor measures the relation from where the block
already is, so nothing moves (`@xds/editor-core` `relations.ts`: `pinHere`, `stackHere`,
`alignHere`); dragging a related node edits the relation's offset or gap (`followEdit`); detaching
drops one relation and leaves the box where it is. Pins and stacks are what make a layout survive
a format change: a margin line re-resolves in every format.

```ts
Layout = {
  pin?: { left?: Pin; right?: Pin; top?: Pin; bottom?: Pin; cx?: Pin; cy?: Pin };
  align?: AlignTo[];          // at most one per axis
  stack?: Stack;
  fit?: "text";               // type: box.h follows the laid-out text
  group?: string;             // a flow group on this slide (§2.5b)
};
Pin     = { to: "edge" | "safe" | "margin" | "center" | "third" | "two-thirds"; offset?: number /* u */ };
AlignTo = { node: string; edge: "left" | "center" | "right" | "top" | "middle" | "bottom"; offset?: number /* u */ };
Stack   = { below?: string; above?: string; rightOf?: string; leftOf?: string; gap?: number /* u, default 2 */ };
```

Resolution order on a slide (`resolveLayout` in `@xds/editor-core`, run by the stage once the
text's ink is measured, in the editor and on the render page alike): pins (format lines), then
stacks and aligns in dependency order (an anchor must be resolved first; cycles and missing
anchors fall back to the box; a stack overrides an align on its axis, both override a pin), then
fit, then groups (§2.5b). `third` means the first third line on that axis and `two-thirds` the
second; `edge` the canvas edge; `safe` the platform safe zone; `margin` the margin `m`. Left and
right (or top and bottom) pinned together size the box; a center pin with an edge pin on the same
axis is rejected. The gate checks the relations: an anchor must be a 2D node on the same slide
(`STACK_ANCHOR`, `ALIGN_TARGET`), relations must not loop (`STACK_CYCLE`), a node may not both
stack and align on one axis (`LAYOUT_CONFLICT`), and `group` must name one of the slide's groups
(`GROUP_UNKNOWN`).

### 2.5b `Group`: flow

```ts
Group = { direction?: "column" | "row"; gap?: number /* u */; align?: "start" | "center" | "end";
          padding?: number /* u */; pin?: Pins };
```

A slide declares groups in `Slide.groups`; a node joins one with `layout.group`. Members are laid
out in order (2D, then text nodes, each in z-order) along the direction with `gap`
between their ink (text) or boxes, cross-aligned by `align`, inside a box that `pin` places like a
node's pins (both edges of an axis size it); `padding` insets the members in that box. Unpinned,
the box is the union of the members' boxes, so the group packs where it is and `padding` is
ignored. The group decides both axes of a member: its own stack or align is overridden, its
`fit: "text"` still applies before packing, and sizes are kept (nothing stretches). A headline,
a subhead and a call to action in a column stay a column in every format, or flip to a row in a
landscape variant. Deleting the last member deletes the group; a pasted member keeps its group
only where the target slide declares it. In the editor a group selects as one unit (a click on a
member selects them all; a double-click works on one). The spacing rules read `layout.group`
first and `TypeData.group` (the older tag) second.

### 2.5c `variants`: per-orientation overrides

```ts
variants?: { portrait?: Partial<Node>; square?: Partial<Node>; landscape?: Partial<Node>; story?: Partial<Node> }
```

The format's **orientation class** picks the variant: `story` when the height is at least 1.7 ×
the width (9:16), `portrait` above 1.05 (4:5, 3:4), `square` within 1.05 either way, `landscape`
otherwise (`xds formats` and `xds guide` print it; `orientation_of` in xds/models.py and
`orientationOf` in @xds/editor-core share the thresholds). The variant's fields are deep-merged
over the node before anything reads it (`Project.effective_nodes`, `effectiveNodes` in the
editor): `box`, `layout`, `data`, `hidden`, `name` and `exceptions` may be overridden, plain
objects merge key by key, and a `null` deletes the key, so `"layout": null` drops every relation
in that orientation. `id`, `layer` and `variants` can't change. The gate validates each variant
by merging it and re-validating the node (`VARIANT_INVALID`, with the path into the variant);
an invalid variant never breaks the base, which shows instead.

In the editor, a node with an override for the current orientation is edited **through** it:
every change (box, layout, data, hidden) is written as a diff into `variants[<class>]`, and the
base keeps the other orientations' values (`updateNodes` → `writeNode`; `updateRawNodes` edits the
stored node). Copy, paste and duplicate carry `variants` as they are, and `xds reflow` leaves them
alone. One source, several targets: `xds export PROJECT --format PRESET` renders the source
reflowed to that preset with its orientation's variants applied
([design rules §1.4](./design-rules.md#14-xds-reflow)).

### 2.5d Expressive treatments (`TypeData`) and shapes (`ShapeData`)

```ts
// TypeData, in addition to §2.5
scale?: number;            // factor of the role's size (role.scale: of the level's band default)
skew?: number;             // degrees, a slant of the glyphs
fill?: "solid" | "none";   // "none" + stroke = outline text
stroke?: { width: number /* u */; color?: string };
extrude?: { depth: number /* u */; angle?: number /* deg, default 135 */; color?: string; steps?: number };
repeat?: { count: number; dx?: number; dy?: number /* u */; outline?: boolean; fade?: boolean };
plate?: { padding?: number; radius?: number /* u */; fill?: string; stroke?: Stroke };
fitWidth?: boolean;        // size the text so its longest line fills the box width

// an image-layer node's data is an asset or a drawn shape
ShapeData = { shape: "star-4" | "star-8" | "sparkle" | "ring" | "rings" | "lens" | "ellipse" | "rect" | "line"
                     | "plus" | "arc" | "grid";
              stroke?: Stroke; fill?: string /* token or "none" */; params?: Record<string, number> };
```

Angles are degrees clockwise from the right with y down (90 is down, 135 down-left). A plate
sits behind the block's measured ink, not its box, and moves with the block; `fitWidth` sets the
size from the widest line (a `\n` break counts) once the fonts are in, and the editor shows the
fitted size in place of the Size field's placeholder. The ink a stack or align measures is the
treated ink: the glyphs grown by the stroke, the clones and the plate. How each treatment is
drawn is in [design rules §8.1](./design-rules.md#81-the-vocabulary).

A shape is drawn by the renderer as inline SVG in the node's box (`apps/studio/src/stage/shapes.tsx`),
so it is real ink for the audit and needs no file. The stroke is `stroke.width × u` px; its color
defaults to the slide's default text color. A stroked shape has no fill unless `fill` names a
token; an unstroked shape is filled with the stroke color. Stars, sparkle, ring, plus and arc keep
their aspect (the largest centered square); ellipse, lens, rings, rect, line and grid fill the box.
`params` are the shape's own knobs; the gate reports an unknown one (`SHAPE_PARAM_UNKNOWN`, warn)
and a shape with `fill: "none"` and no stroke (`SHAPE_INVISIBLE`, warn):

| Shape | Knobs (default) |
| --- | --- |
| `star-4`, `star-8` | `points` (4 / 8), `inner` (inner radius as a fraction, 0.4) |
| `sparkle` | `points` (4), `inner` (0.15); concave sides |
| `ring`, `ellipse`, `plus` | none |
| `rings` | `count` (3), `spread` (u, 0: concentric; > 0: identical ellipses stepping along `angle`), `angle` (90) |
| `lens` | `count` (3): a frame, nested ellipses, a cross hair |
| `rect` | `radius` (corners in u, 0) |
| `line` | `angle` (0): the longest segment through the center |
| `arc` | `angle` (0, where it starts, clockwise from the top), `sweep` (180) |
| `grid` | `count` (4 cells per axis) |

The `expressive` type level is display lettering treated as a graphic: a wide size band, tight
leading, no measure. `brand.expression` declares the project's expression system (the angles,
skews, stroke widths, one extrusion direction, radii and ornament family it draws from), and the
coherence rules in [design rules §8](./design-rules.md#8-expression-and-coherence) check every
treatment and ornament against it.

### 2.6 `Pose`

```ts
{ position: [x, y, z]; rotation: [x, y, z]; scale: [x, y, z] }   // meters, Euler degrees XYZ, non-zero scale
```

This is the one 3D transform vocabulary. Y is up, the floor is `y = 0`, and +Z faces the
default camera (the glTF convention; the scene renderer converts to Blender's Z-up space).

### 2.7 `SceneObject` and `Material`

```ts
SceneObject = {
  id: string; name: string;
  kind: "model" | "box" | "sphere" | "cylinder" | "torus" | "plane";
  asset?: string;                                  // required for "model": → Asset kind "model"
  params?: Record<string, number>;                 // primitive dimensions (e.g. radius, height)
  material?: string;                               // primitives only; a model brings its own
  pose: Pose;                                      // the default placement
};

Material = { id: string; name: string; color: string /* "#rrggbb" */; metalness: number; roughness: number };  // 0..1
```

Models are expected to follow the [model conventions](./agent-guide.md#3-bringing-in-a-3d-model):
meters, Y-up, origin at the bottom center. The app never rescales a model. Lighting and the
auto-camera adapt to its bounds instead. Primitives are built by the renderer with the same
convention (standing on their origin); a material is a Principled BSDF with the color, metalness
and roughness.

### 2.8 `Lighting`

```ts
{
  look: "softbox" | "contrast" | "rim" | "bright";   // default "softbox"
  angle: number;        // 0..360, key light yaw around the subject; default 35
  elevation: number;    // 0..80 degrees above the horizon; default 30
  brightness: number;   // -1..+1 stops; default 0
  tint?: string;        // brand color token for colored reflections; default neutral
}
```

The complete description of a slide's light is these five fields. There are no light lists to
edit and no stored derived rig; shadows come from the rig itself. [Lighting and
backdrops](./lighting-and-backdrops.md) explains how the rig is built from them.

### 2.8a `Backdrop`

```ts
{
  kind: "solid" | "sweep";   // default "solid"
  color: string;             // a brand token or "#rrggbb": the flat color, or a sweep's wall
  floor?: string;            // sweep: the floor's color; default the wall's
  shadow?: boolean;          // solid: the products' shadows on it; default true
}
```

What the scene stands in front of, rendered with it ([lighting and
backdrops §4](./lighting-and-backdrops.md#4-backdrops)). `project.backdrop` is required;
`Slide.backdrop` overrides it field by field. The gate reports `UNKNOWN_COLOR` for a color that
is neither a token nor a hex.

### 2.9 `Camera`

```ts
Camera =
  | { mode: "frame";              // default: place the subject, let the camera follow
      x: number; y: number;       // subject center, percent of canvas; default 50, 55
      height: number;             // subject height, percent of canvas height; default 55
      yaw?: number; pitch?: number;  // view direction in degrees; default 25, 12
      fov?: number }              // vertical degrees; default 30
  | { mode: "free"; position: [x, y, z]; target: [x, y, z]; fov: number };
```

The camera is per slide. When absent, the slide uses `frame` with every default, which centers
the product in the frame. See [lighting and backdrops §3](./lighting-and-backdrops.md#3-framing-the-auto-camera).

A render node with `place` is left out of that framing: after the camera is set, the object is
scaled and moved so its projected bounds are centered at (`x`, `y`)% with a height of `height`% of
the canvas ([lighting and backdrops §3](./lighting-and-backdrops.md#3-framing-the-auto-camera)). Its pose's
rotation still applies; its position and scale are replaced.

### 2.10 `Screen`: UI shown on a device

```ts
Screen = {
  id: string;
  path: string;              // "screens/<id>/index.html": a self-contained HTML page
  width: number;             // logical CSS px, e.g. 393 for an iPhone 15/16 Pro
  height: number;            // e.g. 852
  scale?: number;            // device pixel ratio for the texture; default 3 (phones) / 2 (laptops)
  safeArea?: { top: number; right: number; bottom: number; left: number };  // CSS px, exposed as --safe-*
  orientation?: "portrait" | "landscape-left" | "landscape-right";   // default portrait
}
```

A **landscape** screen (`xds screen add … --landscape [left|right]`) is a page designed sideways
(874 × 402 for the iPhone 17 Pro) for a device turned on its side: `landscape-left` has the device's
top on the left (pose rotation z = +90), `landscape-right` on the right (z = −90). The texture is
turned 90° onto the portrait screen mesh, the aspect check compares the swapped size, and the page
gets `data-orientation="landscape"` on `<html>`.

A screen is a UI mockup that is applied as a texture to a device model's screen mesh. The page is
rendered to PNG by the headless browser at `width × height × scale` (`cache/screens/`, keyed by the
screen's own files and the project's fonts). In the scene it is drawn as **emission**, through the
inverse of the view transform, so UI colors come out as designed while the device body is lit by
the studio rig ([lighting and backdrops §2.3](./lighting-and-backdrops.md#23-what-to-expect)). The
device's own glass mesh, if any, stays on top to give real reflections.

A render node connects them: `"screens": { "Screen": "app-home" }` puts screen `app-home` on the
model's mesh named `Screen`. One model can have several screens (`"Screen"`, `"CoverScreen"`), and
two slides can show different screens on the same device. See the
[agent guide §4](./agent-guide.md#4-device-screens) for building one.

### 2.11 `Master`: nodes on every slide

```ts
project.master?: { nodes: Node[] }
```

Master nodes (the logo, a footer, a frame) render on every slide, behind the slide's own
nodes of the same layer, and are edited once: the editor selects them on any slide and writes the
change to the master. A slide leaves them off with `master: false` or lists the ids to leave off.
Their ids are project-unique like any node's; `effective_nodes(slide)` (Python) and
`effectiveNodes(project, slide)` (editor-core) give what a slide draws, and the gate, the audit
and the measurement read that. A master node's relations may only name other master nodes;
a slide node's only slide nodes. 3D nodes stay per slide.

---

## 3. Type relationships

```mermaid
erDiagram
  PROJECT ||--|| FORMAT : has
  PROJECT ||--|| BRAND : has
  PROJECT ||--o{ FONT_FILE : references
  PROJECT ||--o{ ASSET : references
  PROJECT ||--o{ MATERIAL : contains
  PROJECT ||--o{ SCENE_OBJECT : "3D catalog"
  PROJECT ||--o| LIGHTING : "default"
  PROJECT ||--|| BACKDROP : "default"
  PROJECT ||--|{ SLIDE : "ordered"

  BRAND ||--|{ COLOR_TOKEN : contains
  BRAND ||--o{ TYPE_ROLE : contains
  TYPE_ROLE }o--|| FONT_FILE : "font"

  SLIDE ||--o| LIGHTING : "override"
  SLIDE ||--o| BACKDROP : "override"
  SLIDE ||--o| CAMERA : "override"
  SLIDE ||--o{ NODE : "nodes[]"

  NODE ||--o| IMAGE_DATA : "layer=image"
  NODE ||--o| TYPE_DATA : "layer=type"
  NODE ||--o| RENDER_DATA : "layer=render"
  NODE ||--o{ EXCEPTION : "waived rules"

  IMAGE_DATA }o--|| ASSET : "asset (image|svg)"
  TYPE_DATA }o--|| TYPE_ROLE : "role"
  RENDER_DATA }o--|| SCENE_OBJECT : "object"
  RENDER_DATA ||--o| POSE : "per-slide pose"

  RENDER_DATA ||--o{ PART_POSE : "parts (agent-only)"
  RENDER_DATA }o--o{ SCREEN : "screens"
  PROJECT ||--o{ SCREEN : contains
  SCENE_OBJECT ||--|| POSE : "default pose"
  SCENE_OBJECT }o--o| ASSET : "asset (model)"
  SCENE_OBJECT }o--o| MATERIAL : "material"
```

---

## 4. Designs (removed)

v3 drew backgrounds from SVG designs in `designs/`. v4 has none: the backdrop is part of the
rendered scene (§2.8a). `xds migrate` carries each slide's plain background color over (a
`solid` or a `sweep`), removes every pattern background outright, and keeps the design files in
its backup.

---

## 5. Derived artifacts

Slide renders and the audit live under `cache/<hash>/`, where `<hash>` is the current source hash.
Changing any source file changes the hash, so stale results are never read. They are simply in a
different folder. Scene renders and device screens are keyed by what they depend on (the scene
key, a screen's own files), so they survive edits elsewhere.

| Path | Written by | Contents |
| --- | --- | --- |
| `cache/scene/<key>.png` | the scene renderer (Blender) | a slide's scene: backdrop and products, at `format` size (a preview smaller); transparent behind products on a `solid` backdrop |
| `cache/scene/<key>.json` | the scene renderer | `SceneMeta`: engine, seconds, the camera, each render node's canvas bounds and hull, the floor line |
| `cache/screens/<screenId>-<key>.png` | `xds screen render`, the scene | a screen rendered at `width × height × scale`, used as a texture |
| `cache/<hash>/slides/<n>-<slideId>.png` | `xds render` / audit / export | the final composite at `format` size |
| `cache/<hash>/contact-sheet.png` | `xds render` | all slides on one sheet (for a quick look by a person or a multimodal agent) |
| `cache/<hash>/measure/<slideId>.json` | render page | the geometry the audit reads (see §5.1) |
| `cache/<hash>/masks/<slideId>-<layer>.png` | render page | the image and type layers' alpha, each drawn alone |
| `cache/<hash>/background/<slideId>.png` | render page | the scene and the images without the type, for contrast sampling |
| `cache/<hash>/audit.json` | `xds audit` | `AuditReport` (see [design rules §6](./design-rules.md#6-the-report)) |
| `cache/<hash>/annotated/<n>-<slideId>.png` | `xds audit` | the slide with every diagnostic drawn on it |
| `export/<YYYYMMDD-HHMMSS>/<n>-<slideId>.png` | `xds export` | the deliverables |
| `export/<stamp>/<projectId>.pdf` | `xds export --pdf` | instead of the PNGs: every slide in order, one page each at the slide's pixel size (a LinkedIn carousel document) |
| `export/<stamp>/export.json` | `xds export` | `{ sourceHash, format, files[] (the PNGs, or the PDF), audit: {errors, warnings}, forced, sourceFormat? }` |
| `export/<stamp>-<preset>/` | `xds export --format PRESET` | the deck exported as a target: the source reflowed to that preset; `sourceFormat` names the source's format |
| `cache/targets/<preset>/` | `xds render` / `audit` / `export` `--format` | a target project: the reflowed `project.json`, `target.json`, and the source's `screens/`, `assets/` and `fonts/` mirrored by hard link; rebuilt when the source changes |
| `.snapshots/<stamp>[-label]/` | `xds snapshot`, a big save, `xds restore` | a copy of `project.json` and `screens/` with a `snapshot.json` record (not derived: the source as it was; an older one may hold `designs/` too, restored with it) |

`xds clean PROJECT` deletes `cache/`. Snapshots are kept until deleted (the twenty newest
automatic ones; labelled ones for good).

### 5.1 `SlideMeasure`: what the render page reports

```ts
{
  slideId: string; width: number; height: number;
  nodes: {
    id: string; layer: Layer;
    box: Rect;                                    // px, after rotation (axis-aligned bounds)
    // type nodes
    lines?: { text: string; rect: Rect; baseline: number }[];   // the ink lines, from Range.getClientRects
    style?: { font: string; size: number; weight: number; lineHeight: number;
              letterSpacing: number; color: string; uppercase: boolean };
    overflow?: boolean;                           // text did not fit its box
    contentHeight?: number;                       // the laid-out text's height, px (box.h must hold it)
    inkPolygon?: [number, number][];              // treated or rotated text: the ink's corners on the canvas
    treated?: boolean;                            //   (after treatments, skew and rotation); masked by this ∩ alpha
  }[];                                            // render nodes: their canvas bounds from the scene meta
  layers: { image: string; type: string };        // the 2D layers' alpha masks, PNG paths, for masking checks
  backgroundOnly: string;                         // composite without the type layer, for contrast sampling
}
Rect = { x: number; y: number; w: number; h: number };
```

The browser lays out the text, so the browser measures it. The audit never estimates text
geometry in Python. Where each product landed comes from the scene renderer's meta, the same
numbers the editor picks objects with. `xds measure` asks the same page for a text-only
`SlideMeasure` (`/render?slide=<id>&layers=type`: only the type layer is mounted, so no scene,
`layers` or `backgroundOnly`) and is not cached.

---

## 6. Migration

`schemaVersion` is an integer. `xds migrate` upgrades a project in two passes:

1. **Explicit steps** (`xds/migrate/steps/m0002_*.py`, …): one small pure function per version,
   `def upgrade(doc: dict, report: Report) -> dict`, for structural changes that no default can
   express. **v1 → v2** (`m0002_v1_to_v2.py`, for XDS 1 files with `"schemaVersion": "1.0"`) is
   one such step. It nests `nodes` under their slides (ordered by the old `order`), merges
   `scene-data.json` into `objects`/`materials` (a scene object whose asset is a `.glb` becomes a
   model), turns the first visible render node's camera into a free `Slide.camera`, keeps per-slide
   object transforms as render-node poses, maps each slide's light rig to the nearest `look` with
   the key light's angle and elevation, turns `publishTarget` into `format` and `canvas.background`
   into `Slide.background`, writes each v1 text style out with the size, weight, line height,
   tracking and case v1 drew it with, renames design params that clash with v2 built-ins (in the
   SVG too, backed up), and converts `Material.color` from RGBA floats to hex. After writing, the
   runner fetches the fonts the roles name into the font library (v1 loaded them from Fontshare at
   render time), and moves the v1-only files (`scene-data.json`, `review-state.json`,
   `project-scene.py`, and v1's `AGENTS.md`) into the backup folder, writing the current `AGENTS.md`.
   **v2 → v3** (`m0003_ground_paints_canvas.py`) removes `Slide.background`: a slide whose ground
   already covers the canvas drops it (it was never visible); any other slide gets a `solid`
   ground node in that color at the back, so it looks exactly as before.
   **v3 → v4** (`m0004_scene_paints_backdrop.py`): the scene renderer draws the backdrop. Pattern
   backgrounds (any design but the plain starters `solid`, `grain-solid`, `sweep`, `spotlight`)
   are removed outright, colors included; a slide that showed only a pattern takes
   `project.backdrop`, and the report names each slide and the pattern it lost. Each slide's
   plain background (its back full-canvas plain ground node, else the master's) becomes its
   backdrop: the design's color param named like a wall or base (`wall`, `base…`, `bg`,
   `background…`, `sky…`, `ash…`, `color`), else its first color param, with the node's value
   over the default; `sweep` and `spotlight` become a `sweep`, `solid` and `grain-solid` a
   `solid`. The most common becomes `project.backdrop`, the others slide overrides. Ground nodes
   go (and relations to them, and groups left empty), `layerOrder` and `lighting.shadow` go
   (`shadow: "none"` becomes `backdrop.shadow: false`), `data.stack` moves to `layout.stack`, and
   `designs/` moves into the backup. A project with no plain background at all is left unwritten
   (`MIGRATION_UNRESOLVED`): a pattern's color is never taken for the backdrop.
2. **Conform pass** (`xds/migrate/conform.py`), which runs after every migration and also on its own
   (`xds migrate --conform`). It walks the document against the current models and, to the best
   of its ability:
   - **renames** a field when the old name is listed in that field's `aliases`
     (`Field(validation_alias=AliasChoices("box", "transform"))`);
   - **fills** a missing required field from its declared `default` or `default_factory`;
   - **drops** unknown fields, recording each one with its value;
   - **reports** anything it cannot resolve (a missing required field with no default, a value of
     the wrong type) as `MIGRATION_UNRESOLVED` with the JSON path, and leaves the file unwritten.

Renaming or adding a field therefore usually needs **no migration code**. Add an alias or a
default to the model, and the conform pass applies it.

A run that applies a version step also replaces the project's `AGENTS.md` with the current
template (the old one goes into the backup), since it is the only guide a project's agent reads.

Every run writes a backup (`.migrate-backup/<stamp>/`) and a report listing renamed, defaulted,
dropped and unresolved paths. `--dry-run` prints the report and a unified diff without writing.
`--all` migrates every project under the projects directory.

---

## 7. In-memory models (not persisted)

### 7.1 `StudioState` (`apps/studio/src/store/`)

A zustand store with the `zundo` middleware for undo and redo, split into slices:

| Slice | Holds |
| --- | --- |
| `document` | `project`, `baseHash` (hash of the last loaded/saved file), `dirty` |
| `selection` | `mode`, `activeSlideId`, `selectedIds: string[]` (multi-select, within one layer), `transformMode` (what dragging a 3D object does: move, turn, size), `clipboard` (copied nodes of one layer, or a copied slide; editor-only, cleared when another project opens) |
| `scenes` | per slide: the newest scene picture (URL, `SceneMeta`, quality, and the scene signature it was rendered for), what is rendering, the final's progress, an error (`store/scene.ts`; never saved, not in undo) |
| `view` | `zoom`, `snap`, `showGuides`, `hiddenLayers` (layers switched off on the canvas while editing; never saved), `inspectorTab`, `commandPaletteOpen` |
| `audit` | the latest `AuditReport`, `auditing`, `liveFindings` (the live rules' preview for the active slide, design-rules §2.1; never saved, not in undo) |
| `jobs` | running/finished exports with their progress lines |

Undo history covers `document.project` only. `dirty` is `project !== savedProject`.
`layout` holds where the active slide's related nodes landed (pins, aligns, stacks, fit, flow
groups: every decided box field, with the line, anchor edge, stack base or group box that decided
it), as the stage reports it, and `ink` each text block's measured ink, so attaching measures
from what is drawn; both are view state (never saved, not in undo). When it changes, the decided fields of those nodes'
`box` are updated in `project` and `savedProject` alike (`syncLayout`), without an undo step and
without making the document dirty. `fitted` holds the sizes `fitWidth` chose for the active
slide's text blocks, the same way (view state, for the inspector only). There is no
per-path pending-edit ledger and no three-way rebase (see [dataflow §2](./dataflow.md#2-input-an-agent-editing-files)): the file on disk is the
truth, and an outside change simply reloads.

### 7.2 The scene loop

There is no 3D engine in the editor. `store/scene.ts` watches the document: when the active
slide's **scene signature** changes (everything the scene depends on: the format size, its
backdrop and light, its camera, its visible render nodes and the objects, assets, materials and
screens they use), it asks `POST /api/scene` for an EEVEE preview at once (one request in flight,
always for the newest state) and, once the document has been still for 450 ms and no gesture is
running, for the Cycles final. Each answer is kept per slide and shown at once; a preview never
replaces the final of the same state. Text and 2D edits change no signature and ask for nothing.

A completed gesture writes the numbers it changed (`camera`, `place`, `pose.rotation`,
`lighting`) as one undo step; picking and outlines read the hulls in the latest picture's
`SceneMeta`. Selection and hover are never serialized.
