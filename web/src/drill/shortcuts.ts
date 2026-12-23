// The keys of the drill screen and of the replay (docs/PHASE5.md, design 8). Pure.
// Keys are told by their place on the keyboard (`code`), so that they also work while
// the keyboard writes Korean.

export type Action =
  | { type: "toggle" } // start, pause
  | { type: "speed"; index: number } // the n-th speed of the screen
  | { type: "rock" }
  | { type: "camera" }
  | { type: "next" }
  | { type: "present" }
  | { type: "leave" }
  | { type: "help" };

export interface Pressed {
  code: string;
  key: string;
  ctrlKey: boolean;
  metaKey: boolean;
  altKey: boolean;
}

/** Where the key was pressed. */
export interface Place {
  tag: string; // upper case
  type: string; // of an input
  editable: boolean;
}

const NOT_TEXT = new Set(["checkbox", "radio", "range", "button", "submit", "reset"]);

/** A place where keys are text: the keys are not listened to there. */
export function isEntry(place: Place): boolean {
  if (place.editable || place.tag === "TEXTAREA" || place.tag === "SELECT") return true;
  return place.tag === "INPUT" && !NOT_TEXT.has(place.type);
}

/** What a key asks for, if anything. */
export function actionOf(pressed: Pressed, place: Place): Action | null {
  if (pressed.ctrlKey || pressed.metaKey || pressed.altKey) return null;
  if (pressed.code === "Escape") return { type: "leave" }; // leaves from an input field too
  if (isEntry(place)) return null;
  if (pressed.code === "Space") {
    // On a check box or a slider the space bar is theirs.
    return place.tag === "INPUT" ? null : { type: "toggle" };
  }
  const digit = /^(?:Digit|Numpad)([1-5])$/.exec(pressed.code);
  if (digit) return { type: "speed", index: Number(digit[1]) - 1 };
  if (pressed.key === "?") return { type: "help" };
  switch (pressed.code) {
    case "KeyR":
      return { type: "rock" };
    case "KeyC":
      return { type: "camera" };
    case "KeyN":
      return { type: "next" };
    case "KeyF":
      return { type: "present" };
    default:
      return null;
  }
}

/** The one after `now` in a list that goes round. */
export function cycle<T>(list: readonly T[], now: T): T {
  return list[(list.indexOf(now) + 1) % list.length]!;
}

/** The event to put in the caption: the newest one that came after `seen`, if any. */
export function newestAfter<T extends { key: number; kind: string }>(lines: readonly T[], seen: number, kinds: readonly string[]): T | null {
  for (let i = lines.length - 1; i >= 0; i--) {
    const line = lines[i]!;
    if (line.key <= seen) continue;
    if (kinds.includes(line.kind)) return line;
  }
  return null;
}
