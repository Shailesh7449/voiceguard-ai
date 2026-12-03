"""Asynchronous worker pool with bounded concurrency and live health telemetry."""

import asyncio
import logging

from app.audit.service import AuditService
from app.schemas.audit import WorkerHealthOut

logger = logging.getLogger(__name__)


class AuditWorkerPool:
    """In-process async worker pool for background audit processing."""

    def __init__(self, audit_service: AuditService, num_workers: int = 4) -> None:
        self.audit_service = audit_service
        self.num_workers = max(1, num_workers)
        self.queue: asyncio.Queue[str] = asyncio.Queue()
        self._tasks: list[asyncio.Task] = []
        self._active_workers = 0
        self._processed_count = 0
        self._failed_count = 0
        self._running = False

    async def start(self) -> None:
        """Recover interrupted runs and start background worker tasks."""
        if self._running:
            return
        self._running = True
        pending_ids = self.audit_service.recover_interrupted_runs()
        for run_id in pending_ids:
            await self.queue.put(run_id)
        self._tasks = [
            asyncio.create_task(self._worker_loop(f"worker-{i + 1}"))
            for i in range(self.num_workers)
        ]

    async def stop(self) -> None:
        """Gracefully cancel worker tasks."""
        self._running = False
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    async def enqueue(self, audit_run_id: str) -> None:
        """Submit an audit run ID to the processing queue."""
        await self.queue.put(audit_run_id)

    async def _worker_loop(self, worker_id: str) -> None:
        while self._running:
            audit_run_id = await self.queue.get()
            self._active_workers += 1
            try:
                res = await self.audit_service.execute_audit_run(audit_run_id, worker_id=worker_id)
                if res.status == "FAILED":
                    self._failed_count += 1
                else:
                    self._processed_count += 1
            except asyncio.CancelledError:
                raise
            except Exception:
                self._failed_count += 1
                logger.exception("Unhandled error in background worker", extra={"audit_run_id": audit_run_id})
            finally:
                self._active_workers = max(0, self._active_workers - 1)
                self.queue.task_done()

    def health(self) -> WorkerHealthOut:
        """Return live worker utilization and queue backlog telemetry."""
        return WorkerHealthOut(
            active_workers=self._active_workers,
            max_workers=self.num_workers,
            queue_backlog=self.queue.qsize(),
            processed_count=self._processed_count,
            failed_count=self._failed_count,
        )
