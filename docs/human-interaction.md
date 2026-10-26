# Human interaction

What is where in the Studio editor, and what a person clicks, drags and types. How each control is
built and behaves (dropdowns, number fields, list rows) is in [UI](./ui.md).

```bash
xds open                          # the project browser
xds open ~/xd-projects/launch     # API :8765, Vite :5173, opens a browser tab
```

Headless commands (`xds audit`, `xds export`) run their own process and never disturb an open
editor.

---

## 1. Screen layout

```text
┌ SlideRail ┐┌──────── Stage ────────┐┌ Side panel ┐┌ Inspector ┐
│ slides    ││ mode switch · tools   ││ list of    ││ properties│
│ audit     ││ canvas                ││ this mode  ││ of the    │
│ format    ││              − 59% +  ││            ││ selection │
│ toolbar   ││                       ││ + add …    ││           │
└───────────┘└───────────────────────┘└────────────┘└───────────┘
 status bar: notices · saved/unsaved · format
```

| Area | Contents |
| --- | --- |
| **SlideRail** (left) | slides (click, drag to reorder, double-click the name to rename, `+`, duplicate, trash); **Audit** (**Live**: the text and spacing rules run on the active slide after every edit, a preview with its own counts and findings; then the audit's counts, findings with a **Fix** link where the fix is one value, **Fix all on this slide**, an eye to hide or show them on the canvas, `Shift + A`); **Format** (preset or custom size); toolbar: Open, Search, Snapshots, Undo, Redo, Save |
| **Stage** (center) | the mode switch (Present, then the layers front → back: Text, 2D, Scene); in Scene: **Open in Blender**; in Text and 2D: Snap and Guides (`G`). The canvas is the export's own renderer. Zoom floats at its bottom-right (click the % to fit), the **scene status** at its bottom-left. After an audit, findings are outlined on the canvas. |
| **Side panel** | Present: **Layers**, **Master** (the nodes on every slide, and whether this slide shows them) and **Exports**. Scene: **Scenes** (the scene files, each scene with the slides using it; **Reload**) and **Add model to this scene…** (Library (linked) or From file…). 2D: **+ New image…** (Library logos, the project's images, or **Shape…**: a drawn ornament). Text / 2D: the layer's nodes, flow groups folded under their group's row, and **+ New …** |
| **Inspector** (right) | Present: the brand (colors, type roles). Scene: **Scene** (which scene the slide shows, its file, camera and final engine, **Open in Blender**, **New scene for this slide**) and **Screens**. Text and 2D: the selected node's box, its **Layout** (what it is attached to, the pin diagram, **Attach to…**, fit to text), its **Group** when it is in one (direction, gap, align, padding, the box's pins, Ungroup), **Master** (show on every slide), **Variant** (an override for this format's orientation class) and its layer's fields (Text adds **Wrap** and **Treatments**). |

**Layers** (Present): Scene at the back, then 2D, then Text; the order is fixed. The eye hides a
layer on the canvas only, so you can work on what's under it; it is never saved, and exports
always include every layer. Double-click a row to edit that layer.

**Node rows**: drag to reorder, eye to hide (saved: left out of exports), lock to stop canvas
edits (editor only). A link icon means the block is attached to something (hover: what). A flow
group's members sit under the group's row: click it to select the group, fold it, or ungroup it.
A selected row adds bring forward, send backward and delete.

## 2. Modes

| Mode | Key | Edits |
| --- | --- | --- |
| **Present** | `1` | nothing on the canvas; the brand and exports |
| **Text** | `2` | `type` nodes |
| **2D** | `3` | `image` nodes |
| **Scene** | `4` | which Blender scene the slide shows; the scene itself is changed in Blender |

Every layer is visible (unless hidden with its eye in Layers); the mode decides which one you can
edit, and the store rejects edits to any other.

## 3. Keyboard and mouse

Shortcuts are ignored while typing in a field.

| Shortcut | Action |
| --- | --- |
| `Cmd/Ctrl + S` · `Z` · `Shift + Z` | save · undo · redo |
| `Cmd/Ctrl + K` · `O` | command palette · open project |
| `1`–`4` | switch mode |
| `A` · `Shift + A` · `G` | run audit · toggle audit regions · toggle guides |
| `Delete` / `Backspace` | delete the selection (respects locks) |
| `Shift + click` · marquee · `Cmd/Ctrl + A` | add to the selection · select by area · select all in the layer |
| `Cmd/Ctrl + D` | duplicate the selection; with nothing selected, the slide |
| `Cmd/Ctrl + C` · `V` | copy the selection (or, with nothing selected, the slide) · paste |
| `Cmd/Ctrl + G` · `Shift + Cmd/Ctrl + G` | group the selection as a column · ungroup |
| arrows | nudge the selection 1 px (`Shift`: `u`) |
| `Escape` | close the palette or a list; clear the selection |
| drag a knob on a selected block's edge | attach that edge: onto a block beyond it, stack against it (the top knob onto a block above: *below it*); onto a block beside it, share the edge; onto the canvas, pin it to the nearest line (margin, center, third, edge). A label says what you'll get; nothing moves when you let go |
| click a group member · double-click | select the whole flow group · work on that one member (until you click outside the group) |
| drag a related block | edits its relation instead of its box: a stack's gap, a pin's or align's offset (whole units while Snap is on); a side the layout sizes snaps back. In a group: along the flow, past a neighbor's center, it reorders; across, it snaps back; the whole group moves the group |
| drag or resize a block | **gap readouts**: the gap to the nearest block above, below, left and right, in `u`, with `=` when two sides match; with Snap on, a gap snaps to the `u` scale when no edge, margin or third is closer (`Alt` inverts snapping) |

Scene: Blender renders what you see, and **the scene is Blender's**: the products, their set and
light, the camera and the render settings are changed in Blender, not on the canvas (a hint on
the canvas says so). **Open in Blender**, change the scene there and save (`Cmd/Ctrl + S`): the
editor shows a quick preview at once and the final once things are still, keeping the older
picture meanwhile. Dropping a `.glb` or `.gltf` on the canvas imports it into the slide's scene.

**Copy and paste** is the editor's own clipboard (not the system one; it empties when another
project opens). Pasted nodes land on the active slide **in the same place** as the originals, in
front, selected, and the editor switches to their layer. A stacked text block keeps its anchor when
the anchor was copied with it or is on that slide; otherwise it is released where it is. A copied
slide is pasted right after the active one, and **duplicate** (the rail's copy icon, or
`Cmd/Ctrl + D` with nothing selected) inserts a copy right after the original; both show the
original's scene. Copies never carry audit exceptions: audit them again.

With several 2D nodes selected, the inspector shows their shared values (`—` where they differ)
and the toolbar adds **Align** and **Distribute**. Selection survives edits, undo, save and
reloads from disk. Undo has one step per drag or field change.

## 4. Walkthroughs

- **New project**: `Cmd/Ctrl + O` → **New project** → name, folder, format → **Create**. (Terminal:
  `xds init ~/xd-projects/launch --name "Launch"`.) It starts with one slide whose scene (`s1` in
  `scene.blend`) is a paper-colored studio, a one-color brand, and an `AGENTS.md` for AI agents.
- **Start from a layout**: `Cmd/Ctrl + K` → **Apply layout…** → a layout (its intent is the
  hint) → **Fill this slide** (your text blocks keep their words and take the layout's places by
  level), **Replace this slide's text and 2D** (the scene stays) or **New slide after
  this one**. The editor saves, applies and reloads; roles the layout needs are added. Layouts
  are written in relations, so the slide survives a format change. (Terminal: `xds layout list`,
  `xds layout apply . ID --mode new`; see [layouts](./layouts.md).)
- **Restore**: the rail's clock icon (or `Cmd/Ctrl + O` → **Restore**) lists the project's
  snapshots, newest first: the ones you took (**Snapshot now…**, with a label), the ones taken
  automatically before a big save (a format change, a slide added or removed, more than a quarter
  of the nodes changed), the safety copy taken before every restore, and migrate backups.
  **Restore** replaces project.json and screens on disk and reloads the editor; the state
  before is itself a snapshot, so a restore can be undone from the same list. Snapshots live in
  `.snapshots/`; the twenty newest automatic ones are kept, labelled ones until deleted.
  (Terminal: `xds snapshot . --label "…"`, `xds snapshot . --list`, `xds restore . ID`.)
- **Open a project**: `Cmd/Ctrl + O`, then a project or **Browse…**. One marked *needs migrate*
  opens on a **This project needs migrating** screen; **Migrate project** upgrades it and keeps a
  backup in `.migrate-backup/`.
- **Text**: declare a role in Present → Typography first (Font, Size range, Weight, Size, Color),
  then `2` → **+ New text…** → a role. Drag it, or type in the inspector; edges snap to the margin,
  the grid and other blocks. **Wrap**: Balance evens out a headline's lines, Pretty avoids a lone
  last word.
- **Attach**: a block attached to something stays right in every format. Select it and drag one
  of the **knobs** on its edges: onto another block to stack against it or share that edge, onto
  the canvas to pin the edge to the nearest line of the format. The relation is measured where
  the block already is, so nothing jumps. The inspector's **Layout** lists what the block is
  attached to, as sentences ("2u below Headline", "Left on the margin"), each with its gap or
  offset and an unlink button; the **pin diagram** pins an edge (or a center) to its nearest line
  with a click (click again to unpin), and **Attach to…** picks a block from a list. The canvas
  shows the relations of the selected block, each with a chip that detaches it (×). Dragging an
  attached block edits its gap or offset instead (whole units while Snap is on); blocks attached
  to it follow. **Fit to text** (Text only) makes the box as tall as its lines.
- **Expressive type**: give the role the `expressive` level (Present → Typography → Level) so its
  size can run free, then the Text inspector's **Treatments**: **Skew** (degrees), **Fill**
  Solid or None, **Stroke** (width in units, a color token), **Extrude** (depth, angle, steps,
  color), **Repeat** (count, dX, dY, alternate outlines, fade), **Plate** (padding, radius,
  stroke, fill) and **Fit width** (the widest line fills the box; the Size field shows the
  fitted size). Rotation stays in Transform. Fields turn amber outside the brand's expression
  system (Present → Brand), and the audit's `expression` rules say when a second angle, slant,
  stroke or ornament family creeps in ([design rules §8](./design-rules.md#8-expression-and-coherence)).
- **Group a column**: select two or more blocks of a slide and press `Cmd/Ctrl + G` (or
  **Column** / **Row** in the Layout section, or the palette). They become a flow group named
  after the first: laid out in order along the direction with a **Gap** in units between their
  ink, cross-aligned by **Align**, and the canvas shows the group's dashed box. A group selects as
  one: click any member to select them all and drag the group; double-click to work on one
  member, and drag it past a neighbor to reorder. The **Group** section edits it; **Pins** on the
  group place its box on the format's lines (then **Padding** insets the members), and unpinned it
  packs where its members are. **Ungroup** (`Shift + Cmd/Ctrl + G`, or the group row's button)
  leaves the blocks where the flow put them. Members' own stacks and aligns are overridden while
  they are in the group; the layer list shows them under the group's row.
- **Masters**: a block that belongs on every slide (the logo, a footer, a frame) is made
  a master node: select it and tick **Master → Show on every slide** in the inspector (or the
  palette). It moves to the project's master nodes, drawn behind each slide's own nodes of its
  layer, and its list row says *master*. Edit it on any slide: the change is for every slide.
  **Present → Master** lists them, **To slide** moves one back onto the active slide only, and
  **Show master nodes on this slide** leaves them all off one slide. Deleting a master node asks,
  since it disappears everywhere. Relations of a master node may only reach other master nodes;
  making a block a master releases its relations to the slide's blocks.
- **One source, several formats**: every format has an orientation class (portrait, square,
  landscape, story; the rail's Format selector and `xds formats` say which). A block that needs
  a different place or size in one class gets an override there: select it, tick **Variant →
  Override for landscape** (whatever the current class is), then edit as usual. While the override
  is on, every edit to that block goes into the override and the base keeps the other classes'
  values; the list row carries the class name. Untick to drop it (it asks when the override has
  values). To see the deck in another class without changing the project, use the Present
  panel's **Also export as…** (below), or `xds reflow . --check` for a table of what breaks per
  class.
- **Change the scene**: `4` → **Open in Blender** (the toolbar, the Scene inspector, or the
  palette's **Open this slide's scene in Blender**). Blender opens on the slide's scene: change
  the products, the set, the light or the camera there and save; the slide re-renders here. The
  xds device models are in Blender's asset browser as "xds models". If an xds command changed the
  file while Blender had it open, use File ▸ Revert in Blender before saving there.
- **A scene of its own**: a new slide shows the same scene as the slide before it. Scene
  inspector → **New scene for this slide** (or the palette) copies that scene, names it after the
  slide and shows it on the slide. To show another scene of the same file, pick it in **Shows**
  (its hint names the other slides using it) or click it in the **Scenes** panel; that is an
  undoable edit. A name the file doesn't have is flagged *not in the file*. (Terminal: `xds scene
  list`, `xds scene new . s3 --from s2`.)
- **Logo**: `3` → **+ New image…** → **Library** → a cortextech logo (`full-logomark` on dark
  backgrounds, `-white-bg` on white; always the full logo, on every slide). It's referenced, never copied, and
  arrives at its own aspect with Contain fit.
- **Ornaments**: `3` → **+ New image…** → **Shape…** → a star, sparkle, ring, rings, lens,
  ellipse, rectangle, line, plus, arc or grid (also **Add shape…** in the palette). It arrives as a
  6u square inside the margin with a 0.5u stroke in the slide's text color, drawn by the renderer
  (no file), and is placed, rotated, pinned and stacked like any 2D block. The **Shape** inspector
  sets the shape, the stroke width (in u) and color, the fill (Default, None or a brand color) and
  the shape's own knobs (points, count, spread, radius, angle, sweep). The audit's expression rules
  keep ornaments to one family and one stroke width per slide.
- **3D model**: `4` → **Add model to this scene…** → **Library (linked)** (iPhone 17 Pro, MacBook
  Pro 14″; linked, never copied) or **From file…** (`.glb`, `.gltf`, or drop the file on the
  canvas; it asks for a model id, then converts, checks and keeps it in `assets/models/`). It
  lands at the scene's origin: place it, light it and frame it in Blender. Which page a device's
  screen shows is the mesh's `xds_screen` property in Blender; the Scene inspector's **Screens**
  lists them, each with **Open page**.
- **Fonts**: Present → Typography header → download button → a Fontshare family. It's fetched once
  into the xds font library and shared by every project.
- **Format**: the rail's **Format** selector. Picking another preset (or typing a custom size)
  asks to **Reflow** the project to it ([design rules §1.4](./design-rules.md#14-xds-reflow)):
  one undo step, audit afterwards. To ship in another format without changing the project, use
  **Also export as…** (Export, below). (Terminal: `xds reflow . --format PRESET`, `--dry-run`.)
- **Text size that holds in every format**: give a role (Present → Typography) or a text block a
  **Scale** instead of a px **Size**: 1.2 means 1.2 × the level's band default for whatever format
  the project is in. A px size wins over a scale on the same role or block.
- **Audit**: `A` or **Run audit** (saves first). Click a finding to select its node. A finding
  whose fix is one value (a position, a size, a gap) shows **Fix**: one click applies it as one
  undo step, switches to the node's layer and selects it. **Fix all on this
  slide** applies every error's and warning's fix on the active slide (it asks first past five)
  and audits again; `info` findings are left to you. **Mark as intentional…** records an
  exception with your reason. (Terminal: `xds fix .`, see
  [design rules §6.1](./design-rules.md#61-applying-fixes).)
- **Export**: in the Present panel (`1`), **PNG** writes a PNG per slide and **PDF** the deck as
  one PDF, ready to upload as a LinkedIn carousel (a document post). Save first. Both are also
  in the command palette. It stops on open audit errors;
  **Export anyway** forces it and records that. Finished exports are listed in the Present panel.
  **Also export as…** picks another preset: the saved deck is reflowed to it (a target under
  `cache/targets/`, the source untouched), its orientation's overrides apply, and the PNGs land in
  `export/<stamp>-<preset>/`; the list shows the preset on that export. (Terminal:
  `xds export . --format PRESET`.)
- **Outside changes**: when an agent edits the files, the editor reloads at once. The file on disk
  is the truth, and unsaved editor edits are replaced (a notice says so). A save in Blender (or a
  changed screen page) leaves project.json alone: the editor keeps your edits and only re-renders
  the scene.

## 5. Feedback

| Where | Shows |
| --- | --- |
| status bar | notices; an *n live* chip (click: the Live section); Saved / Unsaved changes; the format and its unit `u` and margin `m` |
| scene status (canvas, bottom-left) | **Final**; **Preview**; **Rendering preview…**; **Rendering final** with its progress; *Waiting to render*; *showing an older picture* while the next renders; a render error (hover: the whole message) |
| rail | live findings for this slide (the Live section); audit counts and findings; per-slide error/warning badges; thumbnails: the audit's render, else a schematic of the 2D over the newest scene render the editor has (neutral gray until then) |
| canvas | live findings as thin dashed outlines; audit regions, with the message and fix on hover (both follow the eye toggle, `Shift + A`); the selected block's relations with their chips; a group's dashed box |
| inspectors | amber fields outside their guide range, fill bars on bounded fields; Scene: a scene not in the file, a scene without a camera, missing linked files, a screen mesh naming a screen the project doesn't have |
| whole window | the migrate screen for an older project |
| Present panel | export progress and finished files |

Closing the tab with unsaved edits asks first.
