// A "?" beside a term: one or two sentences that say what it is (docs/PHASE5.md, design 7).

import { useEffect, useId, useRef, useState } from "react";

import { S } from "../strings";

export function Help({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const root = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (event: Event) => {
      if (event instanceof KeyboardEvent ? event.key === "Escape" : !root.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("pointerdown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("pointerdown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  return (
    <span className="help" ref={root}>
      <button
        type="button"
        className="help-mark"
        aria-label={S.help.label}
        aria-expanded={open}
        aria-controls={id}
        onClick={(event) => {
          event.stopPropagation();
          setOpen((now) => !now);
        }}
      >
        ?
      </button>
      {open && (
        <span className="help-text" id={id} role="note">
          {text}
        </span>
      )}
    </span>
  );
}
