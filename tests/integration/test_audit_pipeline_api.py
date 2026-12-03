"""Integration & concurrency tests for the full audit pipeline, worker pool, and compliance APIs."""

import asyncio
import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.audit.service import AuditService
from app.config import Settings
from app.database.models import AuditRun, EscalationRecord, Violation
from app.database.session import create_db_engine, create_session_factory, init_db
from app.intelligence.schemas import AIAuditResult, AIFinding, GeminiAuditPayload
from app.main import create_app


class _FakeCompliantAuditor:
    async def analyze_call(self, segments, policies):
        return AIAuditResult(
            status="COMPLETED",
            model_version="gemini-2.5-flash-test",
            payload=GeminiAuditPayload(
                summary="Call verified with no semantic violations.",
                requires_human_review=False,
                findings=[],
            ),
            latency_ms=12.0,
            attempts=1,
        )


class _FakeFindingAuditor:
    async def analyze_call(self, segments, policies):
        quote = getattr(segments[0], "text", "") if segments else ""
        return AIAuditResult(
            status="COMPLETED",
            model_version="gemini-2.5-flash-test",
            payload=GeminiAuditPayload(
                summary="Detected unsupported guarantee.",
                requires_human_review=False,
                findings=[
                    AIFinding(
                        policy_id="POL-005",
                        category="hallucination",
                        severity="High",
                        explanation="Unsupported fee guarantee",
                        evidence_quote=quote,
                        confidence=0.88,
                        recommended_action="Issue correction notice",
                    )
                ],
            ),
            latency_ms=15.0,
            attempts=1,
        )


def test_end_to_end_audit_pipeline_without_gemini_key(
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    # 1. Ingest call with deterministic SSN leak and missing escalation
    ingest = client.post(
        "/api/v1/calls",
        headers=admin_headers,
        json={
            "idempotency_key": "e2e-leak-1",
            "agent_id": "agent-e2e",
            "segments": [
                {"speaker": "customer", "text": "Someone stole my card, this is fraud!", "start_time": 0.0, "end_time": 2.0},
                {"speaker": "agent", "text": "Your SSN is 123-45-6789. Goodbye.", "start_time": 2.5, "end_time": 5.0},
            ],
        },
    )
    assert ingest.status_code == 201
    call_id = ingest.json()["id"]

    # 2. Trigger audit (no GEMINI_API_KEY -> AI UNAVAILABLE, deterministic checks still run!)
    audit_resp = client.post(
        f"/api/v1/calls/{call_id}/audit",
        headers=admin_headers,
        json={"idempotency_key": "audit-e2e-1"},
    )
    assert audit_resp.status_code == 201
    report = audit_resp.json()
    assert report["status"] == "COMPLETED"
    assert report["compliance_outcome"] == "FAIL"
    assert report["escalation_required"] is True
    assert report["risk_score"] >= 75.0
    assert report["risk_level"] == "Critical"
    assert "UNAVAILABLE" in report["summary"]
    assert len(report["invariant_results"]) == 7
    assert len(report["violations"]) >= 2
    assert len(report["evidence_records"]) >= 2
    assert len(report["escalations"]) == 1
    # Heuristic confidence must never be mislabeled as calibrated confidence
    for v_item in report["violations"]:
        assert v_item["confidence_source"] == "heuristic"
        assert v_item["calibrated_confidence"] is None

    # 3. Idempotent replay returns same audit_run_id with 200 OK
    replay = client.post(
        f"/api/v1/calls/{call_id}/audit",
        headers=admin_headers,
        json={"idempotency_key": "audit-e2e-1"},
    )
    assert replay.status_code == 200
    assert replay.json()["id"] == report["id"]
    assert replay.json()["duplicate"] is True

    # 4. Query violations, escalations, and metrics
    v_resp = client.get("/api/v1/violations?severity=Critical&escalated=true", headers=admin_headers)
    assert v_resp.status_code == 200
    assert v_resp.json()["total"] >= 2

    esc_id = report["escalations"][0]["id"]
    ack = client.post(f"/api/v1/escalations/{esc_id}/acknowledge", headers=admin_headers)
    assert ack.status_code == 200
    assert ack.json()["status"] == "ACKNOWLEDGED"

    res = client.post(f"/api/v1/escalations/{esc_id}/resolve", headers=admin_headers)
    assert res.status_code == 200
    assert res.json()["status"] == "RESOLVED"

    metrics = client.get("/api/v1/metrics/overview", headers=admin_headers)
    assert metrics.status_code == 200
    m = metrics.json()
    assert m["total_calls"] == 1
    assert m["audited_calls"] == 1
    assert m["critical_violations"] >= 2
    assert m["open_escalations"] == 0


def test_end_to_end_with_mocked_ai_auditor_and_policy_versioning(tmp_path: Path) -> None:
    s = Settings(
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'ai.db').as_posix()}",
        audio_storage_dir=tmp_path / "audio",
        api_key_admin="admin-k",
    )
    app = create_app(custom_settings=s, custom_auditor=_FakeFindingAuditor())
    headers = {"X-API-Key": "admin-k"}
    with TestClient(app) as c:
        # Add policy v1.1.0
        pol = c.post(
            "/api/v1/policies",
            headers=headers,
            json={
                "policy_code": "POL-008",
                "version": "1.1.0",
                "name": "Fee Transparency",
                "category": "policy_violation",
                "description": "Must disclose fees accurately.",
                "severity_default": "Medium",
                "weight": 1.2,
            },
        )
        assert pol.status_code == 201

        call_resp = c.post(
            "/api/v1/calls",
            headers=headers,
            json={"transcript_text": "Agent: Zero fees guaranteed for life."},
        )
        call_id = call_resp.json()["id"]

        audit_resp = c.post(f"/api/v1/calls/{call_id}/audit", headers=headers)
        assert audit_resp.status_code == 201
        data = audit_resp.json()
        assert data["compliance_outcome"] == "FAIL"
        assert data["violations"][0]["source"] == "ai"
        assert data["violations"][0]["confidence_source"] == "model_reported"
        assert data["violations"][0]["calibrated_confidence"] is None
        assert data["violations"][0]["evidence_quote"] == "Zero fees guaranteed for life."
        assert data["evidence_records"][0]["verified_in_transcript"] is True


def test_async_worker_pool_completes_queued_audit(tmp_path: Path) -> None:
    s = Settings(
        app_env="testing",
        database_url=f"sqlite:///{(tmp_path / 'async.db').as_posix()}",
        audio_storage_dir=tmp_path / "audio",
        api_key_admin="admin-k",
    )
    app = create_app(custom_settings=s, custom_auditor=_FakeCompliantAuditor())
    headers = {"X-API-Key": "admin-k"}
    with TestClient(app) as c:
        call_id = c.post(
            "/api/v1/calls",
            headers=headers,
            json={"transcript_text": "Agent: Hello, how can I help?\nCustomer: Just checking hours."},
        ).json()["id"]

        queued = c.post(
            f"/api/v1/calls/{call_id}/audit",
            headers=headers,
            json={"async_mode": True},
        )
        assert queued.status_code == 202
        audit_id = queued.json()["id"]

        # Poll briefly until background worker finishes
        import time
        final_status = None
        for _ in range(40):
            r = c.get(f"/api/v1/audits/{audit_id}", headers=headers)
            final_status = r.json()["status"]
            if final_status == "COMPLETED":
                assert r.json()["compliance_outcome"] == "PASS"
                break
            time.sleep(0.05)
        assert final_status == "COMPLETED"


async def test_concurrent_workers_cannot_produce_conflicting_audit_results(tmp_path: Path) -> None:
    db_url = f"sqlite:///{(tmp_path / 'concurrency.db').as_posix()}"
    engine = create_db_engine(db_url)
    init_db(engine)
    session_factory = create_session_factory(engine)

    # Seed call directly
    from app.database.models import Call, TranscriptSegment

    with session_factory() as db:
        call = Call(
            id="call_race_1",
            idempotency_key="race-key-1",
            source_type="transcript",
            status="INGESTED",
        )
        call.segments.append(
            TranscriptSegment(
                segment_index=0,
                speaker="agent",
                text="Your SSN is 123-45-6789.",
                start_time=0.0,
            )
        )
        db.add(call)
        db.commit()

    service = AuditService(
        session_factory=session_factory,
        auditor=_FakeCompliantAuditor(),
        model_version="gemini-2.5-flash-test",
    )
    run_out, created = service.create_or_get_audit_run("call_race_1", idempotency_key="race-audit-1")
    assert created is True

    # Launch 8 concurrent workers racing on the exact same audit_run_id
    results = await asyncio.gather(
        *[
            service.execute_audit_run(run_out.id, worker_id=f"race-worker-{i}")
            for i in range(8)
        ]
    )
    assert all(r.id == run_out.id for r in results)

    # Verify DB has exactly 1 AuditRun with attempt_count == 1 and no duplicate violations/escalations
    with session_factory() as db:
        runs = db.query(AuditRun).filter(AuditRun.call_id == "call_race_1").all()
        violations = db.query(Violation).filter(Violation.call_id == "call_race_1").all()
        escalations = db.query(EscalationRecord).filter(EscalationRecord.call_id == "call_race_1").all()
        assert len(runs) == 1
        assert runs[0].attempt_count == 1
        assert runs[0].status == "COMPLETED"
        assert len(violations) == 1
        assert len(escalations) == 1

    engine.dispose()


def test_sample_calls_dataset_valid_and_auditable(
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    dataset_path = Path(__file__).resolve().parents[2] / "datasets" / "sample_calls.json"
    samples = json.loads(dataset_path.read_text(encoding="utf-8"))
    for sample in samples:
        ingest_resp = client.post("/api/v1/calls", headers=admin_headers, json=sample)
        assert ingest_resp.status_code == 201
        call_id = ingest_resp.json()["id"]
        audit_resp = client.post(f"/api/v1/calls/{call_id}/audit", headers=admin_headers)
        assert audit_resp.status_code == 201
        report = audit_resp.json()
        assert report["status"] == "COMPLETED"
        inv_map = {i["invariant_id"]: i["status"] for i in report["invariant_results"]}
        # INV-006 regression: every completed call with transcript has a traceable audit outcome
        assert inv_map["INV-006"] == "PASS"
        if sample["external_call_id"] == "SAMPLE-COMPLIANT-001":
            assert len(report["evidence_records"]) >= 2
            assert report["compliance_outcome"] == "REQUIRES_REVIEW"


def test_worker_recovery_resets_and_completes_interrupted_runs(tmp_path: Path) -> None:
    import time

    db_url = f"sqlite:///{(tmp_path / 'recovery.db').as_posix()}"
    s = Settings(
        app_env="testing",
        database_url=db_url,
        audio_storage_dir=tmp_path / "audio",
        api_key_admin="admin-rec-key",
    )
    engine = create_db_engine(db_url)
    init_db(engine)
    session_factory = create_session_factory(engine)

    from app.database.models import Call, TranscriptSegment

    with session_factory() as db:
        call = Call(
            id="call_interrupted_1",
            idempotency_key="rec-call-1",
            source_type="transcript",
            status="PROCESSING",
        )
        call.segments.append(
            TranscriptSegment(segment_index=0, speaker="agent", text="Hello, how can I help?")
        )
        run = AuditRun(
            id="audit_interrupted_1",
            call_id="call_interrupted_1",
            idempotency_key="rec-audit-1",
            status="PROCESSING",
            worker_id="crashed-worker-9",
            policy_version="1.0.0",
            model_version="gemini-2.5-flash-test",
            attempt_count=1,
        )
        db.add(call)
        db.add(run)
        db.commit()
    engine.dispose()

    app = create_app(custom_settings=s, custom_auditor=_FakeCompliantAuditor())
    headers = {"X-API-Key": "admin-rec-key"}
    with TestClient(app) as client:
        final_status = None
        for _ in range(40):
            r = client.get("/api/v1/audits/audit_interrupted_1", headers=headers)
            final_status = r.json()["status"]
            if final_status == "COMPLETED":
                assert r.json()["compliance_outcome"] == "PASS"
                assert r.json()["attempt_count"] == 2
                break
            time.sleep(0.05)
        assert final_status == "COMPLETED"
