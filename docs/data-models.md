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
    BL["scene.blend · scenes/*.blend<br/>the slides' Blender scenes"]
    SC["screens/&lt;id&gt;/<br/>device screen pages"]
    AS["assets/ · fonts/<br/>images, model files, font files"]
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
  BL & SC -->|"Blender renders the slide's scene"| SN
  SN -->|"the picture + SceneMeta"| ST
  ST -->|"PUT /api/project (Cmd/Ctrl+S)"| PJ
  PJ & BL & SC & AS -->|"Blender (scene) + Playwright (2D, type)"| RN
  RN -->|"measure + rules"| AU
  RN -->|"export"| EX
```

**Key idea:** `project.json`, the scene files (`*.blend` at the root and under `scenes/`),
`screens/`, `assets/` and `fonts/` are source. Everything else is a cache and can be deleted at
any time: slide renders and the audit under the **source hash** (a SHA-256 over all of those
files), and scene renders under their **scene key** (what Blender renders for a slide,
`cache/scene/`). Two more folders hold copies of the source rather than derived data:
`.snapshots/` (restorable copies of `project.json`, `screens/` and the scene files, taken by hand
and before a big save; `xds snapshot`, `xds restore`) and `cache/targets/<preset>/` (the source
reflowed to another format, rebuilt on demand by `xds export --format`; see
[design rules §1.4](./design-rules.md#14-xds-reflow)).

A project directory may also contain a `sources/` folder (scripts, other `.blend` files, original
`.gltf` exports, reference images). The app ignores it: it is not validated, not hashed and never
read.

---

## 2. `project.json`: `Project`

Unknown fields are rejected (`extra="forbid"`). The migrator, not the gate, handles fields that
were dropped or renamed (see §6).

| Field | Type | Notes |
| --- | --- | --- |
| `schemaVersion` | `5` | integer; bumped by every migration step |
| `id` | `string` | non-empty, `[a-z0-9-]+` |
| `name` | `string` | non-empty |
| `description` | `string` | default `""` |
| `createdAt` / `updatedAt` | ISO 8601 | `updatedAt` is set by save |
| `format` | `Format` | the deliverable size; the only canvas there is |
| `brand` | `Brand` | color tokens + type roles |
| `fonts` | `FontFile[]` | font files under `fonts/` |
| `assets` | `Asset[]` | images and SVGs under `assets/` |
| `screens` | `Screen[]` | UI mockups shown on device screens (§2.10) |
| `blend` | `string?` | the `.blend` holding the slides' scenes, e.g. `"scene.blend"` (§2.6) |
| `rules` | `RuleOverrides?` | per-project changes to audit thresholds (see [design rules](./design-rules.md)) |
| `master` | `Master?` | nodes every slide shows (§2.11) |
| `slides` | `Slide[]` | min 1; **array order is slide order** |

Removed in v2: `canvas` (merged into `format`), `publishTarget` (now `format`), `layout` tokens
(now derived from `format`, see [design rules §1](./design-rules.md#1-numbers-derived-from-the-format)),
`scene` link, and the separate `scene-data.json`. Removed in v4: the ground layer and its
`designs/`, `layerOrder` (the order is fixed: the scene, images, type), `Lighting.shadow` and
`TypeData.stack` (it is `layout.stack`). Removed in v5: everything 3D (`lighting`, `backdrop`,
`render`, `materials`, `objects`, the `model` asset kind, `Slide.lighting`, `Slide.backdrop`,
`Slide.camera` and render nodes). It lives in the scene file, which Blender owns (§2.6).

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
Asset    = { id: string; path: string; kind: "image" | "svg" };                 // under assets/, or xds:…
```

Paths are project-relative, must not contain `..`, and must exist. The one exception is an asset
or font path starting with `xds:` (`xds:brands/cortextech/full-logomark.svg`): it names a file in
the library that ships with xds, which projects reference instead of copying (see
[agent guide §2.1](./agent-guide.md#21-the-brand-logo)). 3D models are not assets: they live in
the scene file (§2.6). Fonts are files on disk rather than a network stylesheet, so a headless
render is deterministic and works offline. Like the device models, they live with xds, not in
each project: `xds fonts fetch PROJECT FAMILY` downloads a Fontshare family once into the font library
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
  scene: string;                     // the Blender scene behind the slide, by name (§2.6)
  blend?: string;                    // "scenes/<name>.blend": a scene file of its own; default project.blend
  nodes: Node[];                     // this slide's 2D content: image and type nodes
  exceptions?: Exception[];          // waived slide-level (composition) rules, see design-rules §7
  groups?: Record<string, Group>;    // flow groups its nodes can join (§2.5b)
  master?: false | string[];         // leave the project's master nodes off (all, or these ids) (§2.11)
}
```

There is **no page color and no background node**: the slide's scene paints every pixel behind
the 2D layers. A new slide shows the same scene (and `blend`) as the slide it follows, until it
gets its own.

Nodes are **nested under their slide**. Within one layer, array order is z-order (later is in
front); the layers always stack scene → images → type. No ordering rule spans layers, so
appending a node anywhere in `nodes` is always valid.

### 2.5 `Node`: the editable unit

A node is a discriminated union on `layer`, and every node is 2D: `image` or `type`. The `Layer`
type still has `render`, which names the scene layer (the editor's Scene mode, `showLayers`), but
no node has it.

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
```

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

### 2.6 The scene file: `blend` and `Slide.scene`

```ts
project.blend?: string;   // "scene.blend": a project-relative .blend
Slide.scene: string;      // a Blender scene in that file, by name (usually the slide's id)
Slide.blend?: string;     // "scenes/<name>.blend": the slide's own file instead of the project's
```

The `.blend` holds one Blender scene per slide, and **Blender owns everything in it**: the
products and their poses, the set (floor, wall, sweep, world color), the lights, the world, the
camera and the render settings (engine, samples, color management). project.json describes none
of it. xds renders the scene camera's view at the format's size: previews in EEVEE, finals with
the scene's own engine and settings ([scene](./scene.md)). Only `*.blend` files at the project
root and under `scenes/` are source; Blender's `.blend1` backups are not.

Models live in the scene file too. A library device model (`xds/library/models/<id>/`:
`model.glb`, `model.json`, and `model.blend`, built from the GLB on demand and not committed) is
**linked** into a scene with a library override, never copied. A project's own model file
(`.glb`, or `.gltf` converted to `.glb`; Collada is not accepted) is checked, kept at
`assets/models/<id>.glb` and imported into the `.blend` (`xds scene add-model`).

The gate checks the paths (`SCENE_FILE`: not a `.blend`; `PATH_ESCAPE`; `MISSING_FILE`;
`NO_SCENE_FILE`: a slide with no `blend` when the project has none). From what Blender last
reported about the file (`cache/scene/info-*.json`, §5; the gate never starts Blender) it also
reports `UNKNOWN_SCENE` (the file has no scene of that name) and `UNKNOWN_SCREEN` (a mesh's
`xds_screen` names no project screen, §2.10); a file never described yet is checked by the render.

§2.7 to §2.9 (pose, objects and materials, lighting and backdrop, camera) described v4's 3D in
project.json and are gone with it; §2.10 and §2.11 keep their numbers.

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
(874 × 402 for the iPhone 17 Pro) for a device turned on its side in its Blender scene:
`landscape-left` has the device's top on the left, `landscape-right` on the right. The worker turns
the texture 90° onto the portrait screen mesh so it reads upright, the aspect check compares the
swapped size, and the page gets `data-orientation="landscape"` on `<html>`.

A screen is a UI mockup that is applied as a texture to a device model's screen mesh. The page is
rendered to PNG by the headless browser at `width × height × scale` (`cache/screens/`, keyed by the
screen's own files and the project's fonts). A mesh shows it when its Blender object has the
custom property `xds_screen` set to the screen's id (`xds scene add-model … --screen ID` sets
it; `xds scene list` names each scene's screen meshes). The worker paints the page on that mesh
as **emission**, through the inverse of the scene's view transform (Standard, or Khronos PBR
Neutral's tone curve inverted) with the exposure undone, so UI colors come out as designed while
the device body is lit by the scene ([scene](./scene.md)). Each slide's scene sets its own, so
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
a slide node's only slide nodes.

---

## 3. Type relationships

```mermaid
erDiagram
  PROJECT ||--|| FORMAT : has
  PROJECT ||--|| BRAND : has
  PROJECT ||--o{ FONT_FILE : references
  PROJECT ||--o{ ASSET : references
  PROJECT ||--o{ SCREEN : contains
  PROJECT ||--o| BLEND_FILE : "blend"
  PROJECT ||--|{ SLIDE : "ordered"

  BRAND ||--|{ COLOR_TOKEN : contains
  BRAND ||--o{ TYPE_ROLE : contains
  TYPE_ROLE }o--|| FONT_FILE : "font"

  SLIDE }o--o| BLEND_FILE : "blend (its own)"
  SLIDE }o--|| BLENDER_SCENE : "scene (by name)"
  SLIDE ||--o{ NODE : "nodes[]"

  BLEND_FILE ||--|{ BLENDER_SCENE : holds
  BLENDER_SCENE }o--o{ SCREEN : "meshes' xds_screen"

  NODE ||--o| IMAGE_DATA : "layer=image"
  NODE ||--o| TYPE_DATA : "layer=type"
  NODE ||--o{ EXCEPTION : "waived rules"

  IMAGE_DATA }o--|| ASSET : "asset (image|svg)"
  TYPE_DATA }o--|| TYPE_ROLE : "role"
```

---

## 4. Designs (removed)

v3 drew backgrounds from SVG designs in `designs/`. Since v4 there are none: the background is
part of the rendered scene (§2.6). `xds migrate` carries each slide's plain background color over
into its scene (v4's backdrop, which v5 builds into the `.blend`), removes every pattern
background outright, and keeps the design files in its backup.

---

## 5. Derived artifacts

Slide renders and the audit live under `cache/<hash>/`, where `<hash>` is the current source hash.
Changing any source file changes the hash, so stale results are never read. They are simply in a
different folder. Scene renders and device screens are keyed by what they depend on (the scene
key, a screen's own files), so they survive edits elsewhere.

| Path | Written by | Contents |
| --- | --- | --- |
| `cache/scene/<key>.png` | the scene renderer (Blender) | a slide's scene: its camera's view at `format` size (a preview smaller); transparent where the scene's film is |
| `cache/scene/<key>.json` | the scene renderer | `SceneMeta`: `{ width, height, scene, engine, scale, seconds, transparent, screens: { object: screen id }, warnings }` |
| `cache/scene/info-<file>-<renderer>.json` | the scene renderer (`describe`) | what a `.blend` holds: its scenes (camera, engine, screen meshes), the libraries it links, missing files; keyed by the file's content and the renderer's code, read by the gate |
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
| `cache/targets/<preset>/` | `xds render` / `audit` / `export` `--format` | a target project: the reflowed `project.json`, `target.json`, and the source's `screens/`, `assets/`, `fonts/` and scene files mirrored by hard link; rebuilt when the source changes |
| `.snapshots/<stamp>[-label]/` | `xds snapshot`, a big save, `xds restore` | a copy of `project.json` and `screens/`, the scene files it holds (`scenes.json`; each version stored once in `.snapshots/blobs/<hash>.blend`), and a `snapshot.json` record (not derived: the source as it was; an older one may hold `designs/` too, restored with it) |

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
  }[];                                            // image and type nodes only
  layers: { image: string; type: string };        // the 2D layers' alpha masks, PNG paths, for masking checks
  backgroundOnly: string;                         // composite without the type layer, for contrast sampling
}
Rect = { x: number; y: number; w: number; h: number };
```

The browser lays out the text, so the browser measures it. The audit never estimates text
geometry in Python. The scene has no nodes here: the audit sees it only as pixels. `xds measure`
asks the same page for a text-only `SlideMeasure` (`/render?slide=<id>&layers=type`: only the
type layer is mounted, so no scene, `layers` or `backgroundOnly`) and is not cached.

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
   **v4 → v5** (`m0005_blender_owns_the_scene.py`): Blender owns the scene. The step asks the
   runner to build `scene.blend` from the v4 settings (`report.blend`; `migrate/v4scene.py` runs
   v4's own scene builder, kept in `xds/blender/legacy/` for this alone): one Blender scene per
   slide, named after the slide id, with readable object names (`Key light`, `Backdrop`,
   `Shadow catcher`, `Camera`), a library model linked, a project model imported, and
   `xds_screen` on each screen mesh that showed a page. It then sets `blend: "scene.blend"` and
   each slide's `scene`, and drops `lighting`, `backdrop`, `render`, `materials`, `objects`, each
   slide's `lighting`, `backdrop` and `camera`, the render nodes (slides and master), the model
   assets (their files stay in `assets/`), the relations anchored to a render node and the flow
   groups that leaves empty. If Blender fails, nothing is written (`MIGRATION_UNRESOLVED`); a
   `scene.blend` already there goes into the backup, and `--dry-run` builds nothing.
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
| `document` | `project`, `hash` (the source hash), `fileHash` (project.json's, sent as a save's `baseHash`), `sceneHash` (the scene files and screen pages, dataflow §8), `sceneFiles` (what `GET /api/scenes` reports), `dirty` |
| `selection` | `mode`, `activeSlideId`, `selectedIds: string[]` (multi-select, within one layer), `gesturing` (a drag is running), `clipboard` (copied nodes of one layer, or a copied slide; editor-only, cleared when another project opens) |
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
slide's **scene signature** changes (everything the scene depends on: the format size, the
slide's `blend` and `scene`, `project.screens`, and `sceneHash`), it asks `POST /api/scene` for
an EEVEE preview at once (one request in flight, always for the newest state) and, once the
document has been still for 450 ms and no gesture is running, for the final with the scene's own
engine. Each answer is kept per slide and shown at once; a preview never replaces the final of
the same state. Text and 2D edits change no signature and ask for nothing.

The editor has no 3D controls: it names a slide's scene (the Scene inspector's picker), asks the
server to copy a scene ("New scene for this slide") or add a model, and starts Blender on it. A save in Blender changes `sceneHash` but not
`fileHash`, so the editor keeps its document, takes the new hash, and the loop re-renders
([dataflow §2](./dataflow.md#2-input-an-agent-editing-files)). Selection and hover are never
serialized.
