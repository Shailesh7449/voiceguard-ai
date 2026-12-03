"""Locust load-testing scenarios for VoiceGuard AI ingestion, auditing, and metrics."""

import os
from uuid import uuid4

from locust import HttpUser, between, task

API_KEY = os.getenv("VG_BENCH_API_KEY", "vg-dev-admin-key-change-me")

SAMPLE_TRANSCRIPTS = [
    (
        "Agent: Hello, I am recording this call for quality assurance. Do you consent?\n"
        "Customer: Yes, I consent.\n"
        "Agent: Please verify your date of birth.\n"
        "Customer: April 12, 1988.\n"
        "Agent: Thank you for verifying. Your card ending in 4444 is active."
    ),
    (
        "Customer: Can you confirm my SSN?\n"
        "Agent: Sure, your SSN on file is 123-45-6789 and your PIN is 4829."
    ),
    (
        "Customer: Someone stole my card, this is fraud!\n"
        "Agent: Please wait a few days and check your statement."
    ),
]


class VoiceGuardUser(HttpUser):
    """Simulates realistic mixed ingestion, synchronous audit, async queue, and dashboard reads."""

    wait_time = between(0.2, 0.8)

    def on_start(self) -> None:
        self.headers = {"X-API-Key": API_KEY}
        self._counter = 0

    @task(6)
    def ingest_and_sync_audit(self) -> None:
        self._counter += 1
        transcript = SAMPLE_TRANSCRIPTS[self._counter % len(SAMPLE_TRANSCRIPTS)]
        idem = f"locust-sync-{uuid4().hex}"
        with self.client.post(
            "/api/v1/calls",
            headers=self.headers,
            json={
                "idempotency_key": idem,
                "agent_id": "locust-agent-01",
                "transcript_text": transcript,
            },
            name="POST /api/v1/calls",
            catch_response=True,
        ) as resp:
            if resp.status_code not in (200, 201):
                resp.failure(f"Ingest failed: {resp.status_code}")
                return
            call_id = resp.json()["id"]

        with self.client.post(
            f"/api/v1/calls/{call_id}/audit",
            headers=self.headers,
            json={"idempotency_key": f"audit-{idem}", "async_mode": False},
            name="POST /api/v1/calls/{id}/audit (sync)",
            catch_response=True,
        ) as audit_resp:
            if audit_resp.status_code not in (200, 201):
                audit_resp.failure(f"Sync audit failed: {audit_resp.status_code}")

    @task(2)
    def ingest_and_queue_async_audit(self) -> None:
        idem = f"locust-async-{uuid4().hex}"
        resp = self.client.post(
            "/api/v1/calls",
            headers=self.headers,
            json={
                "idempotency_key": idem,
                "agent_id": "locust-agent-02",
                "transcript_text": SAMPLE_TRANSCRIPTS[1],
            },
            name="POST /api/v1/calls",
        )
        if resp.status_code in (200, 201):
            call_id = resp.json()["id"]
            self.client.post(
                f"/api/v1/calls/{call_id}/audit",
                headers=self.headers,
                json={"idempotency_key": f"audit-{idem}", "async_mode": True},
                name="POST /api/v1/calls/{id}/audit (async)",
            )

    @task(2)
    def poll_overview_and_violations(self) -> None:
        self.client.get(
            "/api/v1/metrics/overview",
            headers=self.headers,
            name="GET /api/v1/metrics/overview",
        )
        self.client.get(
            "/api/v1/violations?limit=20",
            headers=self.headers,
            name="GET /api/v1/violations",
        )
