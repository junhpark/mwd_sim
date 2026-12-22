"""Tracks and colours of the log plots, defined once: ``io/plots.py`` draws the check
plots with them and the web UI gets them through the API (docs/PHASE4.md, design 4).

Commands are dashed, measured values are in the series colour, truth values are in ink.
"""

from __future__ import annotations

from typing import Any

# Ink and chrome.
INK = "#191919"
INK_SECONDARY = "#666666"
GRID = "#e7e7e7"
AXIS = "#c2c2c2"
SURFACE = "#ffffff"
SERIES = "#257de0"
SERIES_2 = "#f47230"  # second categorical slot: the trusted bottom on the depth track
VOID_FILL = "#c2c2c2"
# One-hue sequential ramp, light to dark.
SEQUENTIAL_STOPS: tuple[str, ...] = (
    "#cce3fd",
    "#9dc8f7",
    "#6aabf1",
    "#338ced",
    "#2370cd",
    "#1757ac",
    "#0e3d7e",
)
# Categorical slots in their fixed order: rock units by unit_id, series of a
# comparison by their place. A ninth is not generated; the slots repeat with the name
# written beside the mark.
CATEGORICAL: tuple[str, ...] = (
    "#257de0",
    "#f47230",
    "#00b894",
    "#f2a600",
    "#ee7fac",
    "#008a17",
    "#6a4ce2",
    "#ec4647",
)
# Fills of the state band: drilling, other states that make new depth, the rest.
# The name is written on every segment, so the fill only groups the states.
STATE_DRILL = "#9dc8f7"
STATE_NEW_DEPTH = "#cce3fd"
STATE_OTHER = "#e7e7e7"
NEW_DEPTH_STATES = ("COLLAR", "LIMIT", "REAM")

# Tracks of a time log, in order: channel, label, command column, truth column.
TIME_TRACKS: tuple[tuple[str, str, str | None, str | None], ...] = (
    ("p_feed_A", "Feed pressure", "feed_cmd", None),
    ("rpm", "Rotation speed", "rpm_cmd", None),
    ("p_rot_in", "Rotation pressure", None, None),
    ("p_perc", "Percussion pressure", None, None),
    ("air_p", "Air pressure", None, None),
    ("rop_m_s", "Penetration rate", None, "rop_true_m_s"),
)

# Tracks of a hole log, in order: channel, label, truth column drawn on top of it.
TRACKS: tuple[tuple[str, str, str | None], ...] = (
    ("rop_m_s", "Penetration rate", "rop_true_m_s"),
    ("p_perc", "Percussion pressure", None),
    ("p_feed_A", "Feed pressure", None),
    ("p_rot_in", "Rotation pressure", None),
    ("rpm", "Rotation speed", None),
    ("p_damp", "Damping pressure", None),
    ("air_p", "Air pressure", None),
    ("freq_hz", "Blow frequency", None),
    ("wob_N", "Bit force", "wob_true_N"),
    ("torque_bit_Nm", "Bit torque", "torque_bit_true_Nm"),
)

# Command column drawn with a channel wherever the table has it (the time log).
COMMANDS: dict[str, str] = {
    channel: command for channel, _, command, _ in TIME_TRACKS if command is not None
}


def state_fill(state: str) -> str:
    """Fill of a state on the state band."""
    if state == "DRILL":
        return STATE_DRILL
    return STATE_NEW_DEPTH if state in NEW_DEPTH_STATES else STATE_OTHER


def track_table() -> dict[str, Any]:
    """Tracks and colours for the UI: the same lists that the check plots use."""
    return {
        "depth": [
            {
                "channel": channel,
                "label": label,
                "command": COMMANDS.get(channel),
                "truth": truth,
            }
            for channel, label, truth in TRACKS
        ],
        "time": [
            {"channel": channel, "label": label, "command": command, "truth": truth}
            for channel, label, command, truth in TIME_TRACKS
        ],
        "colors": {
            "measured": SERIES,
            "truth": INK,
            "command": INK,
            "bottom": SERIES_2,
            "ink": INK,
            "ink_secondary": INK_SECONDARY,
            "grid": GRID,
            "axis": AXIS,
            "surface": SURFACE,
            "void": VOID_FILL,
            "sequential": list(SEQUENTIAL_STOPS),
            "categorical": list(CATEGORICAL),
            "state_drill": STATE_DRILL,
            "state_new_depth": STATE_NEW_DEPTH,
            "state_other": STATE_OTHER,
        },
        "new_depth_states": list(NEW_DEPTH_STATES),
    }
