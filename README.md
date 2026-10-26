<h1 align="center">XDS</h1>

<p align="center">
  <b>A local agent driven and human audited design editor for social-media graphics for products.</b><br>
  Product scenes rendered by Blender, typography that fits itself, and design rules that check your work while you edit.
</p>

<p align="center">
  <img src="docs/showcase/editor.jpg" width="90%" alt="The XDS editor: slides, audit findings, the canvas, layers and brand panels">
</p>

## What it is

Most graphic tools make you place everything by hand, one format at a time. XDS works differently:

- **Say where things go, not their coordinates.** "Pinned to the left margin", "a gap under the headline".
  One source renders correctly in Instagram, LinkedIn or any custom size.
- **Real 3D, in Blender.** Each slide shows a Blender scene: your product model (a phone, a
  laptop, a robot), its set, lights and camera are Blender's, and a new project starts with a
  studio. Put your own app screens on the device's display. The editor shows a fast preview; the
  export renders with the scene's own settings.
- **A design reviewer built in.** Rules for spacing, contrast, type sizes and alignment run live.
  Each problem comes with a fix you apply in one click, or with `xds fix`.
- **Attach things where they are.** Drag a knob from a block's edge onto another block or the
  margin: it stays attached in every format, and nothing jumps. Groups flow as columns or rows
  and select as one.
- **Built for AI agents too.** A project is a plain folder of JSON and assets. An agent like
  Claude Code or Codex can build a whole carousel through the CLI, and you can open it in the
  editor and keep going.
- **Expressive type.** Skew, outlines, extrusion, repeats and plates, drawn by the renderer and
  checked for coherence.
- **Safe to experiment.** Start from a library of layouts; every big save leaves a snapshot to restore.

Everything runs on your machine. No account, no cloud.

**Who it's for:** people who make product graphics and like working with a coding agent (Claude
Code, Codex) or a CLI next to a visual editor. If you want a pure drag-and-drop tool, this isn't it.

**Status:** early. XDS is a personal project, developed and tested on macOS; Linux should work,
Windows is experimental. Issues and pull requests are welcome, but there are no promises on
support or timelines.

## Showcase

Carousels made with XDS for cortextech projects. Every slide is a
3D scene plus type, exported straight from the CLI.

| | |
| --- | --- |
| ![ArmXCell: the math](docs/showcase/armxcell-math.jpg) | ![Drake drone project](docs/showcase/drake.jpg) |
| **ArmXCell**: a robot arm driven from an iPhone | **Drake**: drone autonomy research |
| ![Drake: stereo vision](docs/showcase/drake-stereo.jpg) | ![DarkBotX: six axes, one soft hand](docs/showcase/darkbotx.jpg) |
| Particles and depth in the same scene | **DarkBotX**: a robot hand that grips by touch |
| ![DarkBotX: mesh reconstruction](docs/showcase/darkbotx-mesh.jpg) | ![GateMan: the lock](docs/showcase/gateman-lock.jpg) |
| Wireframe geometry as a design element | **GateMan**: device plus app screen on one slide |
| ![Vector research arm](docs/showcase/vector.jpg) | ![Vector: depth from disparity](docs/showcase/vector-depth.jpg) |
| **Vector**: a research arm, light theme | Diagrams and figures beside the 3D |

<p align="center"><img src="docs/showcase/topic-cover.jpg" width="80%" alt="A flat blog cover in a wide format"><br>
<sub>Not everything needs 3D: a flat blog cover in a 1200×627 format.</sub></p>

## How it works

A slide is a stack of three layers: the **scene** (a Blender scene in the project's
`scene.blend`, rendered by Blender), 2D **images** and drawn **ornaments**, and **type** (drawn
by the browser). You write a
layout as relations (a block pinned to the margin, stacked under another, in a column that flows),
so the same slide reflows to every format. The design rules run live in the editor and again in
`xds audit`; a finding's fix is just a field write. A text edit never re-renders a scene: each
scene is cached by what Blender sees.

A project is an ordinary folder (`project.json`, `scene.blend`, screens, assets and fonts), and
the editor is a view over those files. See [docs/](./docs/README.md) for the architecture, data models and rules.

## Setup

One line installs everything: uv (which brings Python), a private copy of Node.js if you don't
have one, the editor and its renderer. It installs into `~/xds` (set `XDS_DIR` to change that)
and is safe to run again to update. XDS renders its scenes with **[Blender](https://www.blender.org/download/)
4.2 or newer** (5.x recommended), which you install yourself (`brew install --cask blender` on
macOS); the installer checks for it and tells you how if it's missing. Set `XDS_BLENDER` to use a
specific one.

**macOS / Linux**, in Terminal:

```bash
curl -fsSL https://raw.githubusercontent.com/AvikArefin/xds/main/install.sh | sh
```

**Windows** (experimental), in PowerShell:

```powershell
irm https://raw.githubusercontent.com/AvikArefin/xds/main/install.ps1 | iex
```

Then open a new terminal and run `xds init` and `xds open` (see Quickstart). Read
[install.sh](./install.sh) or [install.ps1](./install.ps1) first if you prefer.

<details>
<summary>Manual setup</summary>

Requirements: [uv](https://docs.astral.sh/uv/), Node.js ≥ 20 with npm, Blender ≥ 4.2.

```bash
git clone https://github.com/AvikArefin/xds && cd xds
uv sync                                  # Python 3.12 + the xds package
npm install                              # the studio and the screen toolkit
uv run playwright install chromium       # the 2D renderer (Blender renders the scenes)
npm run build                            # the studio, served by `xds` for headless renders
uv tool install --editable . --force     # `xds` on your PATH, running this checkout
```

`xds` on your PATH matters: a project's `AGENTS.md` tells agents to run plain `xds` inside the
project folder and never leave it.

</details>

## Quickstart

```bash
xds init ~/xd-projects/launch --name "Launch" --format instagram-portrait
xds open ~/xd-projects/launch     # the editor (API :8765, Vite :5173)
```

Or work like an agent, through files and the CLI (the project's `AGENTS.md` explains the loop):

```bash
xds guide ~/xd-projects/launch    # margins, spacing unit, type sizes for this format
xds layout apply ~/xd-projects/launch hero-left --mode new   # a slide from a layout (relations, no coordinates)
# edit project.json, screens/
xds scene open ~/xd-projects/launch --slide s1   # the slide's scene in Blender; save there
xds check ~/xd-projects/launch    # schema + references, no browser
xds measure ~/xd-projects/launch  # where the text lands (lines, heights, stacks), no scene
xds audit ~/xd-projects/launch    # render (Blender + browser) + measure + design rules
xds fix ~/xd-projects/launch      # apply the findings' structured fixes
xds export ~/xd-projects/launch   # audit gate → export/<stamp>/*.png (--pdf: one PDF)
xds export ~/xd-projects/launch --format linkedin-landscape   # the same deck in another format
```

## CLI reference

<details>
<summary>All commands</summary>


Every command accepts `--json` (one JSON document on stdout; progress goes to stderr). Exit
status is 0 on success, 1 on failure or open audit errors.

| Command | What it does |
| --- | --- |
| `xds init PROJECT [--name NAME] [--format PRESET \| --size WxH] [--layout ID]` | create a project from the blank template (`--size`: a custom size, no platform preset; `--layout`: seed the first slide from a layout) |
| `xds open [PROJECT] [--port N] [--no-open] [--no-vite]` | start the editor; without a project it opens the project browser |
| `xds check PROJECT` | schema, references and the slides' scenes (no browser, no Blender) |
| `xds guide PROJECT [--slide ID]` | the design numbers for the format; `--slide` adds measured values |
| `xds rules [--project PROJECT]` | every audit rule with its principle and thresholds |
| `xds layout list` · `xds layout show ID` | the shipped slide layouts (written in relations, right in every format) and one layout's slots |
| `xds layout apply PROJECT ID [--slide ID] [--mode fill\|replace\|new] [--add-roles] [--dry-run]` | apply a layout: re-place the slide's text by level (`fill`), replace its 2D nodes, or add a slide after it |
| `xds measure PROJECT [--slide ID]…` | text layout without the scene: each block's lines, ink extent, needed box height, stacked position and contrast minimum, plus the text-only audit rules; seconds for a deck |
| `xds render PROJECT [--slide ID] [--format PRESET]` | slide PNGs + contact sheet into `cache/<hash>/` |
| `xds audit PROJECT [--slide ID] [--format PRESET]` | render + measure + rules → `audit.json` + annotated PNGs |
| `xds fix PROJECT [--slide ID]… [--rule RULE]… [--severity error\|warn\|info] [--dry-run]` | apply the audit's structured fixes (each finding's `edits`) to `project.json` in one validated write |
| `xds export PROJECT [--out DIR] [--force] [--pdf] [--format PRESET]` | audit gate → slide PNGs, or with `--pdf` the deck as one PDF, in `export/<stamp>/` (`--force` is recorded). `--format` on render, audit and export works on a **target**: the source reflowed to that preset under `cache/targets/`, exported to `export/<stamp>-<preset>/` |
| `xds reflow PROJECT (--format PRESET \| --size WxH) [--dry-run]` | retarget the project itself: boxes relative to the margins, type sizes to the new bands; relations, scales and gaps are kept |
| `xds reflow PROJECT --check [--format PRESET]` | the fluidity check: reflow to one preset per orientation class, run the text-only rules, print what breaks |
| `xds snapshot PROJECT [--label TEXT]` · `--list` · `--delete ID` | a restorable copy of `project.json` and `screens/` in `.snapshots/` (also taken before a big save); list them; delete one |
| `xds restore PROJECT ID` | put a snapshot back; the current state is snapshotted first |
| `xds migrate [PROJECT \| --all] [--dry-run] [--conform]` | upgrade project files to the current schema, and the project's `AGENTS.md` to this version's guide |
| `xds scene list PROJECT` | the scene files, their scenes, cameras and screen meshes, and the slides using each |
| `xds scene open PROJECT [--slide ID]` | Blender's window on a slide's scene, with the xds models in its asset browser; save there and xds re-renders |
| `xds scene new PROJECT NAME --from SCENE` | copy a scene for a new slide (then set the slide's `scene`) |
| `xds scene add-model PROJECT SCENE --library ID [--name NAME] [--screen ID]` | link a library model into a scene (never copied); `--screen` shows a screen on its display |
| `xds scene add-model PROJECT SCENE FILE --id ID [--name NAME] [--screen ID] [--replace] [--height M \| --scale F] [--front DIR] [--ground]` | check, convert (`.gltf`) and import your model into a scene (kept in `assets/models/`); `--height`/`--front` bring it to real size, facing +Z, standing on its bottom center |
| `xds scene run PROJECT SCRIPT [--save]` | run a Python script in Blender with the scene file open; what it prints comes back |
| `xds model inspect FILE` | parts, clips, screen meshes, convention warnings |
| `xds model library` | the device models that ship with xds (iPhone 17 Pro, MacBook Pro 14″) |
| `xds logo library` · `xds logo add PROJECT LOGO` | the cortextech logos that ship with xds · register one as an asset by reference |
| `xds screen add PROJECT ID [--device PRESET \| --width W --height H --scale S] [--landscape [left\|right]]` | create a device-screen page (`--landscape`: for the device on its side) |
| `xds screen render PROJECT ID` | render a screen page to PNG to check it flat |
| `xds fonts fetch PROJECT FAMILY` | use a Fontshare family: downloaded once into the xds font library, referenced by the project |
| `xds fonts library` · `xds fonts vendor PROJECT [FAMILY]` | the downloaded families · copy a project's fonts into its own `fonts/` |
| `xds grid PROJECT FILE [--step PCT]` | a copy of an image with a labeled % grid (in `cache/grid/`), to read positions off it |
| `xds formats` | the format catalog, with each preset's aspect and orientation class |
| `xds schema --emit-types \| --check` | regenerate or check `packages/protocol/src/generated/project.ts` (development; `--emit-types` runs only inside this checkout) |
| `xds clean PROJECT` | delete `cache/` |

</details>

The projects directory (for the editor's project browser and `migrate --all`) is
`~/xd-projects/`, or `$XDS_PROJECTS_DIR`.

## Development

```bash
uv run pytest                 # Python tests (the render smoke test needs a built studio + Chromium)
npm test                      # vitest: editor-core and the studio
npm run typecheck
uv run xds schema --emit-types   # after changing xds/models.py (schema --check verifies)
```

Repository layout: `xds/` is the Python package (schema, gate, API, CLI, renderer, audit),
`apps/studio/` the React editor and render page, `packages/protocol/` the generated TypeScript
types, and `packages/editor-core/` pure editing math. Details are in
[docs/architecture.md](./docs/architecture.md).


## License

The code is licensed under the [Apache License 2.0](./LICENSE). Logos and the showcase images are
not covered, and the device models are CC BY 4.0 by their authors; see [NOTICE](./NOTICE).
