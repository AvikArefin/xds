# Scene

**Blender owns the scene.** Everything 3D about a slide (the products and their poses, the set,
the lights, the world, the camera, the render settings) is a Blender scene in a `.blend` file;
project.json only names which scene each slide shows. xds renders it and draws the slide's
images and type over it.

Code: `xds/scene.py` (render spec, cache key), `xds/render3d.py` (Blender processes),
`xds/scenefile.py` (what the files hold, the changes xds makes), `xds/blender/` (scripts that run
inside Blender), `apps/studio/src/store/scene.ts` (the editor's render loop).

---

## 1. What lives where

| Where | What |
| --- | --- |
| `project.json` | `"blend": "scene.blend"`; on each slide `"scene": "<Blender scene name>"` (required) and optionally `"blend": "scenes/<name>.blend"`. No 3D fields and no render nodes: products are not nodes |
| `scene.blend` | one Blender scene per slide (slides may share one): products, set (floor, sweep, world color, shadow catcher), lights, world, active camera, engine, samples, color management |
| `screens/<id>/` | pages shown on device screens (§5) |
| `assets/models/<id>.glb` | a project's own model, converted and checked; the scene holds an imported copy |
| `xds/library/models/<id>/model.blend` | a shipped device model as a Blender library, linked into scenes (§4) |

Blender renders one image per slide and the browser draws the 2D and type over it, so a text
edit never re-renders a scene. xds knows the scene's colors only from its picture, so the default
text color is the brand's `ink`, else the brand color with the best contrast on white.

## 2. Rendering

xds renders **the scene camera's view at the slide's format size**, and tells Blender only what
belongs to the slide (`scene.slide_spec`): the file, the scene name, the size, the screens the
scene shows (PNGs and orientations) and the library files it links.

| | Engine | Size | Used by |
| --- | --- | --- | --- |
| `preview` | EEVEE, 16 samples | ≤ 800 px on the long side | the editor, at once after a change |
| `final` | the scene's own engine and settings | the format's size | the editor once still, `xds render`, `audit`, `export` |

In a preview, shadow catchers are made **invisible to the camera**, not hidden: EEVEE would draw
them as plain surfaces, and hiding them would take the floor out of the reflections and darken a
glossy product. A scene without an active camera can't render; a final asking for a GPU that
isn't there renders on the CPU, with a warning in the render's meta.

`worker.py` runs in `blender -b` and reads JSON commands: `info` (each scene's camera, engine and
screen meshes; linked and missing library files) and `render` (with progress while Cycles
samples). It keeps the .blend loaded, reopens it when it changes on disk, and relinks library
models (§4). `SceneRenderer` keeps one worker per quality, so previews and finals render side by
side. Requests for one slide are **latest-wins**: a waiting one is dropped when a newer arrives,
and a final still rendering an older state is stopped and its worker replaced (warmed with a tiny
Cycles render). Blender 4.2 or newer: `XDS_BLENDER`, else `blender` on the PATH or the usual
install places.

**Cache.** Renders live in `cache/scene/<key>.png` + `.json`. The key hashes the .blend and the
library files it links (by content), the scene name, the size, the screen PNGs and orientations,
the quality and the renderer's code, so a slide re-renders only when one of those changed, in
any command and across formats of the same size. What a .blend holds is cached per file
fingerprint (`info-<fingerprint>-<renderer>.json`). `xds check` reads only that and never starts
Blender; a file not yet described is checked by its first render.

## 3. The editor and Blender saves

The scene loop watches each slide's **scene signature**: the format size, the slide's file and
scene, the project's screens, and `sceneHash` (the `.blend` files at the root and in `scenes/`,
and `screens/`). Text and 2D edits change none of it. On a change it asks for a preview at once
and the final once things are still (450 ms, not during a gesture). The canvas shows the newest
picture it has, an older one meanwhile, never a blank; a preview never replaces the final of the
same state.

When Blender saves, the server's file watcher sends the SSE `changed` event with
`{ hash, fileHash, sceneHash }`. If project.json is unchanged, the editor keeps the document,
takes the new `sceneHash`, reads the scene list again and re-renders the active slide's scene;
otherwise it reloads the project as for any outside change.

`xds scene open` (the editor's **Open in Blender**) starts Blender on the file with `open.py`:
library models relinked, the slide's scene shown, and the xds models folder registered as the
asset library "xds models" (Link). **A .blend open in Blender while xds changes it** (§6): use
File ▸ Revert there before saving, or Blender's save overwrites the change.

## 4. Library models

Shipped models (`model.glb` + `model.json`) are **linked**, never copied. `model.blend` is built
on demand when missing or older than either (`blender/library.py`; not committed): one
asset-marked collection and a root empty, both named after the id, the parts under it. A scene
links the collection and makes a **library override**, so the model can be posed and its parts
moved while meshes and materials stay in the library. The link is an absolute path:
`libs.relink` points it at this xds's copy before every render, tool run and `open`; a link it
can't resolve is an error, never a missing product.

A project's own model is converted to `.glb`, optionally turned, scaled and grounded, checked,
kept as `assets/models/<id>.glb` and **imported** into the scene. Replacing the file
(`--replace`) leaves scenes that imported it unchanged until it is imported again.

## 5. Device screens

A mesh shows a screen when its custom property **`xds_screen`** names an xds screen id. xds
renders the page (`screens/<id>/index.html` to `cache/screens/<id>-<key>.png`) and the worker
paints it on the mesh as **emission**:

- **Colors as designed**: the texture goes through the inverse of the view transform (`Standard`,
  or the inverse "Khronos PBR Neutral" curve in `color.py`) with the exposure undone. The
  brightest saturated colors come out a little darker under PBR Neutral, hue kept; any other view
  transform gets a warning.
- **Orientation**: a screen's `landscape-left` / `landscape-right` rotates the texture a quarter
  turn, so the page reads upright on a phone turned in Blender.
- In library files the property is marked **overridable**, so a linked override keeps it and can
  change it per scene.

## 6. Changes xds makes to a .blend

xds makes a few changes for an agent or to save a person some clicks. Each is one run of `blender/tool.py` on the file: library models relinked (a missing one refuses
the run), the change, a save (Blender keeps the previous version as `.blend1`). They are not
editor undo steps.

| Change | What it does |
| --- | --- |
| `new-scene` | a full copy of a scene: its own objects, lights and camera, sharing meshes and materials (make one single-user in Blender before changing it in one scene only) |
| `add-model` | a model at the scene origin under a new empty (`--name`): a library model linked and overridden, or a project model imported (its lights and cameras dropped). `--screen ID` sets `xds_screen` on its screen meshes (those `model.json` lists; for a project model, meshes named `…Screen`) |
| `run` | any Python with `bpy` and the file open; every scene is evaluated first so world matrices are current, and what the script prints comes back. Saves only with `--save` |

| CLI | API |
| --- | --- |
| `xds scene list PROJECT`: each file's scenes (camera, engine, screens), the slides using each, names the file lacks | `GET /api/scenes` |
| `xds scene open PROJECT [--slide S]` | `POST /api/scenes/open` |
| `xds scene new PROJECT NAME --from SCENE` (then set the slide's `"scene"`) | `POST /api/scenes/new` |
| `xds scene add-model PROJECT SCENE FILE --id ID [--name --screen --height --front --scale --ground --replace]` | `POST /api/models/import` |
| `xds scene add-model PROJECT SCENE --library ID [--name --screen]` | `POST /api/models/library` |
| `xds scene run PROJECT SCRIPT [--save]` | |
| | `POST /api/scene`: one slide's render, `{ slideId, quality, project? }` |

`--blend F` picks another file than the project's. `xds check` reports `UNKNOWN_SCENE`,
`UNKNOWN_SCREEN`, and a scene file that is missing, not a `.blend` or outside the project.

## 7. Migration from v4

v4 described each slide's scene in project.json and rebuilt it for every render. Step `m0005` builds `scene.blend` from those settings once, with the code v4 rendered with
(`migrate/v4scene.py`, `blender/legacy/`), so finals match the v4 renders:

- one scene per slide, **named after the slide id**, set as the slide's `"scene"`;
- each render node an empty named after it, posed and placed as v4 framed it; library models
  linked, project models imported;
- the look's softboxes (`Key light`, `Fill light`, …), its gray room as the world, `Camera`;
  Cycles with the project's samples and denoising, PBR Neutral, brightness as the exposure;
  `xds_screen` on screen meshes that showed a page;
- a `solid` backdrop: the world color the camera sees, set through the inverse tone curve so it
  keeps its exact hex (`color.py`, `legacy/build.py`), and a `Shadow catcher`; a `sweep`: the
  `Backdrop` with its light-linked wall and floor lights.

project.json loses every 3D field, the render nodes, the model assets (files stay in `assets/`)
and relations anchored to a render node; the original stays in `.migrate-backup/`.

## 8. Building a scene

**The template** (`xds/resources/template/scene.blend`, built by
`scripts/build_template_scene.py` with the migration's builder): scene `s1`, a paper-colored
studio. Area lights `Key light`, `Fill light`, `Top light`, `Rim light`; a gray room as the
world, with the camera seeing `paper` (`#F2F1EE`) exactly; Cycles, 128 samples, denoised; Khronos
PBR Neutral, exposure 0.

**Conventions**: meters, Z up, the floor at `z = 0`, a product's front facing −Y. Name what you
add. The camera is the frame: move it or change its focal length to place the product, leaving
room where the layout puts text.

- **Area lights are softboxes**: large and close for soft shadows and broad highlights; size them
  in proportion to the product.
- **Reflections show the studio**: metal and glass look like the lights and world they reflect.
  Side strips draw crisp edges; a rim light separates a dark product from a dark set.
- **Exposure** brightens everything and never adds shape: fix the material or the lights.
- **A flat color behind the product**: the world color seen by the camera, plus a shadow catcher
  plane. Under `Standard` (look None, exposure 0) a color seen directly shows as its exact hex;
  screens need `Standard` or PBR Neutral (§5).
- **A sweep** (floor curving into a wall) gives a photographic look: a real floor and shadow.
