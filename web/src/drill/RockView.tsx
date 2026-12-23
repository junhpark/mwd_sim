// Rock view: the switch of the top line and the legend over the 3D picture.

import { useMeta } from "../state/meta";
import { S } from "../strings";
import { ROCK_VIEWS, type RockView } from "./rock";
import type { Rock } from "./useRock";

const T = S.drill;

export function RockSwitch({ view, onChoose }: { view: RockView; onChoose: (view: RockView) => void }) {
  return (
    <span className="console-rock" title={T.rockNote}>
      <span className="console-label">{T.rock}</span>
      <span className="segmented" role="radiogroup" aria-label={T.rock}>
        {ROCK_VIEWS.map((name) => (
          <button
            key={name}
            type="button"
            role="radio"
            aria-checked={view === name}
            className={view === name ? "segment on" : "segment"}
            data-testid={`rock-${name}`}
            onClick={() => onChoose(name)}
          >
            {T.rockViews[name]}
          </button>
        ))}
      </span>
    </span>
  );
}

export function RockLegend({ rock }: { rock: Rock }) {
  const palette = useMeta((state) => state.meta?.tracks.colors);
  if (!rock.unitNames || !palette) return null;
  return (
    <div className="rock-legend" data-testid="rock-legend">
      <strong>{T.rockLegend}</strong>
      {rock.unitNames.map((name, id) => (
        <span key={name} className="rock-key">
          <i style={{ background: palette.categorical[id % palette.categorical.length] }} />
          {name}
        </span>
      ))}
      {rock.hasVoids && (
        <span className="rock-key">
          <i style={{ background: palette.void }} />
          {T.openSpace}
        </span>
      )}
    </div>
  );
}
