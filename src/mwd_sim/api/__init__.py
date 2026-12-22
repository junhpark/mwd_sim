"""HTTP API and static files of the web UI (docs/PHASE4.md, design 3).

The server is a tool for one person on their own computer: it binds to 127.0.0.1 by
default and has no authentication. It computes nothing itself; every value comes from
the package functions (``report.view``, ``report.kpi``, the engines).
"""

from mwd_sim.api.app import create_app

__all__ = ["create_app"]
