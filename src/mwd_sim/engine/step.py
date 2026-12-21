"""One step of the time-domain engine (docs/PHASE3.md, design 3).

The functions here take floats and lists of floats only: no numpy, no objects, no
randomness. ``HoleRun`` (``engine/time_domain.py``) owns the state and calls
:func:`step` once per internal step.

Order inside a step (docs/ARCHITECTURE.md §5): drive force -> impact and its way to
the bit (eqs. W5, W2) -> contact force together with the advance of the hole bottom
(eq. A6) -> speed limit of the feed -> bit torque (eqs. M1, M3) -> wear (eqs. C4, C6).
"""

from __future__ import annotations

from math import exp, pi, sqrt

from mwd_sim.interaction.kernel import PERCUSSIVE, ROTARY, rate_m_s

TWO_PI = 2.0 * pi

# State vector.
S_X, S_V, S_H, S_WEAR, S_FORCE = range(5)
N_STATE = 5

# Inputs of a step that the run sets: drive outputs, limits and string values.
(
    U_P_FEED,  # feed supply pressure (Pa, gauge)
    U_OMEGA,  # head rotation speed (rad/s)
    U_P_PERC,  # percussion pressure, or the pressure difference over a DTH hammer (Pa)
    U_V_CAP,  # speed limit of the feed while the bit is on the bottom (m/s)
    U_V_FREE,  # speed limit while the bit is off the bottom (m/s)
    U_M_EFF,  # mass hanging below the force boundary (kg)
    U_ETA_TRANSFER,  # share of the blow energy that reaches the bit (eq. W2)
    U_H_STOP,  # the bottom cannot pass this depth in this step (opening or end of the plan)
    U_ETA_CLEAR,  # clearing efficiency (eq. C3)
    U_T_EXTRA,  # torque added at the bit: debris (eq. C8) or wall contact (eq. M3)
) = range(10)
N_INPUT = 10

# Rock and tool at the hole bottom.
(
    R_F0,
    R_F_REF,
    R_K_CUT,
    R_S_BREAK,
    R_E_THRESHOLD,
    R_ABRASIVITY,
    R_FRACTURE,  # rate multiplier in fractured rock
    R_EFFICIENCY,  # injected tool efficiency multiplier
) = range(8)
N_ROCK = 8

# Constants of a hole.
(
    C_DT,
    C_MASS,  # m_move
    C_STIFFNESS,  # k
    C_DAMPING,  # c
    C_AREA,
    C_BIT_D,
    C_GRAVITY,  # g·cosθ, or 0 if the feed force already contains the string weight
    C_DRAG,
    C_AREA_A,
    C_AREA_B,
    C_RATIO_EFF,  # r_F·η_F
    C_LOSS,
    C_P_RETURN,
    C_KIND,
    C_D0,
    C_EXP_A,
    C_SAT_B,
    C_MU,  # μ_roll or μ_perc
    C_E_RATED,
    C_F_RATED,
    C_P_RATED,
    C_ETA_MAX,
    C_F_CONTACT_REF,
    C_S_OPT,  # 0 switches the indexing factor off
    C_SIGMA_S,
    C_WEAR_RATE,  # k_w / E_ref, 0 without wear
    C_K_ETA,
) = range(27)
N_CONST = 27

# Outputs of a step.
(
    O_FORCE,  # contact force = bit force (N)
    O_RATE,  # advance of the hole bottom (m/s)
    O_TORQUE,  # bit torque (Nm)
    O_E_ABS,  # blow energy absorbed at the bit (J)
    O_ETA_CONTACT,
    O_FREQ,  # blow frequency (Hz)
    O_P_FEED,  # feed supply pressure that the cylinder really held (Pa)
    O_CAPPED,  # 1 if the feed ran at its speed limit
    O_POWER,  # power that reached the bit (W): axial, rotary and impact
    O_ETA_WEAR,
) = range(10)
N_OUTPUT = 10

_ROOT_TOL = 1.0e-12
_ROOT_STEPS = 80


def solve_force(
    kind: int,
    c1: float,
    c2: float,
    c3: float,
    c4: float,
    gain: float,
    lhs: float,
    k_rate: float,
    rhs: float,
    guess: float,
) -> float:
    """Root ``F >= 0`` of ``lhs·F + k_rate·rate(F) = rhs`` (eq. A6).

    The left side rises with ``F``, so the root is bracketed by 0 and ``rhs / lhs``.
    The bracket is narrowed by the secant through its ends, with the Illinois rule
    against a stuck end; ``mechanics.axial.bisect_force_n`` finds the same root by
    plain bisection and the tests compare the two. ``guess`` (the force of the last
    step) only speeds the search up.
    """
    if rhs <= 0.0:
        return 0.0
    low_value = k_rate * rate_m_s(kind, 0.0, c1, c2, c3, c4, gain) - rhs
    if low_value >= 0.0:
        return 0.0
    low = 0.0
    high = rhs / lhs
    high_value = k_rate * rate_m_s(kind, high, c1, c2, c3, c4, gain)
    if high_value <= 0.0:
        return high
    if low < guess < high:
        value = lhs * guess + k_rate * rate_m_s(kind, guess, c1, c2, c3, c4, gain) - rhs
        if value < 0.0:
            low, low_value = guess, value
        elif value > 0.0:
            high, high_value = guess, value
        else:
            return guess
    tolerance = _ROOT_TOL * rhs
    side = 0
    force = high
    for _ in range(_ROOT_STEPS):
        force = high - high_value * (high - low) / (high_value - low_value)
        value = lhs * force + k_rate * rate_m_s(kind, force, c1, c2, c3, c4, gain) - rhs
        if value < 0.0:
            low, low_value = force, value
            if side == -1:
                high_value *= 0.5
            side = -1
        elif value > 0.0:
            high, high_value = force, value
            if side == 1:
                low_value *= 0.5
            side = 1
        else:
            break
        if -tolerance < value < tolerance or high - low <= _ROOT_TOL * high:
            break
    return force


def step(s: list[float], u: list[float], r: list[float], c: list[float], o: list[float]) -> None:
    """Advance the axial state by one step and write the outputs.

    ``s`` state (changed in place), ``u`` inputs, ``r`` rock and tool at the bottom,
    ``c`` constants of the hole, ``o`` outputs (written). The index names are the
    ``S_``, ``U_``, ``R_``, ``C_`` and ``O_`` constants of this module.
    """
    x, v, h, wear, force_last = s
    p_feed, omega, p_perc, v_cap, v_free, m_eff, eta_transfer, h_stop, eta_clear, t_extra = u
    f0, f_ref, k_cut, s_break, e_threshold, abrasivity, fracture, efficiency = r
    (
        dt,
        mass,
        stiffness,
        damping,
        area,
        bit_d,
        gravity,
        drag,
        area_a,
        area_b,
        ratio_eff,
        loss,
        p_return,
        kind,
        d0,
        exp_a,
        sat_b,
        mu,
        e_rated,
        f_rated,
        p_rated,
        eta_max,
        f_contact_ref,
        s_opt,
        sigma_s,
        wear_rate,
        k_eta,
    ) = c

    # Drive force (eqs. A1 to A3 without the contact and acceleration terms).
    f_drive = ratio_eff * (p_feed * area_a - p_return * area_b) - loss + m_eff * gravity - drag
    eta_wear = exp(-k_eta * wear) * efficiency
    eta = eta_wear * eta_clear

    # Rate as a function of the bit force, folded into five numbers.
    freq = 0.0
    e_in = 0.0
    if kind == ROTARY:
        c1, c2, c3, c4 = f0, f_ref, exp_a, sat_b
        gain = omega / TWO_PI * d0 * eta * fracture
    else:
        if p_perc > 0.0:
            ratio = p_perc / p_rated
            freq = f_rated * sqrt(ratio)  # eq. W5 / D8
            e_in = e_rated * ratio * eta_transfer  # eqs. W5, W2
        if freq > 0.0 and omega > 0.0:
            if s_opt > 0.0:
                travel = pi * bit_d * omega / TWO_PI / freq  # eq. W4
                g_index = exp(-((travel - s_opt) ** 2) / (2.0 * sigma_s * sigma_s))
            else:
                g_index = 1.0
        else:
            g_index = 0.0  # without rotation the bit strikes the same indentations
        c1, c2, c3, c4 = eta_max, f_contact_ref, e_in, e_threshold
        gain = freq * g_index * eta * fracture / (s_break * area)

    # Contact force and advance of the bottom, solved together (eq. A6).
    overlap = x - h
    capped = 0.0
    f_held = 0.0
    p_feed_held = p_feed
    if overlap <= 0.0:
        force = 0.0
        rate = 0.0
        v_new = v + dt * f_drive / mass
        if v_new > v_free:
            v_new = v_free
            capped = 1.0
            f_held = mass * (v_new - v) / dt
    else:
        k_step = stiffness * dt + damping
        v_drive = v + dt * f_drive / mass
        rhs = stiffness * overlap + k_step * v_drive
        force = solve_force(
            kind, c1, c2, c3, c4, gain, 1.0 + k_step * dt / mass, k_step, rhs, force_last
        )
        v_new = v_drive - dt * force / mass
        if v_new > v_cap:
            v_new = v_cap
            capped = 1.0
            rhs = stiffness * overlap + k_step * v_cap
            force = solve_force(kind, c1, c2, c3, c4, gain, 1.0, k_step, rhs, force)
            f_held = force + mass * (v_new - v) / dt
        if force > 0.0:
            rate = rate_m_s(kind, force, c1, c2, c3, c4, gain)
        elif rhs > 0.0:
            # The rock gives way without force (a model without a force threshold):
            # the bottom moves as fast as the bit follows.
            rate = rhs / k_step
            limit = rate_m_s(kind, 0.0, c1, c2, c3, c4, gain)
            if rate > limit:
                rate = limit
        else:
            rate = 0.0
    if capped:
        # The cylinder held less than the commanded pressure (eqs. A1 to A3 inverted).
        f_cyl = (f_held - m_eff * gravity + drag + loss) / ratio_eff
        p_feed_held = (f_cyl + p_return * area_b) / area_a
        if p_feed_held < 0.0:
            p_feed_held = 0.0
        elif p_feed_held > p_feed:
            p_feed_held = p_feed

    h_new = h + rate * dt
    if h_new > h_stop:
        h_new = h_stop if h_stop > h else h
        rate = (h_new - h) / dt

    # Bit torque and what the bit absorbs.
    if kind == ROTARY:
        load = (force - f0) / f_ref
        if load > 0.0:
            load_a = load if exp_a == 1.0 else load**exp_a
            d_rev = d0 * load_a / (1.0 + sat_b * load_a) * eta
        else:
            d_rev = 0.0
        torque = mu * force * bit_d / 2.0 + k_cut * area * d_rev / TWO_PI + t_extra
        eta_contact = 0.0
        e_abs = 0.0
    else:
        torque = mu * force * bit_d / 2.0 + t_extra
        if overlap <= 0.0:
            eta_contact = 0.0
        elif f_contact_ref <= 0.0:
            eta_contact = eta_max
        else:
            eta_contact = eta_max * (1.0 - exp(-force / f_contact_ref))
        e_abs = e_in * eta_contact
    power = force * rate + torque * omega + e_abs * freq  # eq. C6
    s[S_X] = x + v_new * dt
    s[S_V] = v_new
    s[S_H] = h_new
    if overlap > 0.0:  # no contact, no wear
        s[S_WEAR] = wear + wear_rate * abrasivity * power * dt  # eq. C4
    s[S_FORCE] = force
    o[O_FORCE] = force
    o[O_RATE] = rate
    o[O_TORQUE] = torque
    o[O_E_ABS] = e_abs
    o[O_ETA_CONTACT] = eta_contact
    o[O_FREQ] = freq
    o[O_P_FEED] = p_feed_held
    o[O_CAPPED] = capped
    o[O_POWER] = power
    o[O_ETA_WEAR] = eta_wear


__all__ = ["PERCUSSIVE", "ROTARY", "solve_force", "step"]
