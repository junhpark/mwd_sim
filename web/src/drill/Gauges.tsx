// The gauges of the console (docs/PHASE5.md, design 5): one SVG needle gauge for
// every gauge that the server describes, with the number and the unit under the needle.

import type { Value } from "../manual/live";
import { S } from "../strings";
import { angleOf, arcPath, bandOf, decimalsOf, type GaugeInfo, pointAt, shownValue, SWEEP_DEG } from "./gauge";

const T = S.drill;
const CX = 60;
const CY = 54;
const R = 44;

function Gauge({ gauge, stored }: { gauge: GaugeInfo; stored: Value | undefined }) {
  const value = shownValue(gauge, stored);
  const decimals = decimalsOf(gauge.max);
  const angle = value == null ? null : angleOf(value, gauge.min, gauge.max);
  const [nx, ny] = angle == null ? [CX, CY] : pointAt(CX, CY, R - 7, angle);
  const [lx, ly] = pointAt(CX, CY, R + 1, -SWEEP_DEG);
  const [hx, hy] = pointAt(CX, CY, R + 1, SWEEP_DEG);
  const name = T.gauges[gauge.channel] ?? gauge.label;
  return (
    <figure
      className="gauge-dial"
      data-testid={`gauge-${gauge.channel}`}
      data-value={value == null ? "" : value.toFixed(decimals + 1)}
      data-band={value == null ? "" : bandOf(gauge, value)}
      data-kind={gauge.kind}
    >
      <figcaption>
        {name}
        {gauge.kind === "derived" && (
          <span className="gauge-tag" title={T.derivedNote}>
            {T.derived}
          </span>
        )}
      </figcaption>
      <svg viewBox="0 0 120 92" role="img" aria-label={`${name} ${value == null ? S.viewer.blank : value.toFixed(decimals)} ${gauge.unit}`}>
        <path className="dial-track" d={arcPath(CX, CY, R, -SWEEP_DEG, SWEEP_DEG)} />
        {gauge.bands.map((band) => (
          <path
            key={band.kind}
            className={`dial-band dial-${band.kind}`}
            d={arcPath(CX, CY, R, angleOf(band.low, gauge.min, gauge.max), angleOf(band.high, gauge.min, gauge.max))}
          />
        ))}
        <text className="dial-end" x={lx - 2} y={ly + 11} textAnchor="middle">
          {gauge.min}
        </text>
        <text className="dial-end" x={hx + 2} y={hy + 11} textAnchor="middle">
          {gauge.max}
        </text>
        {angle != null && <line className="dial-needle" x1={CX} y1={CY} x2={nx} y2={ny} />}
        <circle className="dial-hub" cx={CX} cy={CY} r="3.5" />
      </svg>
      {/* The number is a box of a fixed width, so that nothing moves when its digits change. */}
      <div className="dial-number">
        <span className="dial-value" data-testid={`value-${gauge.channel}`}>
          {value == null ? S.viewer.blank : value.toFixed(decimals)}
        </span>
        <span className="dial-unit">{gauge.unit}</span>
      </div>
    </figure>
  );
}

export function Gauges({ gauges, latest }: { gauges: GaugeInfo[]; latest: Record<string, Value> }) {
  return (
    <div className="gauge-row" data-testid="gauges">
      {gauges.map((gauge) => (
        <Gauge key={gauge.channel} gauge={gauge} stored={latest[gauge.channel]} />
      ))}
    </div>
  );
}
