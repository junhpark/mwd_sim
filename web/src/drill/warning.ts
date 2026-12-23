// What lights the warning lamp (docs/PHASE5.md, design 5). The server names the
// states and the events that are warnings; this only looks them up. Pure.

export interface WarningRules {
  warning_states: readonly string[];
  warning_events: readonly string[];
}

/** The reasons for the warning lamp: the state, then the open events, as their codes. */
export function warningsOf(rules: WarningRules, state: string, openEvents: readonly { type: string }[]): string[] {
  const events = openEvents.map((event) => event.type).filter((type) => rules.warning_events.includes(type));
  return [...(rules.warning_states.includes(state) ? [state] : []), ...new Set(events)];
}
