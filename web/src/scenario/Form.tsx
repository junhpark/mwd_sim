// The scenario form: geology, equipment and control, pattern, engine and logging,
// effects. Fields that it does not show are edited in the YAML tab.

import { useState } from "react";

import type { Schemas } from "../api/client";
import { formatNumber } from "../format";
import { S } from "../strings";
import { Check, Group, labelOf, Num, Numbers, Select, Text, useForm, Vec3 } from "./fields";
import { editList, freshKey, getAt, type Json, moved, problemsAt, renameKey, setAt, type Tree, treePath } from "./paths";
import { CONTROL_FIELDS, FEATURE_FIELDS, type FieldSpec, newFeature, newPattern, PATTERN_FIELDS } from "./spec";

type Catalog = Schemas["EquipmentCatalog"];
type Limits = Schemas["ConfigLimits"];

const s = S.scenario;
const asTree = (value: Json | undefined): Tree =>
  value !== null && typeof value === "object" && !Array.isArray(value) ? value : {};
const asList = (value: Json | undefined): Json[] => (Array.isArray(value) ? value : []);

function Auto({ base, fields }: { base: string; fields: FieldSpec[] }) {
  return (
    <>
      {fields.map(([key, kind]) => {
        const path = `${base}.${key}`;
        if (kind === "vec3") return <Vec3 key={key} path={path} />;
        if (kind === "bool") return <Check key={key} path={path} />;
        if (kind === "text") return <Text key={key} path={path} />;
        if (kind === "numbers") return <Numbers key={key} path={path} />;
        return <Num key={key} path={path} integer={kind === "int"} />;
      })}
    </>
  );
}

function RowButtons({ path, index, count }: { path: string; index: number; count: number }) {
  const { edit } = useForm();
  return (
    <span className="row-buttons">
      <button
        type="button"
        className="btn btn-icon"
        title={s.up}
        aria-label={s.up}
        disabled={index === 0}
        onClick={() => edit((tree) => editList(tree, path, (list) => moved(list, index, -1)))}
      >
        ↑
      </button>
      <button
        type="button"
        className="btn btn-icon"
        title={s.down}
        aria-label={s.down}
        disabled={index >= count - 1}
        onClick={() => edit((tree) => editList(tree, path, (list) => moved(list, index, 1)))}
      >
        ↓
      </button>
      <button
        type="button"
        className="btn btn-icon"
        title={s.remove}
        aria-label={s.remove}
        onClick={() => edit((tree) => setAt(tree, `${path}.${index}`, undefined))}
      >
        ✕
      </button>
    </span>
  );
}

function UnitName({ name }: { name: string }) {
  const { edit } = useForm();
  return (
    <label className="field" data-field={`geology.units.${name}`}>
      <span className="field-label">{s.unitName}</span>
      <input
        type="text"
        key={name}
        defaultValue={name}
        data-path={`geology.units.${name}#name`}
        onBlur={(event) => {
          const next = event.target.value.trim();
          if (next === name || next === "") return;
          edit((tree) => {
            const units = asTree(getAt(tree, "geology.units"));
            if (next in units) return tree;
            // The layers and thin layers that name this unit follow the new name.
            let out = setAt(tree, "geology.units", renameKey(units, name, next));
            asList(getAt(out, "geology.layering.sequence")).forEach((layer, index) => {
              if (asTree(layer).unit === name) out = setAt(out, `geology.layering.sequence.${index}.unit`, next);
            });
            asList(getAt(out, "geology.features")).forEach((feature, index) => {
              if (asTree(feature).unit === name) out = setAt(out, `geology.features.${index}.unit`, next);
            });
            return out;
          });
        }}
      />
    </label>
  );
}

function Geology({ catalog }: { catalog: Catalog }) {
  const { raw, edit } = useForm();
  const geology = asTree(raw.geology);
  const units = Object.keys(asTree(geology.units));
  const sequence = asList(getAt(raw, "geology.layering.sequence"));
  const features = asList(geology.features);
  const [featureType, setFeatureType] = useState("fracture_zone");
  return (
    <>
      <Group title={s.groups.grid}>
        <Vec3 path="geology.grid.origin_m" />
        <Vec3 path="geology.grid.size_m" />
        <Vec3 path="geology.grid.cell_m" />
      </Group>

      <Group
        title={s.groups.units}
        actions={
          <button
            type="button"
            className="btn btn-quiet"
            data-testid="add-unit"
            onClick={() =>
              edit((tree) => {
                const name = freshKey(asTree(getAt(tree, "geology.units")), "unit");
                return setAt(tree, `geology.units.${name}`, { class: "medium", ucs_mean_mpa: 100 });
              })
            }
          >
            + {s.add}
          </button>
        }
      >
        {units.map((name) => (
          <div className="row" key={name} data-row={`geology.units.${name}`}>
            <UnitName name={name} />
            <Select path={`geology.units.${name}.class`} options={catalog.options.unit_classes ?? []} />
            <Num path={`geology.units.${name}.ucs_mean_mpa`} />
            <Num path={`geology.units.${name}.ucs_cv`} />
            <Num path={`geology.units.${name}.abrasivity`} />
            <Num path={`geology.units.${name}.fracture_index`} />
            <span className="row-buttons">
              <button
                type="button"
                className="btn btn-icon"
                title={s.remove}
                aria-label={s.remove}
                disabled={units.length <= 1}
                onClick={() => edit((tree) => setAt(tree, `geology.units.${name}`, undefined))}
              >
                ✕
              </button>
            </span>
          </div>
        ))}
      </Group>

      <Group title={s.groups.layering}>
        <Num path="geology.layering.dip_deg" />
        <Num path="geology.layering.dip_dir_deg" />
        <Num path="geology.layering.undulation_m" />
        <Num path="geology.layering.undulation_corr_len_m" />
      </Group>

      <Group
        title={s.groups.sequence}
        actions={
          <button
            type="button"
            className="btn btn-quiet"
            data-testid="add-layer"
            onClick={() =>
              edit((tree) =>
                editList(tree, "geology.layering.sequence", (list) => {
                  // The layer above gets a thickness: only the last one reaches the bottom.
                  const above = list.map((layer, index) =>
                    index === list.length - 1 && asTree(layer).thickness_m == null
                      ? { ...asTree(layer), thickness_m: 1 }
                      : layer,
                  );
                  return [...above, { unit: units[units.length - 1] ?? "" }];
                }),
              )
            }
          >
            + {s.add}
          </button>
        }
      >
        {sequence.map((_, index) => (
          <div className="row" key={index} data-row={`geology.layering.sequence.${index}`}>
            <Select path={`geology.layering.sequence.${index}.unit`} options={units} optionLabel={(v) => v} />
            <Num
              path={`geology.layering.sequence.${index}.thickness_m`}
              hint={index === sequence.length - 1 ? s.toBottom : undefined}
            />
            <RowButtons path="geology.layering.sequence" index={index} count={sequence.length} />
          </div>
        ))}
      </Group>

      <Group
        title={s.groups.features}
        actions={
          <span className="group-actions">
            <select
              aria-label={s.labels.type}
              data-testid="feature-type"
              value={featureType}
              onChange={(event) => setFeatureType(event.target.value)}
            >
              {(catalog.options.feature_types ?? []).map((type) => (
                <option key={type} value={type}>
                  {s.choices[type] ?? type}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="btn btn-quiet"
              data-testid="add-feature"
              onClick={() =>
                edit((tree) =>
                  editList(tree, "geology.features", (list) => [
                    ...list,
                    newFeature(featureType, asTree(tree.geology)),
                  ]),
                )
              }
            >
              + {s.add}
            </button>
          </span>
        }
      >
        {features.map((feature, index) => {
          const type = String(asTree(feature).type ?? "");
          const base = `geology.features.${index}`;
          return (
            <div className="row" key={index} data-row={base}>
              <span className="row-title">{s.choices[type] ?? type}</span>
              <Auto base={base} fields={FEATURE_FIELDS[type] ?? []} />
              {type === "thin_layer" && <Select path={`${base}.unit`} options={units} optionLabel={(v) => v} />}
              <RowButtons path="geology.features" index={index} count={features.length} />
            </div>
          );
        })}
      </Group>
    </>
  );
}

function limitText(limit: Schemas["SettingLimit"] | undefined): { text: string; title: string } | null {
  if (!limit || (limit.low == null && limit.high == null)) return null;
  const side = (value: number | null | undefined) => (value == null ? "–" : formatNumber(value, 4));
  const sources = [limit.low_source, limit.high_source].filter(Boolean).join(" / ");
  return { text: s.limit(side(limit.low), side(limit.high), limit.unit), title: sources };
}

function Equipment({ catalog, limits }: { catalog: Catalog; limits: Limits[] }) {
  const { raw, filled } = useForm();
  const entries = asList(raw.equipment);
  return (
    <>
      {entries.map((entry, index) => {
        const base = `equipment.${index}`;
        const item = asTree(entry);
        const method = String(item.method ?? getAt(filled ?? undefined, `${base}.method`) ?? "");
        const configId = String(item.config_id ?? "");
        const found = limits.find((limit) => limit.config_id === configId) ?? limits[index];
        const tools = catalog.tools.filter((tool) => !method || tool.methods.includes(method));
        const control = asTree(item.control);
        const filledControl = asTree(getAt(filled ?? undefined, `${base}.control`));
        // Settings that this entry writes, that its mode uses, or that have a limit.
        const settings = CONTROL_FIELDS.filter(
          (key) =>
            key in control ||
            filledControl[key] != null ||
            found?.settings.some((limit) => limit.field === `control.${key}`),
        );
        return (
          <div className="card" key={index} data-row={base}>
            <h3>{configId || `${labelOf("config_id")} ${index + 1}`}</h3>
            <Group title={s.groups.tool}>
              <Text path={`${base}.config_id`} />
              <Select
                path={`${base}.profile`}
                options={catalog.profiles.map((profile) => profile.profile)}
                optionLabel={(v) => v}
              />
              <Select path={`${base}.method`} options={catalog.methods} optionLabel={(v) => v} />
              <Select
                path={`${base}.tool.id`}
                options={tools.map((tool) => tool.tool_id)}
                optionLabel={(v) => v}
                wide
              />
              <Num path={`${base}.tool.bit_d_mm`} />
            </Group>
            <Group title={s.groups.control}>
              <Select path={`${base}.control.mode`} options={catalog.control_modes} />
              {settings.map((key) => {
                const hint = limitText(found?.settings.find((limit) => limit.field === `control.${key}`));
                return <Num key={key} path={`${base}.control.${key}`} hint={hint?.text} hintTitle={hint?.title} />;
              })}
            </Group>
            <Group title={s.groups.string}>
              <Num path={`${base}.string.rod_length_m`} />
              <Select path={`${base}.logger.log_mode`} options={catalog.options.log_modes ?? []} />
            </Group>
          </div>
        );
      })}
    </>
  );
}

function Pattern({ catalog }: { catalog: Catalog }) {
  const { raw, edit } = useForm();
  const pattern = asTree(raw.pattern);
  const type = String(pattern.type ?? "");
  return (
    <Group title={s.sections.pattern!}>
      <Select
        path="pattern.type"
        options={catalog.options.pattern_types ?? []}
        onPick={(picked) => edit((tree) => setAt(tree, "pattern", newPattern(picked, asTree(tree.pattern))))}
      />
      <Auto base="pattern" fields={PATTERN_FIELDS[type] ?? []} />
      {type === "hole_list" && (
        <p className="muted wide" data-field="pattern.holes">
          {s.groups.holeList(asList(pattern.holes).length)}
        </p>
      )}
    </Group>
  );
}

function Engine({ catalog }: { catalog: Catalog }) {
  const { raw, filled, edit } = useForm();
  // A scenario may give one seed for all three: writing one of them spells them out.
  const spell = (tree: Tree): Tree => {
    if (tree.seeds !== undefined || !filled?.seeds) return tree;
    const rest = { ...tree };
    delete rest.seed;
    return { ...rest, seeds: filled.seeds };
  };
  const seedEdit = (change: (tree: Tree) => Tree) => edit((tree) => change(spell(tree)));
  const timeDomain = (getAt(raw, "engine.kind") ?? getAt(filled ?? undefined, "engine.kind")) === "time_domain";
  return (
    <>
      <Group title={s.groups.general}>
        <Text path="name" wide />
        <SeedFields edit={seedEdit} />
      </Group>
      <Group title={s.groups.engine}>
        <Select path="engine.kind" options={catalog.options.engine_kinds ?? []} />
        <Num path="engine.dz_m" />
        {timeDomain && <Num path="engine.dt_s" />}
        {timeDomain && <Num path="engine.control_dt_s" />}
        <Num path="engine.move_time_s" />
        {timeDomain && <Num path="engine.max_hole_time_s" />}
        <Select path="interaction.model" options={catalog.options.interaction_models ?? []} optionLabel={(v) => v} />
      </Group>
      <Group title={s.groups.logging}>
        <Num path="logging.depth_interval_m" />
        <Num path="logging.time_rate_hz" />
      </Group>
    </>
  );
}

function SeedFields({ edit }: { edit: (change: (tree: Tree) => Tree) => void }) {
  const form = useForm();
  const seeds = asTree(form.raw.seeds ?? form.filled?.seeds);
  return (
    <>
      {["geology", "operation", "sensor"].map((key) => (
        <label className="field" key={key} data-field={`seeds.${key}`}>
          <span className="field-label">{s.labels[key]}</span>
          <input
            type="number"
            step={1}
            data-path={`seeds.${key}`}
            aria-invalid={problemsAt(form.problems, `seeds.${key}`).length > 0}
            value={seeds[key] == null ? "" : String(seeds[key])}
            onChange={(event) => {
              const value = Number(event.target.value);
              if (event.target.value !== "" && Number.isInteger(value)) {
                edit((tree) => setAt(tree, `seeds.${key}`, value));
              }
            }}
          />
        </label>
      ))}
    </>
  );
}

function Effects() {
  const { filled, raw } = useForm();
  const names = Object.keys({ ...asTree(filled?.effects), ...asTree(raw.effects) }).filter(
    (name) => typeof asTree(getAt(filled ?? raw, `effects.${name}`)).enabled === "boolean",
  );
  return (
    <Group title={s.groups.effects}>
      {names.map((name) => (
        <Check key={name} path={`effects.${name}.enabled`} label={s.effects[name] ?? name} />
      ))}
      <p className="muted small wide">{s.groups.effectsNote}</p>
    </Group>
  );
}

export const SECTIONS = ["geology", "equipment", "pattern", "engine", "effects"] as const;
export type Section = (typeof SECTIONS)[number];

// Roots of the scenario tree that each section shows (for the count of its problems).
const ROOTS: Record<Section, string[]> = {
  geology: ["geology"],
  equipment: ["equipment"],
  pattern: ["pattern"],
  engine: ["name", "seed", "seeds", "engine", "logging", "interaction"],
  effects: ["effects"],
};

export function sectionProblems(section: Section, problems: { loc: string }[]): number {
  return problems.filter((problem) => {
    const at = treePath(problem.loc);
    return ROOTS[section].some((root) => at === root || at.startsWith(`${root}.`));
  }).length;
}

export function ScenarioForm({
  section,
  catalog,
  limits,
}: {
  section: Section;
  catalog: Catalog;
  limits: Limits[];
}) {
  return (
    <div className="scenario-form" data-testid="scenario-form" data-section={section}>
      {section === "geology" && <Geology catalog={catalog} />}
      {section === "equipment" && <Equipment catalog={catalog} limits={limits} />}
      {section === "pattern" && <Pattern catalog={catalog} />}
      {section === "engine" && <Engine catalog={catalog} />}
      {section === "effects" && <Effects />}
    </div>
  );
}
