# XDS architecture

XDS is a local design editor for social-media graphics. Each slide stacks three layers: the
**scene** (the products in 3D and the backdrop they stand in front of, rendered by Blender), 2D
**images** (and drawn ornaments) and **type**. A layout is written as relations (pins, stacks,
aligns, groups) that resolve to boxes, so one source renders in every format; design rules run
live in the editor and in the audit, and their fixes apply as field writes. The result is
exported as PNG or PDF.

Everything runs on one machine: no cloud service, no database, and no LLM calls inside the
product. The persistent state is an ordinary project directory (`project.xds/`) that people and
LLM agents both edit. The editor is a view over those files, and the `xds` CLI is how an agent
renders, audits and exports without it.

Four principles shape every part:

1. **Files are the truth.** One `project.json` plus screens, assets and fonts. Everything else is
   a disposable cache keyed by a hash of what it depends on.
2. **Two rasterizers, one job each.** Blender draws the scene (light is expensive to compute and
   cheap to keep); the browser draws images and type (text is cheap to lay out and edited all the
   time). The boundary is one image per slide. The editor, the headless render, the audit
   measurements and the export draw the 2D with the same page in Chromium, over the same scene
   render, so they cannot disagree.
3. **One schema.** Pydantic models in Python validate files, generate the TypeScript types, and
   drive migration.
4. **Readable code over clever code.** Small modules, one job each, standard libraries for
   standard problems. A person should be able to walk the code from this page.

---

## 1. Repository layout

The workspace is an npm + uv monorepo. **npm** builds the TypeScript packages and the React app;
**uv** runs the Python package and CLI. Blender is a separate install the CLI finds.

```text
xds/
├── README.md                      # quickstart and CLI reference
├── package.json                   # npm workspaces: apps/*, packages/*
├── pyproject.toml                 # uv project: the `xds` Python package
│
├── packages/
│   ├── protocol/                  # @xds/protocol: only the TypeScript types generated
│   │   └── src/generated/         #   from xds/models.py (`xds schema --emit-types`)
│   └── editor-core/               # @xds/editor-core: pure functions, no React:
│       └── src/                   #   nodes (edits, copy, masters), layout (pins, aligns, stacks,
│                                  #   fit, groups), relations (attach where it is, follow a drag),
│                                  #   rules (the live text rules), snap (edges, gaps), treatments,
│                                  #   variants, typeSize, edits (fix writes), box ↔ px, backdrop,
│                                  #   pose and camera numbers
│
├── apps/
│   └── studio/                    # @xds/studio: React + Vite
│       └── src/
│           ├── App.tsx            #   editor shell
│           ├── store/             #   zustand store; scene.ts: the scene loop (previews, finals)
│           ├── api.ts             #   typed fetch client + SSE subscription
│           ├── stage/             #   the slide: <SlideStage> resolves the layout and renders the layers
│           │   └── SceneLayer.tsx  ImageLayer.tsx (+ shapes.tsx: ornaments)  TypeLayer.tsx (+ treatments)
│           ├── render/            #   /render route: chrome-less <SlideStage> + measure()
│           ├── hooks/             #   shortcuts, document sync, the live rules (useLiveRules)
│           └── components/        #   panels, inspectors (Layout, Group, Backdrop, Scene, …),
│                                  #   canvas overlays (Overlay2D: handles, knobs, groups;
│                                  #   Overlay3D: picking and drags in Scene mode; relations,
│                                  #   gap readouts, live findings, the scene status), audit panel
│
├── xds/                           # Python package
│   ├── cli.py                     #   `xds` entry point (argparse)
│   ├── api.py                     #   FastAPI app: routes only, no logic
│   ├── models.py                  #   Pydantic models = the schema
│   ├── project.py                 #   load, gate (references, layout relations, variants), hash, save (atomic), watching
│   ├── scene.py                   #   a slide's scene spec for Blender, its cache key, render qualities
│   ├── render3d.py                #   Blender processes: find, run workers, cache, latest-wins
│   ├── blender/                   #   the scene renderer (runs inside Blender) and its plain-Python math
│   │   ├── worker.py              #     import, pose, frame, light, backdrop, render, report outlines
│   │   ├── framing.py             #     the auto-camera and `place`, in xds space (also used by tests)
│   │   └── looks.py               #     the lighting looks as data, the rig, the view transform's inverse
│   ├── snapshots.py               #   .snapshots/: take, list, restore, prune; the big-save snapshot
│   ├── fix.py                     #   `xds fix`: apply findings' edits to project.json
│   ├── reflow.py                  #   `xds reflow`: retarget a document to another format
│   ├── targets.py                 #   cache/targets/<preset>/: a reflowed target project; the fluidity check
│   ├── formats.py                 #   format profiles: sizes, view widths, safe zones, bands
│   ├── models3d.py                #   GLB inspection, .gltf → .glb conversion, normalizing, `xds model add`
│   ├── library.py                 #   the shipped models and logos (`xds:` asset paths)
│   ├── library/models/<id>/       #   library models: model.glb + model.json
│   ├── library/brands/<id>/       #   brand logos: SVGs + brand.json
│   ├── library/layouts/<id>.json  #   slide layouts in relations (scripts/build_library_layouts.py)
│   ├── layouts.py                 #   `xds layout`: list, show, apply a layout to a slide
│   ├── library/fonts/<Family>/    #   font library: Fontshare downloads + family.json (not committed)
│   ├── screens.py                 #   device-screen pages: Tailwind compile, render to texture PNG
│   ├── browser.py                 #   render slides: scenes (Blender), then the page (Playwright)
│   ├── layout.py                  #   `xds measure`: text-only layout report + text-only rules
│   ├── grid.py                    #   `xds grid`: an image copy with a labeled % grid
│   ├── export.py                  #   audit gate → slide PNGs (or one PDF) → export/<stamp>/
│   ├── migrate/                   #   conform pass + explicit version steps
│   ├── resources/                 #   files the CLI copies into projects (package data)
│   │   ├── template/              #     the blank project `xds init` copies (content-neutral),
│   │   │                          #     including AGENTS.md: the in-project guide for AI agents
│   │   └── screens/               #     starter screen page + status-bar/home-indicator partials
│   └── audit/                     #   the design-rule engine (see design-rules.md)
│       ├── engine.py  thresholds.py  contrast.py  annotate.py
│       └── rules/  collision.py  spacing.py  typography.py  contrast.py
│                   composition.py  expression.py
│
└── tests/                         # pytest (Python) + vitest (TS); the render tests need Blender
    └── fixtures/
        └── example/               #   a fully authored example project
```

`@xds/protocol` holds nothing but generated types, so it is the one place the TypeScript side
learns the file format. The project template belongs to the Python package because the CLI is
what copies it, and it ships with it when `xds` is installed.

The `xds` CLI is the stable automation interface. The HTTP API is an internal detail between
the editor and the Python process. Editing files directly is the other supported way in.

---

## 2. The tiers

```mermaid
flowchart LR
  subgraph Browser["Browser (apps/studio)"]
    direction TB
    Store["zustand store<br/>(+ undo history)"]
    Loop["scene loop<br/>(store/scene.ts)"]
    subgraph Stage["SlideStage (scene → images → type)"]
      direction TB
      Scene["SceneLayer<br/>backdrop color + scene image"]
      Image["ImageLayer"]
      Type["TypeLayer<br/>DOM text"]
    end
    Store --> Stage
    Store --> Loop
    RenderRoute["/render route<br/>same SlideStage, no chrome<br/>+ window.xds.measure()"]
  end

  subgraph Python["Python (xds/)"]
    direction TB
    API["api.py (FastAPI)"]
    Proj["project.py<br/>load · hash · atomic save · watch"]
    Models["models.py (Pydantic)"]
    SceneSpec["scene.py<br/>spec · key"]
    R3D["render3d.py<br/>workers · cache"]
    BrowserPy["browser.py (Playwright)"]
    Audit["audit/<br/>design rules"]
    Export["export.py"]
    API --> Proj
    API --> SceneSpec --> R3D
    Proj --> Models
    BrowserPy --> R3D
    Audit --> BrowserPy
    Export --> Audit
  end

  subgraph Blender["Blender (headless)"]
    Worker["blender/worker.py<br/>EEVEE previews · Cycles finals"]
  end

  subgraph Disk["Disk (project.xds/)"]
    direction TB
    Src["project.json · screens/ · assets/ · fonts/"]
    SceneCache["cache/scene/&lt;key&gt;"]
    Cache["cache/&lt;hash&gt;/"]
    Exp["export/&lt;stamp&gt;/"]
  end

  CLI["xds CLI"]

  Store <-->|"GET / PUT /api/project"| API
  Loop -->|"POST /api/scene"| API
  API -.->|"SSE: file changed, scene progress"| Store
  R3D <-->|"JSON lines"| Worker
  Worker --> SceneCache
  Proj <--> Src
  BrowserPy -->|"headless Chromium"| RenderRoute
  Audit --> Cache
  Export --> Exp
  CLI --> Proj
  CLI --> Audit
  CLI --> Export
  Models ==>|"xds schema --emit-types"| Store
```

### 2.1 Browser: `apps/studio`

React 18, Vite, TypeScript. No 3D library: the scene is an image.

- **State.** One zustand store (`store/`), split into slices (document, selection, view, audit,
  scenes, jobs, disk; see [data models §7](./data-models.md#71-studiostate-appsstudiosrcstore)).
  Every edit is a store action. The `zundo` middleware gives undo/redo over the document. The
  document is "dirty" when it differs from the last saved copy.
- **SlideStage.** One component renders a slide: the scene, then images, then type, at the
  format's pixel size. The editor wraps it with selection handles and overlays. The `/render`
  route renders it bare at exact format size. **The editor and the export draw with the same
  component.**
- **SceneLayer.** The backdrop's color, and over it the slide's scene image: in the editor the
  newest picture the scene loop has (possibly a preview, possibly older than the document while
  the next one renders), on the render page the final.
- **The scene loop.** `store/scene.ts` watches the document. When the active slide's scene
  signature changes (only what the scene depends on), it asks `POST /api/scene` for an EEVEE
  preview (one in flight, always for the newest state), and once the document is still, for the
  Cycles final ([data models §7.2](./data-models.md#72-the-scene-loop)).
- **Scene mode.** `Overlay3D` picks and outlines objects with the convex hulls the renderer
  reports, and turns drags into numbers: the frame camera's `x`/`y`/`height`/`yaw`/`pitch`, a
  placed object's `place`, an object's `pose.rotation`, the light's `angle`/`elevation`
  ([human interaction §3](./human-interaction.md#3-keyboard-and-mouse)).
- **TypeLayer.** Plain DOM text with `@font-face` rules for the project's fonts. Font loading
  is awaited with `document.fonts.load` before a slide reports ready. Treatments (skew, stroke,
  extrude, repeat, plate, fit width) are drawn as DOM clones and plates, so they are real ink for
  the audit; the layer measures each block's ink and reports it to the stage.
- **Layout.** Once the ink is known, `SlideStage` resolves every 2D node's relations
  (`resolveLayout`: pins, aligns, stacks, fit, groups) and the layers draw at the resolved
  rects. The editor's store keeps `box` in step (`syncLayout`), so handles, snapping and the audit
  read plain boxes ([data models §2.5a](./data-models.md#25a-layout-relations-that-resolve-to-a-box)).
  Attaching and following a drag are `@xds/editor-core` `relations.ts`.
- **Live rules.** `hooks/useLiveRules.ts` measures the active slide's text lines after each edit
  and runs the text-geometry rules from `@xds/editor-core` (`rules.ts`), a preview of the audit
  ([design rules §2.1](./design-rules.md#21-rules-in-the-editor)).
- **API client.** `api.ts` wraps `fetch` with the generated types, and subscribes to
  `/api/events` (server-sent events) for file changes and scene progress. It checks `apiVersion`
  once on load and refuses to run against a mismatched backend.

`packages/editor-core` holds the pure functions (node edits, the layout engine, relations, the live
rules, snapping, treatments, variants, size resolution, fix edits, box ↔ px, backdrop, pose and
camera numbers) so they can be unit-tested without a browser.

### 2.2 Python: `xds/`

Python 3.12, managed by uv. Dependencies, and what each is for:

| Dependency | Used for |
| --- | --- |
| `pydantic` | the schema, validation, defaults/aliases for migration, JSON Schema for TS generation |
| `fastapi` + `uvicorn[standard]` | the local HTTP API; `watchfiles` (bundled) for file-change events |
| `playwright` | headless Chromium for the 2D render, measure, audit, export and device screens |
| `pillow` + `numpy` | reading PNGs, pixel statistics, contact sheets, annotated audit images |
| Blender ≥ 4.2 (separate install) | the scene renderer: EEVEE previews, Cycles finals |

Module responsibilities:

- **`models.py`** is the single description of `project.json`. Nothing else describes the format.
- **`project.py`** loads and validates a project, computes the source hash, saves atomically
  (write a temp file, `fsync`, `os.replace`), refuses a save whose `baseHash` no longer matches the
  file on disk, and watches the project for external changes.
- **`scene.py`** turns a slide into the spec Blender renders (canvas size, backdrop, lighting,
  camera, render nodes with absolute paths) and hashes what it depends on into the scene key.
- **`render3d.py`** finds Blender, runs `xds/blender/worker.py` in it (one long-lived process per
  quality), serves renders from `cache/scene/` when it can, and makes requests for one slide
  latest-wins ([lighting and backdrops §1](./lighting-and-backdrops.md#1-the-renderer)).
- **`browser.py`** first has every slide's final scene rendered, then starts one headless
  Chromium per command (Playwright), opens `/render?slide=<id>` at `format` size with
  `deviceScaleFactor: 1`, waits for `window.xds.ready` (fonts, images, the scene image, the
  resolved layout), takes the screenshot and calls `window.xds.measure()`. It writes into
  `cache/<hash>/`.
- **`audit/`** runs the design rules on the measurements and pixels
  ([design rules](./design-rules.md)).
- **`export.py`** runs the audit, blocks on errors (unless `--force`), and copies the rendered
  slides into `export/<stamp>/` (or, with `--pdf`, joins them into one PDF) with an `export.json` record.
- **`snapshots.py`** keeps restorable copies of the source under `.snapshots/`: by hand, before a
  big save (`project.save` calls it) and before a restore.
- **`fix.py`**, **`reflow.py`**, **`layouts.py`** and **`targets.py`** are the other writers:
  structured fixes from the audit, retargeting to another format, applying a layout, and
  building a target project under `cache/targets/` for `--format`. All of them write
  `project.json` through the same validated path as a save.
- **`migrate/`** upgrades old project files ([data models §6](./data-models.md#6-migration)).
- **`models3d.py`** inspects and registers GLB files ([agent guide §3](./agent-guide.md#3-bringing-in-a-3d-model)).
- **`formats.py`** holds the format catalog and the numbers derived from a format.

FastAPI serves the built studio (`apps/studio/dist`) as static files, so headless commands need
one Python process (plus Blender) and no Vite. `xds open` additionally starts Vite for hot reload
during development.

### 2.3 Disk: the project directory

```text
project.xds/
├── project.json        # the source: format, brand, backdrop, objects, slides with their nodes
├── screens/<id>/       # source: HTML UI mockups shown on device screens
├── assets/             # source: images, SVGs, GLB models
├── fonts/              # source: font files
├── sources/            # optional, ignored by the app: .blend files, references, scripts
├── .snapshots/<stamp>/ # copies of project.json and screens/ to restore from (xds snapshot / restore)
├── cache/scene/<key>   # derived: scene renders (PNG + meta), keyed by what Blender sees
├── cache/screens/      # derived: device screen textures, keyed by each screen's files
├── cache/<hash>/       # derived: slide PNGs, measurements, audit.json, annotated PNGs
├── cache/targets/<preset>/   # derived: the source reflowed to another format (xds export --format)
└── export/<stamp>/     # derived: deliverable PNGs (or <projectId>.pdf) + export.json; a target: export/<stamp>-<preset>/
```

The source hash covers `project.json`, `screens/`, `assets/` and `fonts/`, plus every `xds:` library
file project.json references (so editing a shipped logo or model re-renders). A scene key covers
only what one slide's scene depends on, so a text edit makes a new source hash but reuses every
scene. `cache/` can always be deleted, and `export/` holds only finished deliverables.

---

## 3. How the pieces connect

### 3.1 HTTP routes

The API listens on `127.0.0.1:8765`. In development, the Vite UI runs on `:5173` and proxies
`/api` to it.

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/api/project` | the project, `hash`, the gate's verdict, the format guide, `apiVersion` (3) |
| PUT | `/api/project` | save `{ project, baseHash }`; `409` if the file changed since `baseHash` |
| GET | `/api/events` | SSE stream: `changed` (with the new hash) when source files change on disk; `scene` (a final's progress) |
| POST | `/api/scene` | a slide's scene `{ slideId, quality: preview \| final, project? }`: with `project`, the editor's unsaved document; returns `{ url, meta, key, cached }` (`url` null: a flat backdrop) or `{ superseded: true }` |
| GET | `/api/files/{path}` | serve a project file (assets, fonts, cache, export); path-contained. An `xds:` path serves a library file |
| GET | `/api/formats` | the format catalog + `guide` numbers for a size |
| GET | `/api/projects` | list projects in the projects directory (default `~/xd-projects/`) |
| POST | `/api/projects/open` | switch the active project |
| POST | `/api/projects/init` | scaffold a new project |
| POST | `/api/projects/choose` | macOS folder picker (AppleScript) |
| POST | `/api/audit` | render + audit; streams progress lines over SSE; returns the report |
| POST | `/api/export` | audit gate + export `{ format: png \| pdf, force?, target? }`; with `target` (a preset) the source reflowed to it is exported into `export/<stamp>-<preset>/`; returns the files written |
| GET | `/api/exports` | finished exports with their `export.json` records and file links |
| GET | `/api/screens/{id}.png` | a device screen rendered to PNG (cached under `cache/screens/`) |
| POST | `/api/models/import` | multipart upload; runs `xds model add` |
| GET | `/api/library` · POST `/api/models/library` | the shipped models and logos, and adding a model by reference (`xds model add --library`) |
| POST | `/api/fonts/fetch` | runs `xds fonts fetch` |
| POST | `/api/migrate` | `xds migrate` on the active project (backs up project.json first) |
| POST | `/api/reflow` | reflow a document `{ project, format }` to another format; returns `{ project, report }`, writes nothing |
| GET | `/api/layouts` | the shipped layouts with their intent |
| POST | `/api/layouts/apply` | `xds layout apply` on the active project `{ id, slide?, mode?, addRoles? }` (needs a saved document) |
| GET · POST | `/api/snapshots` | list the snapshots (and migrate backups); take one `{ label? }` |
| POST | `/api/snapshots/restore` | put one back `{ id }`, after snapshotting the current state |
| DELETE | `/api/snapshots/{id}` | delete one (never a migrate backup) |

Commands that change `project.json` on the server (`models/import`, `fonts/fetch`,
`layouts/apply`, `snapshots/restore`, `migrate`) need a saved document. The editor saves first,
and the resulting file change reloads it. `/api/scene` is the one route that reads the unsaved
document: the editor renders what you see, not what is on disk.

Errors are `{ ok: false, error: { code, message, path?, details? } }` with `409` conflict, `422`
validation, and `404` missing.

### 3.2 The CLI

`xds/cli.py` calls the same functions as the API, so a headless agent and the editor share one
implementation. Every command accepts `--json`.

```text
xds init PROJECT [--name NAME] [--format PRESET | --size WxH] [--layout ID]
xds open [PROJECT] [--port N] [--no-open] [--no-vite]
xds check PROJECT                         # schema + references + models (no browser, no Blender)
xds guide PROJECT [--slide ID]            # the design numbers for this format (and its expression system)
xds rules [--project PROJECT]             # every audit rule with principle + thresholds
xds formats                               # the presets, with aspect and orientation class
xds layout list | show ID                 # the shipped slide layouts (docs/layouts.md)
xds layout apply PROJECT ID [--slide ID] [--mode fill|replace|new] [--add-roles] [--dry-run]
xds measure PROJECT [--slide ID]…        # text only (no scene): lines, heights, stacks, text rules
xds render PROJECT [--slide ID] [--format PRESET]   # scenes (Blender) + slide PNGs + contact sheet → cache/
xds audit PROJECT [--slide ID] [--format PRESET]    # render + measure + rules → audit.json + annotated PNGs
xds fix PROJECT [--slide ID]… [--rule R]… [--severity error|warn|info] [--dry-run]   # apply the findings' edits
xds export PROJECT [--out DIR] [--force] [--pdf] [--format PRESET]  # audit gate → export/<stamp>/
                                          # --format on render/audit/export: a target (cache/targets/<preset>/), export/<stamp>-<preset>/
xds reflow PROJECT (--format PRESET | --size WxH) [--dry-run]   # retarget the source: boxes relative to the margins, sizes to the bands
xds reflow PROJECT --check [--format PRESET]   # the fluidity check: a target per orientation class, text-only rules, a table
xds snapshot PROJECT [--label TEXT]       # copy project.json, screens/ → .snapshots/
xds snapshot PROJECT --list | --delete ID
xds restore PROJECT ID                    # put a snapshot back (the current state is snapshotted first)
xds migrate [PROJECT | --all] [--dry-run] [--conform]
xds model add PROJECT FILE --id ID [--name NAME] [--slide ID] [--replace]   # .glb, .gltf
              [--height M | --scale F] [--front back|left|right|up|down] [--ground]   # normalize
xds model inspect FILE                    # parts, clips, screen meshes, convention warnings
xds model library                         # the device models xds ships
xds model add PROJECT --library ID [--slide ID] [--screen ID]   # reference one (not copied)
xds model vendor PROJECT ASSET_ID         # copy a library model into the project
xds logo library                          # the brand logos xds ships
xds logo add PROJECT LOGO [--id ID]       # register one as an svg asset (not copied)
xds screen add PROJECT ID [--device PRESET | --width W --height H --scale S] [--landscape [left|right]]
xds screen render PROJECT ID              # the screen page → PNG, to check it flat
xds fonts fetch PROJECT FAMILY           # downloaded once into the font library, referenced
xds fonts library                         # the families already downloaded
xds fonts vendor PROJECT [FAMILY]         # copy library fonts into the project
xds grid PROJECT FILE [--step PCT]        # an image with a labeled % grid → cache/grid/
xds schema --emit-types | --check        # xds development; --emit-types only inside the checkout
xds clean PROJECT                         # delete cache/
```

The CLI, the API and the editor all read the **saved** source (the editor's scene previews
excepted, see §3.1). None of them keeps private state.

### 3.3 Frontend module graph

```mermaid
flowchart TD
  main["main.tsx"] --> Router{"route"}
  Router -->|"/"| App["App.tsx (editor)"]
  Router -->|"/render"| RenderPage["render/RenderPage.tsx"]
  App --> Panels["components/panels/*"]
  App --> Inspectors["components/inspectors/*"]
  App --> EditStage["components/canvas/EditableStage.tsx"]
  EditStage --> SlideStage["stage/SlideStage.tsx"]
  EditStage --> Overlays["Overlay2D · Overlay3D · SceneStatus"]
  RenderPage --> SlideStage
  RenderPage --> Measure["render/measure.ts"]
  SlideStage --> SceneLayer["stage/SceneLayer.tsx"]
  SlideStage --> ImageLayer["stage/ImageLayer.tsx"]
  SlideStage --> TypeLayer["stage/TypeLayer.tsx"]
  Panels --> Store["store/*"]
  Inspectors --> Store
  Overlays --> Store
  Store --> SceneLoop["store/scene.ts"]
  Store --> API["api.ts"]
  SceneLoop --> API
```

All mutations go through store actions. Components never call the API directly.

---

## 4. Rendering: one path

```text
saved project.json + screens + assets + fonts
  → for each slide: xds/scene.py builds its scene spec; screens/<id>/ → cache/screens/ (Playwright)
  → cache/scene/<key>.png + .json, or Blender (Cycles) renders it: render3d.py → worker.py
  → xds/browser.py launches headless Chromium (Playwright)
  → /render?slide=<id>  at exactly format.width × format.height
  → the page asks POST /api/scene for the slide's final (a cache hit) and draws it at the back
  → SlideStage draws images and type over it, the same component as the editor
  → the type layer measures its ink; the stage resolves pins, aligns, stacks, fit and groups
  → window.xds.ready   (fonts, images, the scene image, the resolved layout)
  → page screenshot     → cache/<hash>/slides/<n>-<id>.png     (the final composite)
  → window.xds.measure()→ cache/<hash>/measure/<id>.json        (geometry for the audit)
  → layer passes        → the image and type layers' masks + the composite without the type
```

The render page exposes `window.xds` (`apps/studio/src/render/`), which `browser.py` drives:

| Member | Meaning |
| --- | --- |
| `ready` | true once fonts, images, the scene image and the resolved layout are done, plus two more frames |
| `error` | a fatal error (unknown slide, invalid project, a failed scene); the command fails immediately |
| `waiting()` | what is still pending, e.g. `["fonts: Satoshi 700", "scene: rendering"]` |
| `measure()` | the `SlideMeasure` ([data models §5.1](./data-models.md#51-slidemeasure-what-the-render-page-reports)); render nodes carry their bounds from the scene meta |
| `showLayers(layers)` | show only these layers (`render` is the scene); resolves once drawn |

`/render?slide=<id>&layers=type` mounts only the type layer. `xds measure` uses it to lay out
text without the scene, images or Blender; the type layer's readiness still covers fonts and
stacked blocks.

The scene is composited by the browser like any layer, with no compositing in Python and no font
embedding: the screenshot *is* the composite, made the way the person sees it in the editor.
Exporting copies these PNGs. If one slide fails to become ready within the timeout, the command
fails and names what it was still waiting for.

---

## 5. Safety boundaries

- **Authority.** `project.json` is the source. The editor's in-memory document becomes source only
  when saved. A canvas gesture writes its numbers (`camera`, `place`, `pose.rotation`, a box, a
  relation's knob) into the store as one undo step when it completes.
- **Mode isolation.** A mode is `present` (view-only) or one of the three layer ids, `type`
  (Text), `image` (2D) and `render` (Scene), so modes and layers share one set of names. Store
  actions reject an edit to a node whose layer doesn't match the mode.
- **Rigid models.** The store has no action that writes `parts`, `animation` or `screens`. These
  belong to the file and the agent, and editor saves carry them through unchanged.
- **Freshness.** Every derived artifact lives under a hash of what it depends on (the source hash,
  a scene key, a screen key), so a changed source can never be served stale results.
- **Saves.** One file, written atomically, guarded by `baseHash`. A save either replaces the
  whole file or leaves it untouched. A big save (the format, a slide, a quarter of the nodes)
  copies the file it replaces into `.snapshots/` first, and `xds fix`, `xds reflow`, `xds layout
  apply` and `xds restore` write through the same path.
- **Nothing migrates on its own.** An older project opens on a migrate screen and its files are
  untouched until `xds migrate` runs; every run keeps a backup.
- **Paths.** Every path in `project.json` is project-relative and checked to stay inside the
  project. `/api/files` serves nothing outside it. The scene spec's absolute paths are built by
  Python from checked paths; the browser never sends a path.

---

## 6. 3D models and Blender

The scene renderer is Blender, run headless by xds (`render3d.py`, `blender/worker.py`); nobody
opens it to make a slide. It imports glTF binary (`.glb`) models, the one 3D format a project
stores; `.gltf` files are converted to `.glb` once, on import. The editor treats a model as one
rigid object. Only an agent, by editing the file, can articulate its named parts
(`RenderData.parts`, [data models §2.5](./data-models.md#25-node-the-editable-unit)). Blender (or any
other tool) is also how an agent or a person *creates* a model; the
[agent guide](./agent-guide.md#3-bringing-in-a-3d-model) describes the export conventions and
`xds model add`, which checks and registers a GLB. A project's `.blend` files are sources the app
never reads.

---

## 7. Where to go next

- [Data models](./data-models.md): every schema and where it lives on disk.
- [Lighting and backdrops](./lighting-and-backdrops.md): the renderer, the studio rig, framing,
  and backdrops.
- [Design rules](./design-rules.md): the numbers, the audit, and every rule.
- [Agent guide](./agent-guide.md): the file-and-CLI workflow, and bringing in models.
- [Layouts](./layouts.md): slides written in relations, and how one is applied.
- [Human interaction](./human-interaction.md): the editor, and where a person clicks.
- [Dataflow](./dataflow.md): every input, transformation and destination.
