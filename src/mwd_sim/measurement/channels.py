"""Channel dictionary and the mapping between physical quantities and channels.

- Physical quantity -> measured channel: the inverse of eqs. A1 to A3 and H1 with the
  *actual* mechanism (what the sensors of the real rig would see).
- Measured channel -> derived channel (``wob_N``, ``torque_bit_Nm``, ``se_MPa``): the
  forward equations with the *nominal* mechanism (what the site knows). Without
  calibration the derived channels stay blank (docs/DATA_CONTRACT.md §1, §5).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike

from mwd_sim import units
from mwd_sim.data import load_table
from mwd_sim.equipment.rig_config import FeedMechanism, Mechanism, RigConfig, RotationDrive
from mwd_sim.interaction.energy import se_bin_pa
from mwd_sim.mechanics import axial, impact


@dataclass(frozen=True)
class ChannelDef:
    name: str
    unit: str  # unit or type of data/channels.csv
    origin: str


CHANNELS: dict[str, ChannelDef] = {
    row["field"]: ChannelDef(row["field"], row["unit_or_type"], row["origin"])
    for row in load_table("channels")
}
SENSOR_CHANNELS: tuple[str, ...] = tuple(
    name for name, c in CHANNELS.items() if c.origin == "sensor" and name not in ("t_s", "md_m")
)
# Channels that the simulator can produce, in the order in which the sensor model draws
# their noise. The first five keep the order of the Phase 1 channels of each method.
MEASURED_ORDER: tuple[str, ...] = (
    "rop_m_s",
    "p_perc",
    "p_feed_A",
    "rpm",
    "p_rot_in",
    "p_damp",
    "air_p",
    "freq_hz",
    "p_feed_B",
    "p_rot_out",
    "air_q_ref",
    "water_p",
    "water_q",
)
DERIVED_CHANNELS: tuple[str, ...] = ("wob_N", "torque_bit_Nm", "se_MPa")
WORK_COLUMNS: tuple[str, ...] = ("work_axial_J", "work_rot_J", "work_impact_J")

# Stored unit -> (field unit, factor, offset): field = stored * factor + offset.
FIELD_UNITS: dict[str, tuple[str, float, float]] = {
    "Pa_g": ("bar", 1.0 / units.PA_PER_BAR, 0.0),
    "Pa_abs": ("bar abs", 1.0 / units.PA_PER_BAR, 0.0),
    "m/s": ("m/min", units.S_PER_MIN, 0.0),
    "N": ("kN", 1.0 / units.N_PER_KN, 0.0),
    "Nm": ("kN·m", 1.0e-3, 0.0),
    "m3/s": ("L/min", 1.0 / units.M3_S_PER_L_MIN, 0.0),
}


def field_unit(name: str) -> tuple[str, float, float]:
    """Field unit, factor and offset for showing a channel (stored * factor + offset)."""
    unit = CHANNELS[name].unit if name in CHANNELS else ""
    return FIELD_UNITS.get(unit, (unit, 1.0, 0.0))


# ------------------------------------------------- physical quantity -> channel


def feed_pressures_pa(
    wob_n: ArrayLike, feed: FeedMechanism, drag_n: float, m_eff_kg: ArrayLike, theta_deg: float
) -> tuple[np.ndarray, np.ndarray]:
    """``p_feed_A`` and ``p_feed_B`` for a bit force (inverse of eqs. A1 to A3).

    The return pressure is a set value (docs/PHYSICS.md §2); the supply pressure
    follows from the force balance and is not below zero.
    """
    f_feed = axial.feed_force_for_bit_n(wob_n, m_eff_kg, theta_deg, drag_n, feed.includes_weight)
    f_cyl = axial.cylinder_force_for_feed_n(f_feed, feed.ratio, feed.efficiency, feed.loss_n)
    p_a = axial.supply_pressure_pa(f_cyl, feed.return_pressure_pa, feed.area_a_m2, feed.area_b_m2)
    return p_a, np.full(p_a.shape, feed.return_pressure_pa)


def rotation_pressures_pa(
    torque_nm: ArrayLike, drive: RotationDrive
) -> tuple[np.ndarray, np.ndarray]:
    """``p_rot_in`` and ``p_rot_out`` for a head torque (inverse of eq. H1).

    The quasi-static engine has no wall, idle or acceleration torque: the head torque
    equals the bit torque.
    """
    torque = np.asarray(torque_nm, dtype=float)
    p_out = np.full(torque.shape, drive.return_pressure_pa)
    return p_out + torque / drive.torque_per_pa, p_out


# ------------------------------------------------- measured channel -> derived


def string_mass_kg(mech: Mechanism, rod_count: ArrayLike, md_m: ArrayLike) -> np.ndarray:
    """Mass below the force boundary for a rod count (``m_eff`` of eq. A3)."""
    s = mech.string
    length = axial.string_length_m(rod_count, s.first_rod_length_m, s.rod_length_m, md_m)
    return axial.effective_mass_kg(length, s.rod_mass_kg_per_m, s.bit_mass_kg, s.hammer_mass_kg)


def derive_wob_n(
    p_feed_a_pa: ArrayLike,
    p_feed_b_pa: ArrayLike,
    mech: Mechanism,
    theta_deg: float,
    rod_count: ArrayLike,
    md_m: ArrayLike,
) -> np.ndarray:
    """``wob_N`` from the feed pressures (eqs. A1 to A4) with the given mechanism."""
    feed = mech.feed
    f_cyl = axial.cylinder_force_n(p_feed_a_pa, p_feed_b_pa, feed.area_a_m2, feed.area_b_m2)
    f_feed = axial.feed_force_n(f_cyl, feed.ratio, feed.efficiency, feed.loss_n)
    mass = string_mass_kg(mech, rod_count, md_m)
    return axial.wob_n(
        axial.bit_force_n(f_feed, mass, theta_deg, mech.string.drag_n, 0.0, feed.includes_weight)
    )


def derive_torque_nm(
    p_rot_in_pa: ArrayLike, p_rot_out_pa: ArrayLike, drive: RotationDrive
) -> np.ndarray:
    """``torque_bit_Nm`` from the rotation pressures (eq. H1)."""
    delta = np.asarray(p_rot_in_pa, dtype=float) - np.asarray(p_rot_out_pa, dtype=float)
    return delta * drive.torque_per_pa


def derived_columns(
    rig: RigConfig,
    measured: dict[str, np.ndarray],
    theta_deg: float,
    rod_count: np.ndarray,
    md_m: np.ndarray,
    new_length_m: np.ndarray,
) -> dict[str, np.ndarray]:
    """Derived channels, interval works, new volume and specific energy of a depth log.

    Everything is computed from the measured interval values with the nominal
    mechanism. A quantity whose inputs are missing, or whose calibration the
    configuration does not have, is NaN. Interval works are products of interval
    means: the log has no finer resolution (docs/PHYSICS.md §7).
    """
    n = len(new_length_m)
    nan = np.full(n, np.nan)
    nominal = rig.nominal
    wob = nan
    if rig.logger.calib_wob and {"p_feed_A", "p_feed_B"} <= measured.keys():
        wob = derive_wob_n(
            measured["p_feed_A"], measured["p_feed_B"], nominal, theta_deg, rod_count, md_m
        )
    torque = nan
    if rig.logger.calib_torque and {"p_rot_in", "p_rot_out"} <= measured.keys():
        torque = derive_torque_nm(measured["p_rot_in"], measured["p_rot_out"], nominal.rotation)

    rop = measured["rop_m_s"]
    with np.errstate(divide="ignore", invalid="ignore"):
        time_s = np.where(rop > 0, new_length_m / rop, np.nan)
    work_axial = wob * new_length_m
    work_rot = nan
    if "rpm" in measured:
        work_rot = torque * units.rpm_to_rad_s(measured["rpm"]) * time_s
    work_impact = hammer_work_j(rig, measured, time_s)
    volume = rig.bit_area_m2 * new_length_m

    # A negative work (for example from a spiked return pressure) is not a valid input:
    # the specific energy stays blank rather than showing a negative or a small value.
    parts = [work_axial, work_rot] + ([work_impact] if rig.method == "TH" else [])
    valid = np.all([part >= 0 for part in parts], axis=0)
    se_pa = np.where(valid, se_bin_pa(sum(parts), volume), np.nan)  # eq. S4
    return {
        "wob_N": wob,
        "torque_bit_Nm": torque,
        "work_axial_J": work_axial,
        "work_rot_J": work_rot,
        "work_impact_J": work_impact,
        "volume_new_m3": volume,
        "se_MPa": units.pa_to_mpa(se_pa),
    }


def hammer_work_j(
    rig: RigConfig, measured: dict[str, np.ndarray], time_s: np.ndarray
) -> np.ndarray:
    """Impact work of an interval at the hammer (eq. W1 over the valid time).

    A top hammer with a nominal rated point: blow energy from the measured percussion
    pressure (eq. W5), blow frequency from the frequency channel if installed, else
    from the pressure. This is the output of the hammer, not what the bit absorbs.
    NaN where it cannot be derived; a DTH hammer has no published performance.
    """
    spec = rig.nominal.impact
    if rig.method != "TH" or spec is None or "p_perc" not in measured:
        return np.full(len(time_s), np.nan)
    pressure = measured["p_perc"]
    energy = impact.blow_energy_j(pressure, spec.energy_rated_j, spec.pressure_rated_pa)
    freq = (
        measured["freq_hz"]
        if "freq_hz" in measured
        else impact.blow_freq_hz(pressure, spec.freq_rated_hz, spec.pressure_rated_pa)
    )
    return impact.impact_power_w(energy, freq) * time_s
