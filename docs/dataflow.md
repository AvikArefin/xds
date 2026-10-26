# Dataflow

This page follows the data: where each input comes from, what transforms it, and where it goes.
There are three inputs: a **person in the editor** (or in Blender, on a scene), an **agent
editing files**, and the **CLI**. All three end up at the same source files.

---

## 0. The whole picture

```mermaid
flowchart TB
  subgraph Inputs
    H["Person in the Studio"]
    A["Agent editing files"]
    G["Blender (its window, or xds scene …)"]
    C["CLI (xds …)"]
  end

  subgraph Browser["apps/studio"]
    ACT["store actions"]
    DOC["document (+ undo)"]
  end

  subgraph Python["xds/"]
    SAVE["project.save()"]
    WATCH["project.watch()"]
    SCN["scene renderer (render3d + Blender)"]
    BR["browser.render()"]
    AUD["audit.run()"]
    EXP["export.run()"]
  end

  subgraph Disk["project.xds/"]
    SRC["project.json · *.blend · screens/ · assets/ · fonts/"]
    SNAP[".snapshots/"]
    SCACHE["cache/scene/&lt;key&gt;"]
    CACHE["cache/&lt;hash&gt;/ · cache/targets/&lt;preset&gt;/"]
    OUT["export/&lt;stamp&gt;/"]
  end

  H --> ACT --> DOC
  DOC -->|"the scene loop: POST /api/scene"| SCN --> SCACHE
  DOC -->|"Cmd/Ctrl+S: PUT /api/project"| SAVE --> SRC
  SAVE -.->|"a big save: copy first"| SNAP
  A -->|"edit"| SRC
  G -->|"save a .blend"| SRC
  SRC --> WATCH -->|"SSE changed"| DOC
  C --> BR & AUD & EXP
  BR --> SCN
  BR --> CACHE
  AUD --> BR
  AUD --> CACHE
  EXP --> AUD
  EXP --> OUT
```

Only `project.save()` (and, on purpose, an agent) writes `project.json`; `xds fix`, `xds reflow`,
`xds layout apply` and `xds restore` go through the same validated write. A scene file is written
by Blender, in its own window or in a one-off run of `xds/blender/tool.py` (`xds scene new`,
`add-model`, `run --save`), and put back by `xds restore`. Everything else writes into `cache/`
or `export/`. `.snapshots/` holds copies of the source as it was, never derived data.

---

## 1. Input: a person in the editor

### 1.1 Edit → document → save

No pointer move writes a file. An interaction calls a store action, which:

1. **guards** it: the node's layer must match the mode, the node must not be locked, and
   Present mode rejects all edits;
2. **updates** the in-memory document (one undo step per completed gesture or field commit);
3. marks the document **dirty** if it now differs from the last saved copy.

`Cmd/Ctrl + S` sends `PUT /api/project { project, baseHash }`. The server:

```text
validate with Pydantic                    (422 with paths on failure)
  → hash the file on disk; ≠ baseHash?    (409 SAVE_CONFLICT)
  → a big change? (the format, a slide added or removed, more than a quarter of the nodes)
       → copy project.json, screens/ and the scene files into .snapshots/<stamp>/ first
  → set updatedAt; serialize (stable key order, 2-space indent)
  → write project.json.tmp, fsync, os.replace
  → return { hash, fileHash, snapshot? }
```

The editor keeps the new `fileHash` as its next `baseHash`, and the document is clean again. One
file means one atomic replace: there is no journal, lock or rollback, because there is nothing half-written
to roll back. What there is instead is the snapshot: `xds restore` (or the editor's Restore tab)
puts a copy back, after snapshotting the current state, so a restore is itself reversible.

### 1.2 The scene

The editor has no 3D controls: Blender owns the scene, and the editor only names it and starts
Blender on it.

```mermaid
sequenceDiagram
  participant U as Person
  participant S as store
  participant API as xds API
  participant G as Blender (window)
  participant L as scene loop
  U->>S: Open in Blender
  S->>API: POST /api/scenes/open { slideId }
  API->>G: start it on the slide's scene (blender/open.py)
  U->>G: change the scene, save
  G-->>API: scene.blend changed on disk (project.watch)
  API-->>S: SSE changed { hash, fileHash (same), sceneHash (new) }
  S->>L: the scene signature changed
  L->>API: POST /api/scene: preview (EEVEE), then the final
```

Picking another scene for the slide (the Scene panel or the inspector's picker) writes the active
slide's `scene`, an ordinary edit with one undo step. **New scene for this slide** asks
`POST /api/scenes/new` to copy the slide's scene in its `.blend` under the slide's id, then writes
`scene`. **Add model to this scene…** runs `POST /api/models/library` (a library model, linked)
or `POST /api/models/import` (a file, imported). Those two change a `.blend` on disk, and the file
change re-renders the slide like a save in Blender (§2).

### 1.3 Attaching

Dragging a block's edge knob onto another block or a format line calls `attach(id, relation)`
with a relation measured where the block is (`@xds/editor-core` `connectorIntent` →
`relationForIntent`), one undo step. The layout then resolves to the same place, so nothing moves.
Dragging an attached block afterwards writes its relation's gap or offset (`followEdit`), never
its box.

---

## 2. Input: an agent editing files

An agent edits `project.json`, screens or assets directly, or a scene file through Blender
(`xds scene …`), then uses the CLI ([agent guide](./agent-guide.md)). A person saving in Blender's
window is the same kind of input. **The file on disk is the truth.** If the editor is open:

```text
file changes on disk (project.json, a *.blend at the root or under scenes/, screens/, assets/, fonts/)
  → watchfiles (in project.watch) → new source hash
  → SSE "changed" { hash, fileHash, sceneHash }
  → fileHash unchanged (project.json is as the editor has it: a scene file or a screen changed)
       the document stays; the new sceneHash re-renders the active slide's scene
  → otherwise the editor reloads the document immediately
       unsaved editor edits are replaced (a notice says so)
       selection is kept for ids that still exist
       the hashes are the new ones
```

There is no prompt, no merge and no comparison. If a save from the editor races with an outside
change (`409 SAVE_CONFLICT`), the editor reloads the file in the same way.

---

## 3. Input: the CLI

```mermaid
flowchart LR
  CLI["xds &lt;cmd&gt;"] --> check["check → project.load(): the gate, scenes from the cached scene info"]
  CLI --> guide["guide → formats.derive(format)"]
  CLI --> render["render → render3d.render_slides() (Blender) + browser.render()"]
  CLI --> measure["measure → browser.measure_text() + text-only rules"]
  CLI --> audit["audit → browser.render() + audit.run()"]
  CLI --> export["export → audit gate + copy"]
  CLI --> fix["fix → the audit's edits applied to project.json (one validated write)"]
  CLI --> reflow["reflow → reflow.reflow(doc, format); --check: a target per orientation + measure"]
  CLI --> target["render/audit/export --format → targets.build(): cache/targets/&lt;preset&gt;/"]
  CLI --> layout["layout apply → layouts.apply(doc, slide, id, mode)"]
  CLI --> snap["snapshot / restore → .snapshots/"]
  CLI --> migrate["migrate → steps + conform"]
  CLI --> scene["scene list / open / new / add-model / run → scenefile.py (Blender: blender/tool.py)"]
  CLI --> model["model library / inspect → library.py, models3d.inspect()"]
  CLI --> grid["grid → an image copy with a % grid, in cache/grid/"]
```

The CLI reads saved source only. `--json` makes every command machine-readable.

`xds measure` is the fast path for text: one browser page visits
`/render?slide=<id>&layers=type` for each slide, so only the type layer mounts (no scene, no
Blender, no images), waits for `window.xds.ready` (fonts loaded, stacks placed)
and calls `window.xds.measure()`. `layout.py` turns each `SlideMeasure` into per-block lines,
heights and stacks and runs the audit rules that need only text geometry. Nothing is cached.

---

## 4. Load: disk → editor

```text
GET /api/project
  → project.load(): read project.json, Pydantic-validate, compute hash
  → respond { apiVersion, project, hash, fileHash, sceneHash, check: { ok, findings }, readOnly, guide }
editor
  → verify apiVersion
  → document = project; keep the hashes (fileHash is a save's baseHash); subscribe /api/events
  → GET /api/scenes: what the scene files hold (scenes, cameras, engines, screen meshes)
  → the scene loop asks for the active slide's scene (a cache hit when it was rendered before)
```

A project that fails the gate still opens, read-only, with the findings listed. This lets a person
see what an agent broke. It never falls back to a demo project.

---

## 5. Render: source → PNG

```mermaid
sequenceDiagram
  participant CLI as xds render / audit / export
  participant R as render3d.py
  participant B as Blender (worker.py)
  participant PW as browser.py (Playwright)
  participant P as /render page
  participant D as cache/
  CLI->>R: render_slides(project, slides)
  R->>B: describe the slide's .blend (cached: cache/scene/info-…)
  R->>R: per slide: screens → cache/screens/; scene spec; scene key
  R->>D: cache/scene/<key>.png exists? reuse
  R->>B: else render final (the scene's own engine)
  B-->>D: cache/scene/<key>.png + .json
  CLI->>PW: render(project, slides)
  PW->>P: open /render?slide=s1 (viewport = format, DPR 1)
  P->>P: load project, fonts, images; POST /api/scene → the cached final
  P-->>PW: window.xds.ready
  PW->>D: screenshot → <hash>/slides/1-s1.png
  PW->>P: window.xds.measure()
  P-->>PW: SlideMeasure (text lines, boxes)
  PW->>P: window.xds.showLayers([...]) for each pass
  PW->>D: the 2D layers' alpha masks + background-only composite
  PW->>D: measure/s1.json
```

A scene renders only when its key changes: the key covers the `.blend` and the library files it
links (by content), the scene's name, the size, the screen PNGs the scene shows, the quality and
the renderer's code (`scene.scene_key`), so editing text, images or relations never re-renders a
scene. A save in Blender changes the file's hash, and with it the key of every slide whose scene
is in that file. The editor and the CLI share `cache/scene/`: a final the editor rendered
is the one the export uses.

If a slide's PNG for the current hash already exists and its slide key (below) still points at this
hash, it is reused, so `audit` followed by `export` renders once; after an xds update the key
changes with the studio build and the renderer, so the slide is drawn again. A slide is also
reused across hashes when its own key is unchanged (its JSON, its position, the rest of
`project.json` minus other slides and timestamps, every other source file, the studio build and
the renderer): `cache/slide-keys/<key>.json` points at the dir that has it, and its files are
hard-linked in. Editing one slide re-composites only that slide. After each render the cache is
pruned to the 5 most recently used hash dirs (`KEEP_HASHES`), and slide-keys pointing at a deleted
dir are dropped; other dirs in `cache/` (`scene/`, `screens/`, `slide-keys/`, `grid/`) are kept.
Layout relations (`layout`: pins, aligns, stacks, fit) are resolved after the fonts load: the type
layer measures each block's ink and content height, the stage resolves every 2D node's rect
(`@xds/editor-core` `resolveLayout`) and the layers draw at those rects before the stage reports
ready, so a screenshot never shows a block in an unresolved place.

---

## 6. Audit: render → findings

```text
xds audit / POST /api/audit
  → check (structural; stop here if it fails)
  → render (§5, reusing scenes and slides)
  → for each slide: MeasuredSlide = measure json + PNG/masks as numpy arrays
  → thresholds = formats.derive(format) ⊕ project.rules
  → every rule in audit/rules/* → findings
  → apply node and slide exceptions → status "waived"
  → write cache/<hash>/audit.json + annotated/*.png
```

See [design rules](./design-rules.md) for every rule.

---

## 7. Export: findings → deliverables

```text
xds export [--pdf] [--format PRESET] / POST /api/export { format: png | pdf, target? }
  → a target? build cache/targets/<preset>/: the source reflowed to the preset, its files hard-linked
  → audit (reuses cache when current)
  → open errors?  → EXPORT_BLOCKED with the findings   (unless --force)
  → copy cache/<hash>/slides/*.png → export/<stamp>/   (a target: export/<stamp>-<preset>/ in the source)
    (pdf: join them into export/<stamp>/<projectId>.pdf instead, a page per slide)
  → write export.json { sourceHash, format, files, audit summary, forced, sourceFormat? }
```

The editor refuses to export with unsaved edits and asks the person to save first, because the
export must match the file on disk.

---

## 8. Freshness

```mermaid
flowchart LR
  PJ["project.json"] --> H["sha256 of each file, sorted by path"]
  BL["*.blend · scenes/**/*.blend"] --> H
  SC["screens/*"] --> H
  AS["assets/*"] --> H
  FT["fonts/*"] --> H
  H --> SH["source hash = sha256(path:hash lines)"]
  SH --> K["cache/&lt;hash&gt;/: slide renders, measurements, audit"]
  SH --> E["export.json.sourceHash"]
  BL & SC --> SCH["scene hash (the .blend files + screens/)"]
  SCH --> SIG["the editor's scene signature + SSE changed"]
  PJ & BL --> SP["a slide's scene spec: its .blend + linked libraries + screen PNGs (by content), scene name, size"]
  SP --> SK["scene key (+ quality + renderer) → cache/scene/&lt;key&gt;"]
```

A different hash means a different cache folder, so stale results are never read. No "stale"
bookkeeping is needed. The keys differ on purpose: the source hash changes with every edit, the
scene hash only when a scene file or a screen page does, and the scene key only with what Blender
renders for one slide. Blender's `.blend1` backups are not source. A file's hash is memoized by
path, size and modification time, so a megabytes-large `.blend` is read again only when it
changes. What a `.blend` holds (`describe`) is cached under the file's hash and the renderer's, at
`cache/scene/info-<file hash>-<renderer>.json`.

---

## 9. Example: one type node's size, end to end

```text
format chosen (editor or xds init --format)
  → formats.derive(): s, k, u, m, size bands per level

type node rendered
  → size = data.size ?? data.scale × role size ?? role.size ?? role.scale × band(level).default ?? band(level).default
  → DOM text in TypeLayer (treatments drawn as DOM clones and plates; fitWidth sets the size from the widest line)
  → the stage resolves the slide's layout relations once the ink is measured (§5)

xds guide
  → prints the band per level, so an agent picks a size inside it from the start

xds audit
  → measure() reports the size the browser actually used and each line's ink rect
  → TEXT_TOO_SMALL / TEXT_TOO_LARGE / HIERARCHY_WEAK / SIZE_NEAR_MISS compare it to the band
  → LOW_CONTRAST samples the pixels under each line rect
```

The size resolution happens in exactly one place, the browser. Python reads the measured result
instead of reimplementing it.
