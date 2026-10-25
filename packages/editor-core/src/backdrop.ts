/**
 * The backdrop a slide's scene stands in front of (data-models §2.8a): `project.backdrop` with
 * the slide's override merged field by field, as the scene renderer resolves it.
 */
import type { Backdrop, Project, Slide } from "@xds/protocol";

export function effectiveBackdrop(project: Project, slide: Slide | null | undefined): Backdrop {
  const out: Backdrop = { ...project.backdrop };
  for (const [k, v] of Object.entries(slide?.backdrop ?? {})) {
    if (v !== null && v !== undefined) (out as unknown as Record<string, unknown>)[k] = v;
  }
  return out;
}

/** A brand token's hex, or a `#rrggbb` value itself (lowercase); null for anything else. */
export function colorHexOf(project: Project, value: string | null | undefined): string | null {
  if (!value) return null;
  const token = project.brand?.colors?.find((c) => c.name === value);
  if (token) return token.hex.toLowerCase();
  return /^#[0-9a-fA-F]{6}$/.test(value) ? value.toLowerCase() : null;
}
