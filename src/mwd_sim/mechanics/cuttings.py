"""Cuttings in the hole and their clearing (docs/PHYSICS.md §6, eqs. C1 to C3, C7, C8).

Float functions without state. ``m_cut`` is the mass of cuttings left in the hole (kg).
The wear of the bit (eqs. C4 to C6) is integrated in ``engine/step.py`` with the power
at the bit.
"""

from __future__ import annotations

from math import exp


def generation_kg_s(density_kg_m3: float, area_m2: float, rate_m_s: float) -> float:
    """Inflow of eq. C1: rock broken per second (no collapse of the wall)."""
    return density_kg_m3 * area_m2 * rate_m_s


def outflow_kg_s(m_cut_kg: float, tau_clear_s: float, capacity_kg_s: float) -> float:
    """Eq. C2: what the return flow carries out, limited by its capacity."""
    return min(m_cut_kg / tau_clear_s, capacity_kg_s)


def clearing_efficiency(m_cut_kg: float, m_ref_kg: float) -> float:
    """Eq. C3."""
    return 1.0 / (1.0 + m_cut_kg / m_ref_kg)


def capacity_kg_s(
    capacity_ref_kg_s: float, u_return_m_s: float, u_ref_m_s: float, factor: float = 1.0
) -> float:
    """Eq. C7: clearing capacity at a return velocity; ``factor`` is the injected
    multiplier. Without a return flow nothing is carried out."""
    if u_return_m_s <= 0.0 or u_ref_m_s <= 0.0:
        return 0.0
    return capacity_ref_kg_s * (u_return_m_s / u_ref_m_s) * factor


def debris_torque_nm(torque_ref_nm: float, m_cut_kg: float, m_ref_kg: float) -> float:
    """Eq. C8: torque that the cuttings left in the hole add at the bit."""
    return torque_ref_nm * m_cut_kg / m_ref_kg


def decay_factor(dt_s: float, tau_clear_s: float) -> float:
    """``exp(−Δt/τ_clear)`` of the integration rule."""
    return exp(-dt_s / tau_clear_s)


def residue_step(
    m_cut_kg: float,
    inflow_kg_s: float,
    tau_clear_s: float,
    capacity_kg_s: float,
    dt_s: float,
    decay: float | None = None,
) -> tuple[float, float]:
    """One step of eqs. C1 and C2 with the rule of docs/PHYSICS.md §6.

    Below the capacity the residue follows the exact solution for a constant inflow,
    ``M' = M·exp(−Δt/τ) + ṁ_in·τ·(1 − exp(−Δt/τ))``. If that would carry out more than
    ``capacity·Δt``, the outflow is the capacity: ``M' = M + (ṁ_in − capacity)·Δt``.
    The residue does not go below zero. Returns the new residue and the mass carried
    out in the step.
    """
    if decay is None:
        decay = decay_factor(dt_s, tau_clear_s)
    share = 1.0 - decay
    steady = inflow_kg_s * tau_clear_s
    out = (m_cut_kg - steady) * share + inflow_kg_s * dt_s  # ∫ M/τ dt of the exact solution
    limit = capacity_kg_s * dt_s
    if out > limit:
        out = limit
        m_new = m_cut_kg + inflow_kg_s * dt_s - out
    else:
        m_new = m_cut_kg * decay + steady * share
    if m_new < 0.0:
        out += m_new
        m_new = 0.0
    return m_new, out
