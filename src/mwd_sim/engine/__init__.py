"""Simulation engines (docs/ARCHITECTURE.md §4): the quasi-static engine (L0) and the
time-domain engine (L1). ``run_scenario`` runs a scenario with the engine it names."""

from mwd_sim.engine.run import RunResult, run_scenario

__all__ = ["RunResult", "run_scenario"]
