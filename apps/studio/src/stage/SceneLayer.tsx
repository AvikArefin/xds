/**
 * The scene layer: what Blender rendered of the slide's scene (the set, the products, their
 * light and shadows), drawn as one image at the back of the stage.
 *
 * The image can be older than the document (the editor shows the newest picture it has while
 * the next one renders, store/scene.ts) and smaller than the canvas (a preview); it is always
 * drawn at the canvas size.
 */
import { useState } from "react";
import { usePending, useFailure } from "./readiness";

export interface SceneLayerProps {
  width: number;
  height: number;
  /** The rendered scene; undefined: not rendered yet. */
  url: string | undefined;
  /** Render page: the slide isn't ready until the image is in. */
  waitForImage?: boolean;
}

export function SceneLayer({ width, height, url, waitForImage }: SceneLayerProps) {
  const [loaded, setLoaded] = useState<{ url: string; ok: boolean } | null>(null);
  const done = url !== undefined && loaded?.url === url;
  usePending("scene", "scene: rendering", !!waitForImage && !done);
  useFailure("scene", waitForImage && loaded && loaded.url === url && !loaded.ok ? `the scene image did not load (${url})` : null);
  return (
    <div data-layer="render" style={{ position: "absolute", inset: 0 }}>
      {url && (
        <img
          key={url}
          src={url}
          alt=""
          draggable={false}
          onLoad={() => setLoaded({ url, ok: true })}
          onError={() => setLoaded({ url, ok: false })}
          style={{ position: "absolute", left: 0, top: 0, width, height, userSelect: "none" }}
        />
      )}
    </div>
  );
}
