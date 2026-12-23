// The keys of a cockpit screen: the screen says what its keys do; presentation mode
// and the help are the same on every screen.

import { useEffect, useRef } from "react";

import { usePresent } from "../state/present";
import { type Action, actionOf } from "./shortcuts";

export interface KeyHandlers {
  toggle: () => void;
  speed: (index: number) => void;
  rock: () => void;
  camera: () => void;
  next: () => void;
}

// Full screen follows presentation mode where the browser allows it. Leaving full
// screen takes a moment: the exits that this screen asked for are counted, so that
// they are not taken for the user leaving it by the browser's own key.
let ownExits = 0;

function enterFull(): void {
  try {
    if (!document.fullscreenElement) void document.documentElement.requestFullscreen?.().catch(() => undefined);
  } catch {
    // A browser without full screen: the top band is hidden all the same.
  }
}

/** Enter or leave presentation mode: the top band goes, and the window fills the display
 * where the browser allows it. */
export function present(on: boolean): void {
  usePresent.getState().setPresenting(on);
  if (on) return enterFull();
  try {
    if (document.fullscreenElement && document.exitFullscreen) {
      ownExits += 1;
      void document.exitFullscreen().catch(() => {
        ownExits = Math.max(0, ownExits - 1);
      });
    }
  } catch {
    // Nothing to leave.
  }
}

/** The display left or entered full screen. */
function onFullChange(): void {
  if (document.fullscreenElement) return;
  if (ownExits > 0) {
    ownExits -= 1;
    // Presentation mode was asked for again while full screen was being left.
    if (usePresent.getState().presenting) enterFull();
    return;
  }
  // Left by the browser's own key: presentation mode ends with it.
  if (usePresent.getState().presenting) usePresent.getState().setPresenting(false);
}

export function useShortcuts(handlers: KeyHandlers): void {
  const latest = useRef(handlers);
  latest.current = handlers;
  useEffect(() => {
    const run = (action: Action) => {
      const { presenting, help, setHelp } = usePresent.getState();
      switch (action.type) {
        case "toggle":
          return latest.current.toggle();
        case "speed":
          return latest.current.speed(action.index);
        case "rock":
          return latest.current.rock();
        case "camera":
          return latest.current.camera();
        case "next":
          return latest.current.next();
        case "present":
          return present(!presenting);
        case "leave":
          if (help) return setHelp(false);
          return presenting ? present(false) : undefined;
        case "help":
          return setHelp(!help);
      }
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.repeat) return;
      const target = event.target instanceof HTMLElement ? event.target : null;
      const place = {
        tag: target?.tagName ?? "",
        type: target instanceof HTMLInputElement ? target.type : "",
        editable: target?.isContentEditable ?? false,
      };
      const action = actionOf(event, place);
      if (!action) return;
      if (action.type !== "leave") event.preventDefault();
      // The space bar on a button would also press that button.
      if (action.type === "toggle" && target instanceof HTMLButtonElement) target.blur();
      run(action);
    };
    window.addEventListener("keydown", onKey);
    document.addEventListener("fullscreenchange", onFullChange);
    return () => {
      window.removeEventListener("keydown", onKey);
      document.removeEventListener("fullscreenchange", onFullChange);
      usePresent.getState().setHelp(false);
      if (usePresent.getState().presenting) present(false);
    };
  }, []);
}
