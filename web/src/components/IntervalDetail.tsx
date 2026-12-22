// The detail of one depth interval: every value with its kind, the configuration,
// tool and calibration that applied, the quality bits by name and why a value is blank.

import type { Channel, Meta, Schemas } from "../api/client";
import { formatNumber } from "../format";
import { S } from "../strings";

type Detail = Schemas["IntervalDetail"];

// "Units" of the channel dictionary that only name a data type.
const PLAIN_UNITS = new Set(["int", "str", "float", "bool", ""]);

function shown(value: unknown, channel?: Channel): string {
  if (value == null) return S.common.none;
  if (typeof value === "boolean") return value ? S.common.yes : S.common.no;
  if (typeof value === "number") {
    const converted = channel ? value * channel.factor + channel.offset : value;
    return formatNumber(converted, 5);
  }
  return String(value);
}

export function IntervalDetail({
  detail,
  meta,
  channels,
}: {
  detail: Detail | null;
  meta: Meta;
  channels: Map<string, Channel>;
}) {
  const d = S.detail;
  if (!detail) {
    return (
      <div className="detail detail-empty" data-testid="detail">
        <h2>{d.title}</h2>
        <p className="muted">{d.hint}</p>
      </div>
    );
  }
  const setup: [string, unknown][] = [];
  const source = { ...(detail.config ?? {}), ...(detail.tool_run ?? {}) } as Record<string, unknown>;
  source.config_id = detail.config_id;
  source.run_id = detail.run_id;
  source.calib_wob = detail.calibration.wob;
  source.calib_torque = detail.calibration.torque;
  for (const key of Object.keys(d.setupRows)) {
    if (key in source) setup.push([d.setupRows[key]!, source[key]]);
  }
  const bits = new Map(meta.quality_bits.map((bit) => [bit.bit, bit]));
  const half = Math.ceil(detail.values.length / 2);
  return (
    <div className="detail" data-testid="detail">
      <div className="detail-head">
        <h2>{d.title}</h2>
        <span className="detail-where" data-testid="detail-where">
          {detail.hole_id} · {formatNumber(detail.from_md_m, 5)}–{formatNumber(detail.to_md_m, 5)} m
        </span>
        {detail.state_main && <span className="badge">{detail.state_main}</span>}
        <span className="muted small">{d.pass(detail.pass_id)}</span>
        <span className="muted small">
          {d.newLength} {formatNumber(detail.new_length_m, 4)} m
        </span>
      </div>
      <div className="detail-body">
        <section className="detail-values">
          <h3>{d.values}</h3>
          <div className="detail-columns" data-testid="detail-values">
            {[detail.values.slice(0, half), detail.values.slice(half)].map((part, index) => (
              <table className="mini" key={index}>
                <tbody>
                  {part.map((item) => {
                    const channel = channels.get(item.name);
                    const unit = channel?.display_unit ?? item.unit;
                    return (
                      <tr key={item.name} data-channel={item.name}>
                        <td>
                          {channel?.meaning || item.name}
                          <span className="muted mono"> {item.name}</span>
                        </td>
                        <td className="num">
                          {item.value == null ? (
                            <span className="muted" title={item.blank_reason ?? ""}>
                              {d.blankReasons[item.blank_reason ?? ""] ?? S.common.none}
                            </span>
                          ) : (
                            <>
                              {shown(item.value, channel)}
                              {!PLAIN_UNITS.has(unit) && <span className="muted"> {unit}</span>}
                            </>
                          )}
                        </td>
                        <td>
                          <span className={`kind kind-${item.kind}`}>
                            {d.kinds[item.kind] ?? item.kind}
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            ))}
          </div>
        </section>
        <section>
          <h3>{d.setup}</h3>
          <table className="mini" data-testid="detail-setup">
            <tbody>
              {setup.map(([label, value]) => (
                <tr key={label}>
                  <td className="muted">{label}</td>
                  <td>{shown(value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
        <section>
          <h3>{d.quality}</h3>
          {detail.quality.bits.length === 0 ? (
            <p className="muted small">{d.noQuality}</p>
          ) : (
            <table className="mini" data-testid="detail-quality">
              <tbody>
                {detail.quality.bits.map((bit) => (
                  <tr key={bit.bit}>
                    <td>
                      {bits.get(bit.bit)?.meaning ?? bit.name}
                      <span className="muted mono"> {bit.name}</span>
                    </td>
                    <td className="num" title={d.fraction}>
                      {bit.fraction == null ? "" : `${formatNumber(bit.fraction * 100, 3)} %`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {detail.truth && (
            <>
              <h3 className="detail-truth-title">{d.truth}</h3>
              <table className="mini" data-testid="detail-truth">
                <tbody>
                  {Object.entries(detail.truth).map(([name, value]) => {
                    const channel = channels.get(name);
                    return (
                      <tr key={name}>
                        <td className="mono">{name}</td>
                        <td className="num">
                          {shown(value, channel)}{" "}
                          {channel && value != null && (
                            <span className="muted">{channel.display_unit}</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
