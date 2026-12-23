import { describe, expect, it } from "vitest";

import { S } from "./strings";

// Words of the code and the documents (docs/PHASE5.md, design 7). The site screen
// and the drill screen say them in the language of the site instead.
const INNER = [
  "시나리오",
  "프리셋",
  "실행",
  "수동 조작",
  "전략 비교",
  "준정적",
  "시간 영역",
  "정답",
  "측정 자료",
  "표본",
  "품질 비트",
  "설정판",
  "엔진",
  "YAML",
  "시드",
];

/** Every text below a node of the strings; functions are called with sample values. */
function texts(node: unknown): string[] {
  if (typeof node === "string") return [node];
  if (typeof node === "function") {
    const made = (node as (...args: unknown[]) => unknown)(1, 2, "x");
    return typeof made === "string" ? [made] : [];
  }
  if (Array.isArray(node)) return node.flatMap(texts);
  if (node && typeof node === "object") return Object.values(node).flatMap(texts);
  return [];
}

describe("the words of the screens", () => {
  it.each(["sites", "drill", "help", "nav", "events"] as const)(
    "%s speaks the language of the site",
    (section) => {
      const found = texts(S[section]).filter((text) => INNER.some((word) => text.includes(word)));
      // The old screen of manual control stays in the menu until the drill screen has taken it over.
      expect(found.filter((text) => text !== S.nav.manual)).toEqual([]);
    },
  );

  it("the names of the analysis screens are those of the table of terms", () => {
    expect([S.nav.runs, S.nav.scenario, S.nav.compare]).toEqual(["천공 기록", "현장 설정", "운전 방법 비교"]);
    expect(S.runs.engine).toEqual({ quasi_static: "빠른 계산", time_domain: "실시간 계산" });
    expect(S.runs.kind.manual).toBe("직접 운전");
    expect(S.detail.quality).toBe("자료 품질 표시");
    expect(S.detail.setupRows.config_id).toBe("장비 설정");
    expect(S.viewer.truth).toBe("실제 암반");
  });

  it("every state of the rig has a name for the lamp", () => {
    const states = "POSITION APPROACH COLLAR DRILL LIMIT ANTI_JAM ROD_CHANGE REENTRY REAM FLUSH_ONLY STOP FAULT END";
    expect(Object.keys(S.drill.states).sort()).toEqual(states.split(" ").sort());
  });
});
