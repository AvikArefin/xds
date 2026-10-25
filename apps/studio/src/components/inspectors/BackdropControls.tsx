/**
 * The backdrop a scene stands in front of (lighting-and-backdrops §4): its kind, its color, a
 * sweep's floor, and whether a flat backdrop shows the products' shadows. Used for a slide's
 * override (Scene inspector) and for the project's backdrop (Present → Brand).
 */
import type { Backdrop, Project } from "@xds/protocol";
import { Checkbox, Row, Segmented, Select } from "../ui";

function PaintSelect({
  project,
  value,
  onChange,
  disabled,
  noneLabel,
}: {
  project: Project;
  value: string | undefined;
  onChange: (v: string | undefined) => void;
  disabled?: boolean;
  noneLabel?: string;
}) {
  const options = project.brand.colors.map((c) => ({ value: c.name, label: c.name, hint: c.hex, swatch: c.hex }));
  // a #rrggbb written in the file (e.g. carried over from an old background) stays choosable
  if (value && !options.some((o) => o.value === value)) options.unshift({ value, label: value, hint: "hex", swatch: value });
  return <Select value={value} options={options} noneLabel={noneLabel} disabled={disabled} onChange={onChange} />;
}

export function BackdropControls({
  project,
  value,
  overridden,
  disabled,
  onPatch,
}: {
  project: Project;
  /** The effective backdrop. */
  value: Backdrop;
  /** The fields this level sets (a slide's override); marks them. */
  overridden?: Partial<Backdrop> | null;
  disabled?: boolean;
  onPatch: (patch: Partial<Backdrop>, remove?: (keyof Backdrop)[]) => void;
}) {
  const mark = (k: keyof Backdrop) => (overridden && k in overridden ? " set" : "");
  return (
    <div className="backdrop">
      <Row label={<span className={`lbl${mark("kind")}`}>Kind</span>}>
        <Segmented
          value={value.kind ?? "solid"}
          disabled={disabled}
          options={[
            { value: "solid", label: "Solid", title: "A flat color, exact to the hex; the products' shadows fall on it" },
            { value: "sweep", label: "Sweep", title: "A studio paper roll, lit with the scene: it shades and catches real shadows" },
          ]}
          onChange={(kind) => onPatch({ kind })}
        />
      </Row>
      <Row label={<span className={`lbl${mark("color")}`}>{value.kind === "sweep" ? "Wall" : "Color"}</span>}>
        <PaintSelect project={project} value={value.color} disabled={disabled} onChange={(color) => color && onPatch({ color })} />
      </Row>
      {value.kind === "sweep" ? (
        <Row label={<span className={`lbl${mark("floor")}`}>Floor</span>} hint="the floor's color; the wall's when unset">
          <PaintSelect
            project={project}
            value={value.floor ?? undefined}
            noneLabel="Same as the wall"
            disabled={disabled}
            onChange={(floor) => (floor ? onPatch({ floor }) : onPatch({}, ["floor"]))}
          />
        </Row>
      ) : (
        <Row label={<span className={`lbl${mark("shadow")}`}>Shadow</span>}>
          <Checkbox
            checked={value.shadow !== false}
            disabled={disabled}
            label="The products' shadows on the color"
            onChange={(on) => onPatch({ shadow: on })}
          />
        </Row>
      )}
    </div>
  );
}
