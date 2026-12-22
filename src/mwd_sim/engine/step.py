"""One step of the time-domain engine (docs/PHASE3.md, design 3).

The functions here take floats and lists of floats only: no numpy, no objects, no
randomness. ``HoleRun`` (``engine/time_domain.py``) owns the state and calls
:func:`step` once per internal step.

Order inside a step (docs/ARCHITECTURE.md §5): drive outputs follow their commands
(eq. H6) -> drive force -> impact and its way to the bit (eqs. W5, W2) -> contact force
together with the advance of the hole bottom (eq. A6) -> speed limit of the feed -> bit
torque (eqs. M1, M3) -> head speed from the torque demand (eq. H7) -> cuttings and wear
(eqs. C1 to C8).
"""

from __future__ import annotations

from math import exp, pi, sqrt

from mwd_sim.interaction.kernel import PERCUSSIVE, ROTARY, rate_m_s

TWO_PI = 2.0 * pi

# State vector.
(
    S_X,  # bit position along the hole (m)
    S_V,  # bit speed (m/s)
    S_H,  # hole bottom (m)
    S_WEAR,  # wear w
    S_FORCE,  # contact force of the last step (start value of the root search)
    S_OMEGA,  # head rotation speed (rad/s)
    S_P_FEED,  # feed supply pressure after its lag (Pa, gauge)
    S_P_PERC,  # percussion pressure, or the hammer inlet pressure, after its lag (Pa)
    S_M_CUT,  # cuttings left in the hole (kg)
) = range(9)
N_STATE = 9

# Inputs of a step that the run sets: drive outputs, limits and string values.
(
    U_P_FEED,  # command of the feed supply pressure, already inside its limits (Pa, gauge)
    U_OMEGA,  # no-load head speed of the flow command (rad/s)
    U_P_PERC,  # command of the percussion pressure, or of the hammer inlet pressure (Pa)
    U_V_CAP,  # speed limit of the feed while the bit is on the bottom (m/s)
    U_V_FREE,  # speed limit while the bit is off the bottom (m/s)
    U_M_EFF,  # mass hanging below the force boundary (kg)
    U_ETA_TRANSFER,  # share of the blow energy that reaches the bit (eq. W2)
    U_H_STOP,  # the bottom cannot pass this depth in this step (opening or end of the plan)
    U_CAPACITY,  # clearing capacity of the return flow (kg/s, eq. C7)
    U_P_BACK,  # pressure behind a DTH hammer above the atmosphere (eq. D2); 0 otherwise
    U_V_MOVE,  # speed of a prescribed move while the feed does not drive (m/s)
) = range(11)
N_INPUT = 11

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
    R_DENSITY,  # rock density (kg/m³)
) = range(9)
N_ROCK = 9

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
    C_LAG_FEED,  # 1 − exp(−Δt/τ) of the feed supply pressure (eq. H6)
    C_LAG_PERC,
    C_K_HEAD,  # K_h (eq. H7)
    C_INERTIA,
    C_ROT_DAMPING,
    C_T_IDLE,
    C_TAU_WALL,  # wall torque per metre of hole
    C_T_MAX,  # torque limit of the head, inf without limits (eq. H5)
    C_P_ROT_MAX,  # power limit of the rotation, inf without one
    C_M_REF,  # M_ref of eq. C3; 0 switches the cuttings off
    C_CUT_TAU,  # τ_clear (s)
    C_CUT_DECAY,  # exp(−Δt/τ_clear)
    C_T_DEBRIS,  # torque of the cuttings at M_ref (eq. C8)
) = range(40)
N_CONST = 40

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
    O_T_HEAD,  # head torque (Nm)
    O_T_LIMITED,  # 1 if the head ran at its available torque
    O_DP_PERC,  # pressure that drives the hammer: percussion pressure or Δp_h (Pa)
    O_ETA_CLEAR,  # clearing efficiency of the step (eq. C3)
    O_M_IN,  # cuttings made in the step (kg)
    O_M_OUT,  # cuttings carried out in the step (kg)
) = range(16)
N_OUTPUT = 16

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
    """Advance the state by one step with the feed driving and write the outputs.

    ``s`` state (changed in place), ``u`` inputs, ``r`` rock and tool at the bottom,
    ``c`` constants of the hole, ``o`` outputs (written). The index names are the
    ``S_``, ``U_``, ``R_``, ``C_`` and ``O_`` constants of this module.
    """
    x, v, h, wear, force_last, omega, p_feed, p_perc, m_cut = s
    (
        p_feed_cmd,
        omega_cmd,
        p_perc_cmd,
        v_cap,
        v_free,
        m_eff,
        eta_transfer,
        h_stop,
        capacity,
        p_back,
        _v_move,
    ) = u
    f0, f_ref, k_cut, s_break, e_threshold, abrasivity, fracture, efficiency, density = r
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
        lag_feed,
        lag_perc,
        k_head,
        inertia,
        rot_damping,
        t_idle,
        tau_wall,
        t_max,
        p_rot_max,
        m_ref,
        cut_tau,
        cut_decay,
        t_debris,
    ) = c

    # Drive outputs follow their commands (eq. H6).
    p_feed += lag_feed * (p_feed_cmd - p_feed)
    p_perc += lag_perc * (p_perc_cmd - p_perc)
    dp_perc = p_perc - p_back  # eq. D3; the back pressure is zero for a top hammer
    if dp_perc < 0.0:
        dp_perc = 0.0

    # Drive force (eqs. A1 to A3 without the contact and acceleration terms).
    f_drive = ratio_eff * (p_feed * area_a - p_return * area_b) - loss + m_eff * gravity - drag
    eta_wear = exp(-k_eta * wear) * efficiency
    if m_ref > 0.0:
        eta_clear = 1.0 / (1.0 + m_cut / m_ref)  # eq. C3
        t_extra = t_debris * m_cut / m_ref  # eq. C8
    else:
        eta_clear = 1.0
        t_extra = 0.0
    eta = eta_wear * eta_clear

    # Rate as a function of the bit force, folded into five numbers.
    freq = 0.0
    e_in = 0.0
    if kind == ROTARY:
        c1, c2, c3, c4 = f0, f_ref, exp_a, sat_b
        gain = omega / TWO_PI * d0 * eta * fracture
    else:
        if dp_perc > 0.0:
            ratio = dp_perc / p_rated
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
    blocked = 0.0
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
        elif v_new < 0.0:
            # The feed cylinder does not give way while it drives forward.
            v_new = 0.0
            blocked = 1.0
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
        elif v_new < 0.0:
            # The contact spring would push the bit back (after a pause, while the feed
            # ramps up): the cylinder holds its place and the contact is solved again
            # at rest, as at the speed limit.
            v_new = 0.0
            blocked = 1.0
            rhs = stiffness * overlap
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
    if capped or blocked:
        # The cylinder held less than the supplied pressure (eqs. A1 to A3 inverted).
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
        torque = mu * force * bit_d / 2.0 + k_cut * area * d_rev / TWO_PI
        eta_contact = 0.0
        e_abs = 0.0
    else:
        torque = mu * force * bit_d / 2.0
        if overlap <= 0.0:
            eta_contact = 0.0
        elif f_contact_ref <= 0.0:
            eta_contact = eta_max
        else:
            eta_contact = eta_max * (1.0 - exp(-force / f_contact_ref))
        e_abs = e_in * eta_contact
    torque += t_extra

    # Head speed from the torque demand (eqs. H3, H7), implicit in the drive torque.
    t_passive = t_idle + (tau_wall * h if h > 0.0 else 0.0)
    t_load = torque + t_passive
    omega_new = (inertia * omega + dt * (k_head * omega_cmd - t_load)) / (
        inertia + dt * (k_head + rot_damping)
    )
    if omega_new < 0.0:
        omega_new = 0.0
    t_head = k_head * (omega_cmd - omega_new)
    t_avail = t_max
    if omega_new > 0.0 and p_rot_max / omega_new < t_max:
        t_avail = p_rot_max / omega_new  # eq. H5
    limited = 0.0
    if t_head > t_avail:
        t_head = t_avail
        limited = 1.0
        omega_new = (inertia * omega + dt * (t_avail - t_load)) / (inertia + dt * rot_damping)
        if omega_new < 0.0:
            omega_new = 0.0
    if t_head < 0.0:
        t_head = 0.0
    if omega <= 0.0 and omega_new <= 0.0:
        # At rest the bit only takes what the drive can hold against it.
        held = t_head - t_passive
        if held < 0.0:
            held = 0.0
        if torque > held:
            torque = held

    # Cuttings (eqs. C1, C2 with the integration rule of docs/PHYSICS.md §6).
    m_in = m_out = 0.0
    if m_ref > 0.0:
        inflow = density * area * rate
        m_in = inflow * dt
        steady = inflow * cut_tau
        share = 1.0 - cut_decay
        m_out = (m_cut - steady) * share + m_in
        limit = capacity * dt
        if m_out > limit:
            m_out = limit
            m_cut = m_cut + m_in - m_out
        else:
            m_cut = m_cut * cut_decay + steady * share
        if m_cut < 0.0:
            m_out += m_cut
            m_cut = 0.0

    power = force * rate + torque * omega + e_abs * freq  # eq. C6
    s[S_X] = x + v_new * dt
    s[S_V] = v_new
    s[S_H] = h_new
    if overlap > 0.0:  # no contact, no wear
        s[S_WEAR] = wear + wear_rate * abrasivity * power * dt  # eq. C4
    s[S_FORCE] = force
    s[S_OMEGA] = omega_new
    s[S_P_FEED] = p_feed
    s[S_P_PERC] = p_perc
    s[S_M_CUT] = m_cut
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
    o[O_T_HEAD] = t_head
    o[O_T_LIMITED] = limited
    o[O_DP_PERC] = dp_perc
    o[O_ETA_CLEAR] = eta_clear
    o[O_M_IN] = m_in
    o[O_M_OUT] = m_out


def idle_step(s: list[float], u: list[float], c: list[float], o: list[float]) -> None:
    """Advance the state by one step while the feed does not drive: a rod connection,
    flushing only, a stop, or a prescribed move of the bit off the bottom.

    The hole bottom stays. The bit moves at the prescribed speed ``U_V_MOVE`` (zero
    for a hold). The drive outputs follow their commands, so a rotation that is kept on
    keeps turning against the idle and wall torque. Nothing reaches the bit: no force,
    no blow energy, no wear. The return flow keeps carrying cuttings out (eq. C2).
    """
    omega = s[S_OMEGA]
    dt = c[C_DT]
    p_feed = s[S_P_FEED] + c[C_LAG_FEED] * (u[U_P_FEED] - s[S_P_FEED])
    p_perc = s[S_P_PERC] + c[C_LAG_PERC] * (u[U_P_PERC] - s[S_P_PERC])
    dp_perc = p_perc - u[U_P_BACK]
    if dp_perc < 0.0:
        dp_perc = 0.0
    v_move = u[U_V_MOVE]
    h = s[S_H]
    t_load = c[C_T_IDLE] + (c[C_TAU_WALL] * h if h > 0.0 else 0.0)
    k_head = c[C_K_HEAD]
    omega_cmd = u[U_OMEGA]
    inertia = c[C_INERTIA]
    omega_new = (inertia * omega + dt * (k_head * omega_cmd - t_load)) / (
        inertia + dt * (k_head + c[C_ROT_DAMPING])
    )
    if omega_new < 0.0:
        omega_new = 0.0
    t_head = k_head * (omega_cmd - omega_new)
    t_max = c[C_T_MAX]
    limited = 0.0
    if t_head > t_max:
        t_head = t_max
        limited = 1.0
    if t_head < 0.0:
        t_head = 0.0
    if omega_new <= 0.0 and t_head > t_load:
        t_head = t_load
    m_ref = c[C_M_REF]
    m_cut = s[S_M_CUT]
    m_out = 0.0
    if m_ref > 0.0 and m_cut > 0.0:
        m_out = m_cut * (1.0 - c[C_CUT_DECAY])
        limit = u[U_CAPACITY] * dt
        if m_out > limit:
            m_out = limit
            m_cut -= m_out
        else:
            m_cut *= c[C_CUT_DECAY]
        s[S_M_CUT] = m_cut
    s[S_X] += v_move * dt
    s[S_V] = v_move
    s[S_FORCE] = 0.0
    s[S_OMEGA] = omega_new
    s[S_P_FEED] = p_feed
    s[S_P_PERC] = p_perc
    o[O_FORCE] = 0.0
    o[O_RATE] = 0.0
    o[O_TORQUE] = 0.0
    o[O_E_ABS] = 0.0
    o[O_ETA_CONTACT] = 0.0
    o[O_FREQ] = f_blow(dp_perc, c[C_F_RATED], c[C_P_RATED]) if c[C_KIND] == PERCUSSIVE else 0.0
    o[O_P_FEED] = p_feed
    o[O_CAPPED] = 0.0
    o[O_POWER] = 0.0
    o[O_T_HEAD] = t_head
    o[O_T_LIMITED] = limited
    o[O_DP_PERC] = dp_perc
    o[O_ETA_CLEAR] = 1.0 / (1.0 + m_cut / m_ref) if m_ref > 0.0 else 1.0
    o[O_M_IN] = 0.0
    o[O_M_OUT] = m_out


def f_blow(dp_pa: float, freq_rated_hz: float, pressure_rated_pa: float) -> float:
    """Blow frequency at a hammer pressure (eqs. W5, D8)."""
    return freq_rated_hz * sqrt(dp_pa / pressure_rated_pa) if dp_pa > 0.0 else 0.0


__all__ = ["PERCUSSIVE", "ROTARY", "idle_step", "solve_force", "step"]
