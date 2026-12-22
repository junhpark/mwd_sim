// Inputs of the scenario form. Each is bound to a path of the scenario tree: it shows
// the value written there (or the default as a placeholder), writes back on change
// and shows the problems that the server reports for that path.

import { createContext, type ReactNode, useContext } from "react";

import { S } from "../strings";
import { getAt, type Json, parseNumber, parseNumbers, type Problem, problemsAt, setAt, type Tree } from "./paths";
import { unitOf } from "./spec";

export interface FormContext {
  raw: Tree;
  filled: Tree | null;
  problems: Problem[];
  edit: (change: (raw: Tree) => Tree) => void;
}

const Context = createContext<FormContext | null>(null);
export const FormProvider = Context.Provider;

export function useForm(): FormContext {
  const found = useContext(Context);
  if (!found) throw new Error("a field outside the scenario form");
  return found;
}

const lastKey = (path: string) => path.slice(path.lastIndexOf(".") + 1);
export const labelOf = (path: string) => S.scenario.labels[lastKey(path)] ?? lastKey(path);
const shown = (value: Json | undefined) => (value == null ? "" : String(value));

interface FieldProps {
  path: string;
  label?: string;
  hint?: ReactNode;
  hintTitle?: string;
  wide?: boolean;
}

function Shell({
  path,
  label,
  hint,
  hintTitle,
  wide,
  unit,
  children,
}: FieldProps & { unit?: string; children: ReactNode }) {
  const { problems } = useForm();
  const found = problemsAt(problems, path);
  return (
    <label className={`field${found.length ? " invalid" : ""}${wide ? " wide" : ""}`} data-field={path}>
      <span className="field-label">
        {label ?? labelOf(path)}
        {unit && <span className="unit"> {unit}</span>}
      </span>
      {children}
      {hint && (
        <span className="field-hint" title={hintTitle}>
          {hint}
        </span>
      )}
      {found.map((problem, index) => (
        <span className="field-error" key={index}>
          {problem.msg}
        </span>
      ))}
    </label>
  );
}

export function Num(props: FieldProps & { integer?: boolean }) {
  const { raw, filled, problems, edit } = useForm();
  const { path } = props;
  const fallback = getAt(filled ?? undefined, path);
  return (
    <Shell {...props} unit={unitOf(lastKey(path))}>
      <input
        type="number"
        step={props.integer ? 1 : "any"}
        data-path={path}
        aria-invalid={problemsAt(problems, path).length > 0}
        value={shown(getAt(raw, path))}
        placeholder={fallback == null ? "" : `${S.scenario.default} ${shown(fallback)}`}
        onChange={(event) => {
          const value = parseNumber(event.target.value);
          if (value !== null) edit((tree) => setAt(tree, path, value));
        }}
      />
    </Shell>
  );
}

export function Text(props: FieldProps & { onCommit?: (value: string) => void }) {
  const { raw, filled, problems, edit } = useForm();
  const { path } = props;
  return (
    <Shell {...props}>
      <input
        type="text"
        data-path={path}
        aria-invalid={problemsAt(problems, path).length > 0}
        value={shown(getAt(raw, path))}
        placeholder={shown(getAt(filled ?? undefined, path))}
        onChange={(event) => {
          const value = event.target.value;
          edit((tree) => setAt(tree, path, value === "" ? undefined : value));
        }}
      />
    </Shell>
  );
}

export function Select(
  props: FieldProps & { options: string[]; onPick?: (value: string) => void; optionLabel?: (v: string) => string },
) {
  const { raw, filled, problems, edit } = useForm();
  const { path, options } = props;
  const value = shown(getAt(raw, path) ?? getAt(filled ?? undefined, path));
  const all = value !== "" && !options.includes(value) ? [value, ...options] : options;
  return (
    <Shell {...props}>
      <select
        data-path={path}
        aria-invalid={problemsAt(problems, path).length > 0}
        value={value}
        onChange={(event) => {
          const picked = event.target.value;
          if (props.onPick) props.onPick(picked);
          else edit((tree) => setAt(tree, path, picked));
        }}
      >
        {value === "" && <option value="" />}
        {all.map((option) => (
          <option key={option} value={option}>
            {props.optionLabel?.(option) ?? S.scenario.choices[option] ?? option}
          </option>
        ))}
      </select>
    </Shell>
  );
}

export function Check({ path, label }: { path: string; label?: string }) {
  const { raw, filled, edit } = useForm();
  const value = getAt(raw, path) ?? getAt(filled ?? undefined, path);
  return (
    <label className="check field-check" data-field={path}>
      <input
        type="checkbox"
        data-path={path}
        checked={value === true}
        onChange={(event) => edit((tree) => setAt(tree, path, event.target.checked))}
      />
      {label ?? labelOf(path)}
    </label>
  );
}

/** Three numbers (east, north, up). The whole vector is written at once. */
export function Vec3(props: FieldProps) {
  const { raw, filled, problems, edit } = useForm();
  const { path } = props;
  const written = getAt(raw, path);
  const fallback = getAt(filled ?? undefined, path);
  const values = (Array.isArray(written) ? written : Array.isArray(fallback) ? fallback : [null, null, null]) as Json[];
  return (
    <Shell {...props} unit={unitOf(lastKey(path))} wide>
      <span className="vec">
        {[0, 1, 2].map((k) => (
          <input
            key={k}
            type="number"
            step="any"
            data-path={`${path}.${k}`}
            aria-invalid={problemsAt(problems, `${path}.${k}`).length > 0}
            value={shown(values[k])}
            onChange={(event) => {
              const value = parseNumber(event.target.value);
              if (value == null) return;
              const next = [...values];
              next[k] = value;
              edit((tree) => setAt(tree, path, next));
            }}
          />
        ))}
      </span>
    </Shell>
  );
}

/** A list of numbers written as text ("0, 15, 30"). */
export function Numbers(props: FieldProps) {
  const { raw, problems, edit } = useForm();
  const { path } = props;
  const written = getAt(raw, path);
  return (
    <Shell {...props} unit={unitOf(lastKey(path))} wide>
      <input
        type="text"
        data-path={path}
        aria-invalid={problemsAt(problems, path).length > 0}
        defaultValue={Array.isArray(written) ? written.join(", ") : ""}
        key={Array.isArray(written) ? written.join(",") : ""}
        onBlur={(event) => {
          const values = parseNumbers(event.target.value);
          if (values) edit((tree) => setAt(tree, path, values));
        }}
      />
    </Shell>
  );
}

export function Group({ title, children, actions }: { title: string; children: ReactNode; actions?: ReactNode }) {
  return (
    <fieldset className="group">
      <legend>
        {title}
        {actions}
      </legend>
      <div className="fields">{children}</div>
    </fieldset>
  );
}
