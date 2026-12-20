"""Rock properties to model coefficients (docs/PHYSICS.md §9.3, assumed).

The rock field carries properties; the ``kit_v1`` models take coefficients. The
default mapping scales each coefficient with the uniaxial compressive strength and the
bit diameter. A coefficient given directly for a rock unit replaces the mapping, which
is how the single-cause experiments are defined (docs/SCENARIOS.md).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from mwd_sim import units
from mwd_sim.config import RockMapConfig, UnitCoefficients
from mwd_sim.geology.grid import RockSamples


@dataclass(frozen=True)
class RockCoefficients:
    """Coefficients of eqs. M1 and M2 at every rock sample (SI units)."""

    f0_n: np.ndarray  # indentation threshold force
    f_ref_n: np.ndarray  # force scale
    k_cut_pa: np.ndarray  # cutting specific energy scale
    s_break_pa: np.ndarray  # effective breaking resistance (J/m3)
    e_threshold_j: np.ndarray  # blow energy at which breaking starts
    i_abr: np.ndarray  # relative abrasivity


def default_coefficients(
    ucs_pa: np.ndarray, abrasivity: np.ndarray, bit_d_m: float, constants: RockMapConfig
) -> RockCoefficients:
    """Default mapping of §9.3: ``F0 = κ_F·UCS·D²``, ``F_ref = κ_R·UCS·D²``,
    ``k_cut = κ_c·UCS``, ``S_break = κ_S·UCS``, ``E_threshold = κ_E·UCS·D³``."""
    ucs = np.asarray(ucs_pa, dtype=float)
    return RockCoefficients(
        f0_n=constants.kappa_f * ucs * bit_d_m**2,
        f_ref_n=constants.kappa_r * ucs * bit_d_m**2,
        k_cut_pa=constants.kappa_c * ucs,
        s_break_pa=constants.kappa_s * ucs,
        e_threshold_j=constants.kappa_e * ucs * bit_d_m**3,
        i_abr=np.asarray(abrasivity, dtype=float),
    )


def map_coefficients(
    rock: RockSamples,
    bit_d_m: float,
    constants: RockMapConfig,
    unit_coefficients: Sequence[UnitCoefficients] | Mapping[int, UnitCoefficients] = (),
) -> RockCoefficients:
    """Coefficients along a hole: the default mapping, with the values given directly
    for a rock unit (indexed by ``unit_id``) in place of it."""
    base = default_coefficients(rock.ucs_pa, rock.abrasivity, bit_d_m, constants)
    values = {
        "f0_n": base.f0_n.copy(),
        "f_ref_n": base.f_ref_n.copy(),
        "k_cut_pa": base.k_cut_pa.copy(),
        "s_break_pa": base.s_break_pa.copy(),
        "e_threshold_j": base.e_threshold_j.copy(),
    }
    items = (
        unit_coefficients.items()
        if isinstance(unit_coefficients, Mapping)
        else enumerate(unit_coefficients)
    )
    for unit_id, given in items:
        rows = rock.unit_id == unit_id
        if not rows.any():
            continue
        direct = {
            "f0_n": None if given.f0_kn is None else float(units.kn_to_n(given.f0_kn)),
            "f_ref_n": None if given.f_ref_kn is None else float(units.kn_to_n(given.f_ref_kn)),
            "k_cut_pa": None
            if given.k_cut_mpa is None
            else float(units.mpa_to_pa(given.k_cut_mpa)),
            "s_break_pa": None
            if given.s_break_mpa is None
            else float(units.mpa_to_pa(given.s_break_mpa)),
            "e_threshold_j": given.e_threshold_j,
        }
        for name, value in direct.items():
            if value is not None:
                values[name][rows] = value
    return RockCoefficients(i_abr=base.i_abr, **values)
