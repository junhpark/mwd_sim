"""Print the OpenAPI document of the server: ``python -m mwd_sim.api.openapi``.

The web UI generates its response types from this (``npm run gen:api`` in ``web/``).
"""

from __future__ import annotations

import json
import sys
import tempfile

from mwd_sim.api.app import create_app


def document() -> dict:
    with tempfile.TemporaryDirectory() as root:
        return create_app(root).openapi()


if __name__ == "__main__":
    json.dump(document(), sys.stdout, indent=2, sort_keys=True, ensure_ascii=False)
    sys.stdout.write("\n")
