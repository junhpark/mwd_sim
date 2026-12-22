"""Bringing a site log into the workspace (docs/PHASE4.md, design 3 and work item 12).

A CSV and its mapping are uploaded, turned into the tables of the data contract by
``contract/importer.py`` and checked by ``contract/check.py``. The run is kept if the
checker finds no error, or if the request asks to keep it anyway. Nothing is computed
here, and an imported run has no truth data.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import IO, Annotated

import yaml
from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import ValidationError

from mwd_sim.api import schemas
from mwd_sim.api.common import workspace
from mwd_sim.api.errors import ApiError, field_errors
from mwd_sim.contract import check, importer
from mwd_sim.store import Workspace, slug
from mwd_sim.validation import MAX_SCENARIO_BYTES

router = APIRouter(responses=schemas.ERRORS, tags=["imports"])
Store = Annotated[Workspace, Depends(workspace)]

MAX_IMPORT_BYTES = 64 * 1024 * 1024  # the log
MAX_MAPPING_BYTES = MAX_SCENARIO_BYTES
_CHUNK = 1024 * 1024


def _copy_limited(source: IO[bytes], target: IO[bytes], limit: int, what: str) -> None:
    """Copy an upload and stop as soon as it is larger than it may be."""
    size = 0
    while chunk := source.read(_CHUNK):
        size += len(chunk)
        if size > limit:
            raise ApiError(413, "too_large", f"the {what} is larger than {limit} bytes")
        target.write(chunk)


def _mapping(upload: UploadFile) -> importer.ImportMapping:
    with tempfile.SpooledTemporaryFile() as buffer:
        _copy_limited(upload.file, buffer, MAX_MAPPING_BYTES, "mapping")
        buffer.seek(0)
        raw = buffer.read()
    try:
        data = yaml.safe_load(raw.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError) as error:
        raise ApiError(422, "invalid_mapping", f"the mapping is not YAML: {error}") from None
    if not isinstance(data, dict):
        raise ApiError(422, "invalid_mapping", "the mapping must be a YAML mapping")
    try:
        return importer.ImportMapping.model_validate(data)
    except ValidationError as error:
        found = field_errors(error)
        raise ApiError(
            422, "invalid_mapping", f"the mapping has {len(found)} problem(s)", found
        ) from None


@router.post("/imports", response_model=schemas.ImportResult)
def import_log(
    ws: Store,
    file: Annotated[UploadFile, File(description="The log as CSV")],
    mapping: Annotated[UploadFile, File(description="The mapping as YAML")],
    name: Annotated[str | None, Form(max_length=64)] = None,
    keep: Annotated[bool, Form(description="Keep the run although the checker finds errors")] = (
        False
    ),
) -> schemas.ImportResult:
    """Import a depth log or a time log and check it. ``run_id`` is set if the run
    was kept in the workspace."""
    spec = _mapping(mapping)
    stem = slug(Path(file.filename or "").stem, "log")
    work = Path(tempfile.mkdtemp(prefix="import-", dir=ws.tmp_dir()))
    try:
        source = work / f"{stem}.csv"
        with source.open("wb") as handle:
            _copy_limited(file.file, handle, MAX_IMPORT_BYTES, "log")
        run_name = slug(name or spec.name or stem, "import")
        try:
            importer.import_csv(source, spec, work / "run", run_name)
        except ValueError as error:  # unreadable file, missing columns, unknown states
            raise ApiError(422, "invalid_import", str(error)) from None
        _, report = check.check_run(work / "run")
        findings = [
            schemas.ImportFinding(
                check=f.check,
                severity=f.severity,
                table=f.table,
                count=f.count,
                message=f.message,
                hole_id=f.hole_id,
            )
            for f in report.findings
        ]
        run_id = None
        if report.ok or keep:
            run_id, final = ws.new_run_dir(run_name)
            final.parent.mkdir(parents=True, exist_ok=True)
            (work / "run").rename(final)
        return schemas.ImportResult(
            ok=report.ok, run_id=run_id, table=spec.table, rows=report.rows, findings=findings
        )
    finally:
        shutil.rmtree(work, ignore_errors=True)
