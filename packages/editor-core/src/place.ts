/**
 * Per-object placement (`data.place` on a render node, lighting-and-backdrops §3): one object's
 * projected bounds at (x, y)% of the canvas with a height of `height`% of the canvas height. The
 * scene renderer solves it (`xds/blender/framing.py` `place_object`); the editor only reads and
 * writes the numbers.
 */
export interface PlaceTarget {
  x: number;
  y: number;
  height: number;
}

export const PLACE_DEFAULTS: PlaceTarget = { x: 50, y: 55, height: 40 };

export function resolvePlace(p: Partial<PlaceTarget> | null | undefined): PlaceTarget {
  return { x: p?.x ?? PLACE_DEFAULTS.x, y: p?.y ?? PLACE_DEFAULTS.y, height: p?.height ?? PLACE_DEFAULTS.height };
}
