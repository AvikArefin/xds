"""v4 → v5: Blender owns the 3D scene; project.json keeps none of it.

v4 described each slide's scene in project.json and rebuilt it in Blender for every render. v5
renders a .blend: the project's `scene.blend` holds one Blender scene per slide, and Blender
owns everything in it (the products and their poses, the lights, the world, the set, the
camera, the render settings). This step

- asks the runner to build `scene.blend` from the v4 settings before anything is written
  (`report.blend`; `migrate/v4scene.py`), so each slide renders as it did; a library model is
  linked from the xds library, a project model imported into the file;
- sets `blend: "scene.blend"` on the project and `scene: "<slide id>"` on every slide;
- removes what moved into the file: `lighting`, `backdrop`, `render`, `materials`, `objects`,
  each slide's `lighting`, `backdrop` and `camera`, the render nodes (slides and master), the
  model assets (their files stay in assets/), and the relations that anchored to a render node,
  with the flow groups that leaves empty.

Device screens stay xds's: a screen mesh that showed a page gets the `xds_screen` property in
its scene, naming the screen.
"""

from __future__ import annotations

import copy
from typing import Any

from .m0004_scene_paints_backdrop import _drop_relations

BLEND = "scene.blend"


def upgrade(doc: dict[str, Any], report: Any) -> dict[str, Any]:
    doc.pop("__designs", None)
    report.blend = {"out": BLEND, "doc": copy.deepcopy(doc)}

    slides = doc.get("slides") or []
    master = doc.get("master") if isinstance(doc.get("master"), dict) else None
    scopes = [s.get("nodes") or [] for s in slides] + ([master.get("nodes") or []] if master else [])
    gone = {n.get("id") for nodes in scopes for n in nodes if n.get("layer") == "render"}

    released: list[str] = []
    for nodes in scopes:
        for n in nodes:
            if n.get("id") in gone:
                continue
            if _drop_relations(n, gone):
                released.append(n.get("id", "?"))
            for variant in (n.get("variants") or {}).values():
                if isinstance(variant, dict) and _drop_relations(variant, gone):
                    released.append(n.get("id", "?"))
    if master is not None:
        master["nodes"] = [n for n in master.get("nodes") or [] if n.get("layer") != "render"]
    for s in slides:
        s["nodes"] = [n for n in s.get("nodes") or [] if n.get("layer") != "render"]
        for k in ("lighting", "backdrop", "camera"):
            s.pop(k, None)
        s["scene"] = s.get("id")
        if isinstance(s.get("groups"), dict):
            used = {n.get("layout", {}).get("group") for n in s["nodes"] if isinstance(n.get("layout"), dict)}
            s["groups"] = {k: v for k, v in s["groups"].items() if k in used}
            if not s["groups"]:
                s.pop("groups")

    models = [a for a in doc.get("assets") or [] if a.get("kind") == "model"]
    doc["assets"] = [a for a in doc.get("assets") or [] if a.get("kind") != "model"]
    for k in ("lighting", "backdrop", "render", "materials", "objects", "layerOrder"):
        doc.pop(k, None)
    doc["blend"] = BLEND

    report.notes.append(f"{BLEND}: one Blender scene per slide, named after it, built from the slides' "
                        "lighting, backdrop, camera and render nodes; Blender owns them from now on")
    if gone:
        report.notes.append(f"{len(gone)} render node(s) moved into {BLEND}")
    if models:
        report.notes.append("model assets now live in the scenes (library models linked, project models "
                            "imported; the files stay in assets/): " + ", ".join(a.get("id", "?") for a in models))
    if released:
        report.notes.append(f"relations to a render node released on: {', '.join(sorted(set(released)))}")
    return doc
