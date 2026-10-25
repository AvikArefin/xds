export * from "./generated/project";

import type { ImageData, ImageNode, RenderNode, ShapeData, TypeNode } from "./generated/project";

/**
 * The three layers, back to front; also the editor's edit modes (plus "present"). The order is
 * fixed: the scene (the backdrop and the 3D, rendered by Blender) is opaque, so images and type
 * always sit in front of it.
 */
export type Layer = "render" | "image" | "type";
export type Node = ImageNode | TypeNode | RenderNode;
export type BoxNode = ImageNode | TypeNode;
export type Vec3 = [number, number, number];

export const LAYERS: Layer[] = ["render", "image", "type"];

/** An image-layer node's data is an asset reference or a drawn shape (an ornament). */
export const isShape = (d: ImageNode["data"]): d is ShapeData => "shape" in d;
export const isAsset = (d: ImageNode["data"]): d is ImageData => "asset" in d;
/** The ornaments the renderer draws (data-models §2.5d). */
export type Shape = ShapeData["shape"];
/** The node's stack (`layout.stack`). */
export const stackOf = (n: Node) => (n.layer === "render" ? undefined : n.layout?.stack ?? undefined);
export const LAYER_LABELS: Record<Layer, string> = {
  type: "Text",
  image: "2D",
  render: "Scene",
};
