# Lighting and backdrops

The goal: **drop in a model and get a studio product shot without touching anything.** This page
explains how the scene is rendered, lit and framed, and what the products stand in front of.

Code: `xds/blender/` (the renderer, `worker.py`, and its plain-Python parts, `looks.py` and
`framing.py`), `xds/scene.py` (what a slide's scene is, and its cache key) and `xds/render3d.py`
(the Blender processes).

---

## 1. The renderer

Blender renders the scene: the products and the backdrop, with their light and shadows. The
browser never draws 3D; it draws the 2D layers and the type over the rendered image. So there are
two rasterizers with one job each, and the boundary between them is one image per slide:

| | Renders | With |
| --- | --- | --- |
| **Blender** | the scene: backdrop, products, light, shadows, device screens | Cycles for the final, EEVEE for previews |
| **The browser** | images, ornaments, type | the same `SlideStage` in the editor, the headless render and the export |

Text is laid out, measured and edited constantly; light is expensive to compute and cheap to
keep. Keeping them apart means a text edit never re-renders a scene, and the scene never has to
understand text.

### 1.1 What Blender gets

`xds/scene.py` turns a slide into a **spec**: the canvas size, the resolved backdrop and
lighting, the camera, and the slide's visible render nodes with their poses, `place`, `parts`,
`animation` and device screens (as rendered PNGs), every file as an absolute path. Text, images
and 2D relations are not in it.

The **scene key** is a hash of the spec with every file replaced by its content hash, plus the
quality and the renderer's own code. Renders are cached as `cache/scene/<key>.png` and `.json`,
so a slide renders again only when something Blender sees changed, in any command, the editor
included, and across formats of the same size.

### 1.2 Two qualities

| | Engine | Size | Used by |
| --- | --- | --- | --- |
| `preview` | EEVEE, 16 samples | at most 800 px on the long side | the editor, while you drag or type |
| `final` | Cycles, `render.samples` (128) with adaptive sampling and denoising, on the GPU | the format's size | the editor at rest, `xds render`, `audit`, `export` |

On an Apple M4 a preview takes about 0.2 s and a final about 10 s for a phone on a slide. A slide
whose backdrop is `solid` and that has no products needs no render at all: its scene is its color.

### 1.3 The worker

`xds/blender/worker.py` runs inside Blender (`blender -b --factory-startup --python worker.py`)
and reads one JSON command per line. It keeps its scene between commands: models are imported
once per render node and posed from their rest state each time, so dragging re-renders without
re-importing. `xds/render3d.py` runs one worker per quality (previews and finals render side by
side) and answers from the cache when it can. Requests for one slide are **latest-wins**: a
request still waiting when a newer one arrives is dropped, and a Cycles render running for an
older state of that slide is stopped and its worker replaced (warmed with a tiny render, so the
next final doesn't pay for loading GPU kernels).

The worker reports, next to the PNG, where each render node landed on the canvas (its bounds and
the convex hull of its projected vertices), the camera it used and the floor line. The editor
picks and outlines objects with that; the audit reads the bounds.

`XDS_BLENDER` names the Blender executable; otherwise xds looks for `blender` on the PATH and in
the usual install places. Blender 4.2 or newer.

---

## 2. Lighting

### 2.1 A virtual photo studio

Each **look** is a fixed arrangement of softboxes (area lights) around the product, read as a
lighting diagram in `looks.py`:

| Look | Use for | Arrangement |
| --- | --- | --- |
| `softbox` (default) | anything, especially catalog shots | large key 45° off-axis, large dim fill opposite, overhead panel, faint rim |
| `contrast` | premium or editorial products, glass, metal | narrower key, fill one stop lower, two vertical strip lights for crisp edge reflections |
| `rim` | dark products on dark backdrops | weak front light, two strong back strips that outline the silhouette |
| `bright` | white or light products, high-key e-commerce | very large key, strong fill, bright room; nearly shadowless |

Every look is normalized to the same **energy budget** (Σ intensity × area), so switching looks
changes the character of the light, not its level. Around the softboxes is a gray room (the
world), never black, so nothing goes fully dark: `rim` 0.24, `contrast` 0.30, `softbox` 0.42,
`bright` 0.62.

**Scale-aware.** The softboxes sit five subject radii from the subject's center and are sized in
proportion, so each keeps its solid angle; an area light's power follows its area
(`P = L · π · A`), so the light on the product is the same for a 3 cm ring and a 2 m chair.

**Shadows are real.** The softboxes cast them: parts shadow each other, recesses darken, and the
product shadows the backdrop. Glass, metal and plastic get real reflections and bounce light.

**Tone.** The view transform is Khronos PBR Neutral, designed for e-commerce: base colors render
true and only real highlights roll off. `brightness` is the exposure.

### 2.2 The knobs (all optional)

| Field | Range | Default | What it does |
| --- | --- | --- | --- |
| `look` | see above | `softbox` | the arrangement |
| `angle` | 0–360° | 35 | rotates the whole rig around the subject's vertical axis |
| `elevation` | 0–80° | 30 | raises or lowers the key |
| `brightness` | −1…+1 stop | 0 | exposure; the only brightness control |
| `tint` | brand color token | none | tints the room and the fill, so reflections pick up the brand |

`project.lighting` sets the default and `Slide.lighting` overrides individual fields. In the
editor, hold `L` and drag on the canvas to swing the rig (`angle` sideways, `elevation` up and
down); previews follow the drag.

### 2.3 What to expect

- **`angle` is world space**, the same convention as the camera's `yaw`, and doesn't follow the
  camera: `angle` equal to `yaw` puts the key at the camera.
- **Reflections show the studio**: the softboxes and the gray room, and a `sweep` backdrop (real
  geometry). On a dark set, metal under `bright` reflects a light room; prefer `contrast` or `rim`.
- **`brightness` lifts everything together.** It never adds shape; fix the material, the look or
  the angle instead.
- **Device screens are light, not surfaces.** A screen's page is drawn as emission, corrected for
  the view transform (its inverse is applied to the texture, and the exposure undone), so the
  page's colors come out as designed. The brightest saturated colors (`#ff0000`) are out of the
  transform's reach and come out a little darker with their hue kept.

---

## 3. Framing: the auto-camera

A slide's camera has two modes (`Slide.camera`, [data models §2.9](./data-models.md#29-camera)).

**`frame` (default).** You say *where the product should appear*, and the camera works out the
rest:

```ts
{ mode: "frame", x: 50, y: 55, height: 55, yaw: 25, pitch: 12, fov: 30 }
//            subject center at (x, y)% of the canvas, subject height = 55% of canvas height,
//            viewed from 25° to the right and 12° above
```

`framing.py` takes the corners of every visible mesh's bounding box, looks at their center from
`yaw`/`pitch`, refines the distance until the projected points span `height`, then **shifts the
lens** (Blender's camera shift) so the projected center lands on `(x, y)`. Shifting the lens, not
the camera, keeps the perspective the same wherever the product sits. The narrow default `fov`
(30°, about an 85 mm lens) avoids wide-angle distortion.

In the editor, dragging the empty canvas orbits (`yaw`/`pitch`), right-dragging moves the product
on the canvas (`x`/`y`), the wheel resizes it (`height`), and dragging the product itself moves
it. All of these stay plain percentages and angles an agent can write ("move the product to the
right third and make it smaller" is `x: 67, height: 45`).

**`free`.** An explicit `position` / `target` / `fov` for shots frame mode can't express. In the
editor, orbiting turns the camera around its target and the wheel moves it closer.

**Several subjects: `place`.** Give each render node a `place` (`{ x, y, height }` in canvas
percent). The camera is set first from the nodes without one (or, when every node is placed,
looking at the origin from `yaw`/`pitch`, far enough to show the largest at about its size); then
each placed object is scaled about its center and moved on the plane through the camera target
that faces the camera, until its projected bounds are centered on (`x`, `y`) with `height`% of
the canvas height (`place_object`, a few fixed-point steps). All share one perspective. Its
`pose.rotation` still applies; position and scale are the place's. Dragging a placed object in
the editor moves its `place`; the wheel over it sizes it.

There is one implementation of this math, in the renderer: Blender is the only thing that draws
3D, so it is the only thing that frames it.

---

## 4. Backdrops

What the products stand in front of: part of the scene, rendered with it.

```ts
backdrop: { kind: "solid" | "sweep"; color: string; floor?: string; shadow?: boolean }
```

- **`solid`** is the color, flat and exact to the hex. The scene renders with a transparent film
  and a **shadow catcher** on the floor under the products, and the stage draws the color under
  it, so the products' shadows fall on it (`shadow: false` leaves them off; a camera below the
  floor sees no catcher). A solid slide without products needs no render.
- **`sweep`** is a seamless studio paper roll: a floor, a quarter-circle cove and a wall, placed
  opposite the camera and scaled to the subject and the camera distance, in `color` (the wall)
  and `floor` (default: the wall's color), blending up the cove. Like a studio set it has its
  own lights, which light only the sweep (light linking): a background light behind the subject
  that brings the wall right behind it to about 90 % of its color, falling off towards the
  edges, and a floor light overhead at about 75 %. The products keep the look's light, and still
  cast their shadows on the floor.

`project.backdrop` is the default and `Slide.backdrop` overrides fields. A color is a brand token
or `#rrggbb`.

There are no background layers, designs or patterns any more: a gradient, a glow or a texture
behind a product is a property of the set and the light, and anything graphic belongs on the 2D
layer, in front of the scene.

### 4.1 Rules of thumb

- Keep text on calm parts of the scene: contrast is measured against the real pixels behind each
  line (`LOW_CONTRAST`), at its weakest point.
- Separate the product from the backdrop by value, not just hue: a dark product on a light sweep,
  or the `rim` look on a dark one.
- A sweep in a brand color reads as a set; a solid in a brand color reads as a graphic. Pick one
  per deck.
