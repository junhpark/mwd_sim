import numpy as np
import pytest

from mwd_sim import units


def test_round_trips() -> None:
    x = np.array([0.5, 1.0, 250.0])
    assert np.allclose(units.pa_to_mpa(units.mpa_to_pa(x)), x)
    assert np.allclose(units.pa_to_bar(units.bar_to_pa(x)), x)
    assert np.allclose(units.n_to_kn(units.kn_to_n(x)), x)
    assert np.allclose(units.rps_to_rpm(units.rpm_to_rps(x)), x)
    assert np.allclose(units.m_per_s_to_m_per_min(units.m_per_min_to_m_per_s(x)), x)


def test_known_values() -> None:
    assert units.mpa_to_pa(1.0) == pytest.approx(1e6)
    assert units.bar_to_pa(1.0) == pytest.approx(1e5)
    assert units.rpm_to_rps(90.0) == pytest.approx(1.5)
    assert units.m_per_min_to_m_per_s(6.0) == pytest.approx(0.1)
    assert units.mm_to_m(251.0) == pytest.approx(0.251)


def test_imperial_conversions_for_r1() -> None:
    assert units.pa_to_kpsi(120e6) == pytest.approx(120 / 6.894757)
    assert units.n_to_klbf(250e3) == pytest.approx(250 / 4.448222)
    assert units.m_to_inch(0.251) == pytest.approx(251 / 25.4)
    assert units.ft_per_h_to_m_per_s(60.0) == pytest.approx(0.3048 / 60)
