import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Project } from "@xds/protocol";
import { SETTLE_MS, createSceneLoop, emptyScene, sceneSignature, type SceneHost, type SceneState } from "./scene";

function project(): Project {
  return {
    schemaVersion: 4,
    id: "p",
    name: "P",
    format: { width: 1080, height: 1350 },
    brand: { colors: [{ name: "paper", hex: "#ffffff" }], typography: {} },
    backdrop: { kind: "solid", color: "paper" },
    objects: [{ id: "cube", name: "Cube", kind: "box" }],
    slides: [
      {
        id: "s1",
        nodes: [
          { id: "c", layer: "render", data: { object: "cube" } },
          { id: "t", layer: "type", box: { x: 5, y: 5, w: 50, h: 10 }, data: { text: "Hi", role: "body" } },
        ],
      },
    ],
  };
}

/** A host with a fake server: each render resolves when the test says so. */
function host(start: Project) {
  const state = { project: start, activeSlideId: "s1", gesturing: false, readOnly: false, scenes: {} as Record<string, SceneState> };
  const calls: { quality: string; resolve: () => void; sig: string }[] = [];
  let n = 0;
  const h: SceneHost = {
    get: () => state,
    patch: (id, p) => {
      state.scenes = { ...state.scenes, [id]: { ...(state.scenes[id] ?? emptyScene()), ...p } };
    },
    render: (body) =>
      new Promise((resolve) => {
        const key = `k${++n}`;
        calls.push({
          quality: body.quality,
          sig: sceneSignature(body.project, body.slideId),
          resolve: () => resolve({ key, url: `/api/files/cache/scene/${key}.png`, quality: body.quality, meta: {} as never }),
        });
      }),
  };
  return { state, calls, h };
}

const flush = () => new Promise((r) => setTimeout(r, 0));

describe("the scene loop", () => {
  beforeEach(() => vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] }));
  afterEach(() => vi.useRealTimers());

  it("only what the scene depends on counts", () => {
    const p = project();
    const sig = sceneSignature(p, "s1");
    const text = structuredClone(p);
    (text.slides[0].nodes![1] as { data: { text: string } }).data.text = "A new headline";
    expect(sceneSignature(text, "s1")).toBe(sig);
    const turned = structuredClone(p);
    turned.slides[0].camera = { mode: "frame", yaw: 40 };
    expect(sceneSignature(turned, "s1")).not.toBe(sig);
    const backdrop = structuredClone(p);
    backdrop.backdrop = { kind: "sweep", color: "paper" };
    expect(sceneSignature(backdrop, "s1")).not.toBe(sig);
  });

  it("asks for a preview at once and the final once the document is still", async () => {
    const { state, calls, h } = host(project());
    const loop = createSceneLoop(h);
    loop.update();
    expect(calls.map((c) => c.quality)).toEqual(["preview"]);
    vi.advanceTimersByTime(SETTLE_MS - 1);
    expect(calls.length).toBe(1);
    vi.advanceTimersByTime(1);
    expect(calls.map((c) => c.quality)).toEqual(["preview", "final"]);
    calls[1].resolve(); // the final lands first…
    vi.useRealTimers();
    await flush();
    calls[0].resolve(); // …and the late preview of the same state doesn't replace it
    await flush();
    expect(state.scenes.s1.image?.quality).toBe("final");
  });

  it("keeps one preview in flight, always for the newest state, and no final while dragging", async () => {
    const { state, calls, h } = host(project());
    const loop = createSceneLoop(h);
    state.gesturing = true;
    loop.update();
    for (const yaw of [10, 20, 30]) {
      const p = structuredClone(state.project);
      p.slides[0].camera = { mode: "frame", yaw };
      state.project = p;
      loop.update();
    }
    expect(calls.map((c) => c.quality)).toEqual(["preview"]); // the rest wait for it
    vi.advanceTimersByTime(SETTLE_MS * 4);
    expect(calls.length).toBe(1); // no final mid-gesture
    vi.useRealTimers();
    calls[0].resolve();
    await flush();
    await flush();
    expect(calls.length).toBe(2);
    expect(calls[1].quality).toBe("preview");
    expect(calls[1].sig).toBe(sceneSignature(state.project, "s1")); // the newest state, not each step
    expect(state.scenes.s1.image?.url).toBe("/api/files/cache/scene/k1.png"); // an older picture meanwhile
  });

  it("asks for nothing when the slide's scene didn't change", () => {
    const { state, calls, h } = host(project());
    const loop = createSceneLoop(h);
    loop.update();
    const p = structuredClone(state.project);
    (p.slides[0].nodes![1] as { data: { text: string } }).data.text = "edited";
    state.project = p;
    loop.update();
    expect(calls.length).toBe(1);
  });
});
