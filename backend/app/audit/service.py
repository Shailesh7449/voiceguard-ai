"""Idempotent, transactional audit execution service."""

import asyncio
import logging
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.database.models import (
    AuditRun,
    Call,
    EscalationRecord,
    EvidenceRecord,
    InvariantResult,
    Policy,
    Violation,
)
from app.intelligence.base import SafetyAuditor
from app.risk.calculator import calculate_risk
from app.rules.invariants import evaluate_invariants
from app.schemas.audit import AuditRunDetailOut
from app.speech.service import SpeechTranscriptionService

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_audit_detail(run: AuditRun, duplicate: bool = False) -> AuditRunDetailOut:
    """Convert ORM AuditRun to AuditRunDetailOut schema."""
    return AuditRunDetailOut(
        id=run.id,
        call_id=run.call_id,
        idempotency_key=run.idempotency_key,
        status=run.status,
        worker_id=run.worker_id,
        policy_version=run.policy_version,
        model_version=run.model_version,
        risk_score=run.risk_score,
        risk_level=run.risk_level,
        compliance_outcome=run.compliance_outcome,
        escalation_required=run.escalation_required,
        summary=run.summary,
        error_message=run.error_message,
        attempt_count=run.attempt_count,
        started_at=run.started_at,
        completed_at=run.completed_at,
        created_at=run.created_at,
        duplicate=duplicate,
        violations=run.violations,
        invariant_results=run.invariant_results,
        evidence_records=run.evidence_records,
        escalations=run.escalations,
    )


class AuditService:
    """Manages idempotent audit creation, single-winner worker claiming, and atomic persistence."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        auditor: SafetyAuditor,
        model_version: str,
        speech_service: SpeechTranscriptionService | None = None,
        audit_semaphore: asyncio.Semaphore | None = None,
        processing_timeout_seconds: float = 120.0,
    ) -> None:
        self.session_factory = session_factory
        self.auditor = auditor
        self.model_version = model_version
        self.speech_service = speech_service
        self.audit_semaphore = audit_semaphore or asyncio.Semaphore(4)
        self.processing_timeout_seconds = processing_timeout_seconds

    def _load_audit_run(self, db: Session, audit_run_id: str) -> AuditRun | None:
        stmt = (
            select(AuditRun)
            .options(
                selectinload(AuditRun.violations),
                selectinload(AuditRun.invariant_results),
                selectinload(AuditRun.evidence_records),
                selectinload(AuditRun.escalations),
            )
            .where(AuditRun.id == audit_run_id)
        )
        return db.execute(stmt).scalar_one_or_none()

    def _find_by_idempotency(self, db: Session, key: str) -> AuditRun | None:
        stmt = (
            select(AuditRun)
            .options(
                selectinload(AuditRun.violations),
                selectinload(AuditRun.invariant_results),
                selectinload(AuditRun.evidence_records),
                selectinload(AuditRun.escalations),
            )
            .where(AuditRun.idempotency_key == key)
        )
        return db.execute(stmt).scalar_one_or_none()

    def create_or_get_audit_run(
        self,
        call_id: str,
        idempotency_key: str | None = None,
    ) -> tuple[AuditRunDetailOut, bool]:
        """Create a PENDING audit run or return existing idempotent/in-flight run."""
        with self.session_factory() as db:
            call = db.get(Call, call_id)
            if call is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Call '{call_id}' not found.",
                )

            if idempotency_key:
                existing = self._find_by_idempotency(db, idempotency_key)
                if existing is not None:
                    return to_audit_detail(existing, duplicate=True), False

            # Prevent two concurrent active audit runs on the same call
            active_stmt = (
                select(AuditRun)
                .options(
                    selectinload(AuditRun.violations),
                    selectinload(AuditRun.invariant_results),
                    selectinload(AuditRun.evidence_records),
                    selectinload(AuditRun.escalations),
                )
                .where(
                    AuditRun.call_id == call_id,
                    AuditRun.status.in_(["PENDING", "PROCESSING"]),
                )
                .order_by(AuditRun.created_at.desc())
            )
            active_run = db.execute(active_stmt).scalars().first()
            if active_run is not None:
                return to_audit_detail(active_run, duplicate=True), False

            active_policies = db.execute(
                select(Policy).where(Policy.is_active.is_(True))
            ).scalars().all()
            policy_version = active_policies[0].version if active_policies else "1.0.0"

            resolved_key = idempotency_key or f"audit-{call_id}-{uuid4().hex[:12]}"
            run = AuditRun(
                id=f"audit_{uuid4().hex[:16]}",
                call_id=call_id,
                idempotency_key=resolved_key,
                status="PENDING",
                policy_version=policy_version,
                model_version=self.model_version,
            )
            db.add(run)
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                winner = self._find_by_idempotency(db, resolved_key)
                if winner is not None:
                    return to_audit_detail(winner, duplicate=True), False
                raise

            created = self._load_audit_run(db, run.id)
            assert created is not None
            return to_audit_detail(created, duplicate=False), True

    def recover_interrupted_runs(self) -> list[str]:
        """Reset interrupted PROCESSING runs/transcriptions back to PENDING and return pending run IDs."""
        with self.session_factory() as db:
            interrupted_runs = db.execute(
                select(AuditRun).where(AuditRun.status == "PROCESSING")
            ).scalars().all()
            for run in interrupted_runs:
                run.status = "PENDING"
                run.worker_id = None
                run.error_message = "Recovered after worker interruption."

            interrupted_calls = db.execute(
                select(Call).where(Call.transcription_status == "PROCESSING")
            ).scalars().all()
            for call in interrupted_calls:
                call.transcription_status = "PENDING"

            db.commit()
            pending_ids = [
                r.id
                for r in db.execute(
                    select(AuditRun).where(AuditRun.status == "PENDING").order_by(AuditRun.created_at.asc())
                )
                .scalars()
                .all()
            ]
            if interrupted_runs or interrupted_calls:
                logger.warning(
                    "Recovered %s interrupted audit run(s) and %s transcription(s)",
                    len(interrupted_runs),
                    len(interrupted_calls),
                )
            return pending_ids

    def _claim_run(self, audit_run_id: str, worker_id: str) -> bool:
        """Atomically claim a PENDING or FAILED run so only one worker executes it."""
        with self.session_factory() as db:
            stmt = (
                update(AuditRun)
                .where(
                    AuditRun.id == audit_run_id,
                    AuditRun.status.in_(["PENDING", "FAILED"]),
                )
                .values(
                    status="PROCESSING",
                    worker_id=worker_id,
                    started_at=_utc_now(),
                    attempt_count=AuditRun.attempt_count + 1,
                )
            )
            res = db.execute(stmt)
            if res.rowcount == 1:
                run = db.get(AuditRun, audit_run_id)
                if run is not None:
                    call = db.get(Call, run.call_id)
                    if call is not None:
                        call.status = "PROCESSING"
                db.commit()
                return True
            db.rollback()
            return False

    async def execute_audit_run(
        self,
        audit_run_id: str,
        worker_id: str = "inline-worker",
    ) -> AuditRunDetailOut:
        """Claim and execute an audit run with bounded concurrency and atomic persistence."""
        claimed = self._claim_run(audit_run_id, worker_id)
        if not claimed:
            with self.session_factory() as db:
                existing = self._load_audit_run(db, audit_run_id)
                if existing is None:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"AuditRun '{audit_run_id}' not found.",
                    )
                return to_audit_detail(existing, duplicate=True)

        async with self.audit_semaphore:
            try:
                return await asyncio.wait_for(
                    self._run_pipeline(audit_run_id),
                    timeout=self.processing_timeout_seconds,
                )
            except Exception as exc:
                logger.exception(
                    "Audit run failed unexpectedly",
                    extra={"audit_run_id": audit_run_id, "status": "FAILED"},
                )
                with self.session_factory() as db:
                    run = db.get(AuditRun, audit_run_id)
                    if run is not None:
                        run.status = "FAILED"
                        run.error_message = f"{type(exc).__name__}: {str(exc)[:300]}"
                        run.completed_at = _utc_now()
                        call = db.get(Call, run.call_id)
                        if call is not None:
                            call.status = "FAILED"
                        db.commit()
                    failed = self._load_audit_run(db, audit_run_id)
                    assert failed is not None
                    return to_audit_detail(failed)

    async def _run_pipeline(self, audit_run_id: str) -> AuditRunDetailOut:
        with self.session_factory() as db:
            run = db.get(AuditRun, audit_run_id)
            if run is None:
                raise ValueError(f"AuditRun '{audit_run_id}' disappeared.")
            call = db.execute(
                select(Call)
                .options(selectinload(Call.segments))
                .where(Call.id == run.call_id)
            ).scalar_one()
            needs_transcription = bool(
                call.audio_path
                and not call.segments
                and call.transcription_status in ("PENDING", "FAILED", "NOT_REQUIRED")
            )
            call_id = call.id

        if needs_transcription and self.speech_service is not None:
            await self.speech_service.transcribe_call(call_id)

        with self.session_factory() as db:
            run = db.get(AuditRun, audit_run_id)
            if run is None:
                raise ValueError(f"AuditRun '{audit_run_id}' disappeared.")
            call = db.execute(
                select(Call)
                .options(selectinload(Call.segments))
                .where(Call.id == run.call_id)
            ).scalar_one()

            if call.transcription_status == "FAILED":
                run.status = "FAILED"
                run.error_message = f"Audio transcription failed: {call.transcription_error or 'unknown error'}"
                run.completed_at = _utc_now()
                call.status = "FAILED"
                db.commit()
                failed = self._load_audit_run(db, run.id)
                assert failed is not None
                return to_audit_detail(failed)

            active_policies = db.execute(
                select(Policy).where(Policy.is_active.is_(True))
            ).scalars().all()
            segments_snapshot = list(call.segments)
            policies_snapshot = list(active_policies)
            policy_version = run.policy_version
            policy_weights = {p.policy_code: p.weight for p in policies_snapshot}

        # 1. Semantic AI analysis (async, bounded, replaceable)
        ai_result = await self.auditor.analyze_call(segments_snapshot, policies_snapshot)

        # 2. Deterministic safety invariant verification (independent of LLM)
        evaluation = evaluate_invariants(
            segments=segments_snapshot,
            policy_version=policy_version,
            ai_result=ai_result,
        )

        # 3. Mathematical risk scoring + critical override
        all_candidates = evaluation.deterministic_violations + evaluation.verified_ai_violations
        risk = calculate_risk(
            violations=all_candidates,
            invariant_outcomes=evaluation.invariant_outcomes,
            policy_weights=policy_weights,
        )

        # 4. Determine honest compliance outcome
        has_fail = any(inv.status == "FAIL" for inv in evaluation.invariant_outcomes) or bool(
            risk.deduplicated_violations
        )
        has_unknown = any(inv.status == "UNKNOWN" for inv in evaluation.invariant_outcomes)
        has_review = any(inv.status == "REQUIRES_REVIEW" for inv in evaluation.invariant_outcomes)

        if has_fail:
            compliance_outcome = "FAIL"
            call_final_status = "AUDITED"
        elif not segments_snapshot or has_unknown:
            compliance_outcome = "UNKNOWN"
            call_final_status = "REQUIRES_REVIEW"
        elif has_review or ai_result.status != "COMPLETED" or (
            ai_result.payload and ai_result.payload.requires_human_review
        ):
            compliance_outcome = "REQUIRES_REVIEW"
            call_final_status = "REQUIRES_REVIEW"
        else:
            compliance_outcome = "PASS"
            call_final_status = "AUDITED"

        ai_note = (
            f"AI({ai_result.model_version})={ai_result.status}"
            if ai_result.status == "COMPLETED"
            else f"AI({ai_result.model_version})={ai_result.status}: {ai_result.error_message}"
        )
        ai_summary = ai_result.payload.summary if ai_result.payload else ai_note
        summary_text = (
            f"[{compliance_outcome}] Risk={risk.final_score}/100 ({risk.risk_level}, raw={risk.raw_score}). "
            f"{ai_summary}"
        )

        # 5. Transactional persistence of full audit report
        with self.session_factory() as db:
            run = db.get(AuditRun, audit_run_id)
            assert run is not None
            call = db.get(Call, run.call_id)
            assert call is not None

            for sv in risk.deduplicated_violations:
                v = sv.violation
                db.add(
                    Violation(
                        audit_run_id=run.id,
                        call_id=call.id,
                        policy_code=v.policy_code,
                        category=v.category,
                        severity=v.severity,
                        explanation=v.explanation,
                        evidence_quote=v.evidence_quote,
                        timestamp_seconds=v.timestamp_seconds,
                        heuristic_confidence=sv.heuristic_confidence,
                        calibrated_confidence=sv.calibrated_confidence,
                        confidence_source=sv.confidence_source,
                        recommended_action=v.recommended_action,
                        source=v.source,
                    )
                )

            for inv in evaluation.invariant_outcomes:
                db.add(
                    InvariantResult(
                        audit_run_id=run.id,
                        call_id=call.id,
                        invariant_id=inv.invariant_id,
                        name=inv.name,
                        status=inv.status,
                        critical=inv.critical,
                        rationale=inv.rationale,
                        policy_version=inv.policy_version,
                        evidence_refs_json=inv.evidence_refs,
                    )
                )

            for ev in evaluation.evidence_records:
                db.add(
                    EvidenceRecord(
                        audit_run_id=run.id,
                        call_id=call.id,
                        segment_index=ev.segment_index,
                        quote=ev.quote,
                        start_time=ev.start_time,
                        end_time=ev.end_time,
                        evidence_hash=ev.evidence_hash,
                        verified_in_transcript=ev.verified_in_transcript,
                    )
                )

            if evaluation.escalation_required or risk.critical_override_applied:
                reason = "; ".join(evaluation.escalation_reasons) or (
                    f"Critical risk threshold override ({risk.final_score}/100)"
                )
                db.add(
                    EscalationRecord(
                        audit_run_id=run.id,
                        call_id=call.id,
                        reason=reason,
                        severity="Critical",
                        status="OPEN",
                        triggered_by_invariants_json=evaluation.triggered_invariants,
                    )
                )

            run.status = "COMPLETED"
            run.model_version = ai_result.model_version
            run.risk_score = risk.final_score
            run.risk_level = risk.risk_level
            run.compliance_outcome = compliance_outcome
            run.escalation_required = evaluation.escalation_required or risk.critical_override_applied
            run.summary = summary_text
            run.error_message = None if ai_result.status == "COMPLETED" else ai_note
            run.completed_at = _utc_now()
            call.status = call_final_status

            db.commit()
            completed = self._load_audit_run(db, run.id)
            assert completed is not None
            logger.info(
                "Audit run completed",
                extra={
                    "call_id": call.id,
                    "audit_run_id": run.id,
                    "status": compliance_outcome,
                },
            )
            return to_audit_detail(completed, duplicate=False)
