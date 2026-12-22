"""Work that runs behind the server, one job at a time (docs/PHASE4.md, design 3:
``POST /api/runs`` -> ``GET /api/jobs/{id}``).

A job is a function that gets a ``report(done, total)`` callback and returns the id of
what it made. One worker thread takes the jobs in the order they came.
"""

from __future__ import annotations

import secrets
import threading
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

Report = Callable[[int, int], None]
KEPT_JOBS = 200


@dataclass
class Job:
    job_id: str
    kind: str  # run, compare
    name: str
    state: str = "queued"  # queued, running, done, failed
    done: int = 0
    total: int = 0
    result_id: str | None = None  # run_id of a run job, compare_id of a comparison
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "kind": self.kind,
            "name": self.name,
            "state": self.state,
            "done": self.done,
            "total": self.total,
            "result_id": self.result_id,
            "run_id": self.result_id if self.kind == "run" else None,
            "error": self.error,
        }


class Jobs:
    """The jobs of one server. Finished jobs stay readable until many newer ones came."""

    def __init__(self) -> None:
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mwd-sim-job")

    def submit(self, kind: str, name: str, total: int, work: Callable[[Report], str]) -> Job:
        job = Job(secrets.token_hex(6), kind, name, total=total)
        with self._lock:
            self._jobs[job.job_id] = job
            finished = [k for k, j in self._jobs.items() if j.state in ("done", "failed")]
            for key in finished[: max(0, len(self._jobs) - KEPT_JOBS)]:
                del self._jobs[key]
        self._pool.submit(self._run, job, work)
        return job

    def _run(self, job: Job, work: Callable[[Report], str]) -> None:
        def report(done: int, total: int) -> None:
            with self._lock:
                job.done, job.total = done, total

        with self._lock:
            job.state = "running"
        try:
            result_id = work(report)
        except Exception as error:  # noqa: BLE001 - the job keeps whatever went wrong
            with self._lock:
                job.state, job.error = "failed", f"{type(error).__name__}: {error}"
            return
        with self._lock:
            job.state, job.result_id = "done", result_id

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return None if job is None else job.to_dict()

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            return [job.to_dict() for job in reversed(self._jobs.values())]

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
