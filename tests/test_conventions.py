"""Coordinate and angle conventions (docs/PHYSICS.md §1.1)."""

from __future__ import annotations

import numpy as np
import pytest

from mwd_sim.conventions import dip_from_theta, tangent, theta_from_dip, wrap_azimuth


def test_tangent_of_reference_attitudes() -> None:
    # eq. T1
    assert tangent(0, 0) == pytest.approx([0, 0, -1])  # vertical down
    assert tangent(90, 90) == pytest.approx([1, 0, 0])  # horizontal, east
    assert tangent(180, 0) == pytest.approx([0, 0, 1])  # vertical up
    assert tangent(90, 0) == pytest.approx([0, 1, 0])  # horizontal, north
    assert tangent(45, 180) == pytest.approx([0, -np.sqrt(0.5), -np.sqrt(0.5)])


def test_tangent_is_a_unit_vector_without_rounding_residue() -> None:
    for theta, az in [(0, 0), (20, 35), (90, 90), (100, 200), (180, 0)]:
        assert np.linalg.norm(tangent(theta, az)) == pytest.approx(1.0)
    assert tangent(0, 0).tolist() == [0.0, 0.0, -1.0]
    assert tangent(90, 90).tolist() == [1.0, 0.0, 0.0]


def test_theta_from_dip() -> None:
    assert theta_from_dip(90) == 0  # schema 1: 90 = vertical down
    assert theta_from_dip(0) == 90
    assert theta_from_dip(-90) == 180
    assert dip_from_theta(theta_from_dip(35.0)) == 35.0


def test_wrap_azimuth() -> None:
    assert wrap_azimuth(360) == 0
    assert wrap_azimuth(-90) == 270
    assert wrap_azimuth(725) == 5
