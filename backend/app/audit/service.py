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
    FraudFinding,
    InvariantResult,
    Policy,
    ProcessingJob,
    Violation,
)
from app.fraud.detector import evaluate_fraud_signals
from app.intelligence.base import SafetyAuditor
from app.jobs.tracker import (
    compute_eta_metrics,
    estimate_historical_audit_seconds,
    estimate_historical_rtf,
    get_or_create_job_for_call,
    mark_job_failed,
    mark_job_queued,
)
from app.risk.calculator import calculate_fraud_risk, calculate_risk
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
        fraud_risk_score=run.fraud_risk_score,
        fraud_risk_level=run.fraud_risk_level,
        policy_violation_score=run.policy_violation_score,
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
        fraud_findings=run.fraud_findings,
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
        processing_timeout_seconds: float = 180.0,
        max_attempts: int = 3,
    ) -> None:
        self.session_factory = session_factory
        self.auditor = auditor
        self.model_version = model_version
        self.speech_service = speech_service
        self.audit_semaphore = audit_semaphore or asyncio.Semaphore(4)
        self.processing_timeout_seconds = processing_timeout_seconds
        self.max_attempts = max_attempts

    def _load_audit_run(self, db: Session, audit_run_id: str) -> AuditRun | None:
        stmt = (
            select(AuditRun)
            .options(
                selectinload(AuditRun.violations),
                selectinload(AuditRun.fraud_findings),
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
                selectinload(AuditRun.fraud_findings),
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
                    selectinload(AuditRun.fraud_findings),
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
                select(Policy)
                .where(Policy.is_active.is_(True))
                .order_by(Policy.version.desc(), Policy.id.desc())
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
                db.flush()
                mark_job_queued(
                    db,
                    call,
                    audit_run_id=run.id,
                    max_attempts=self.max_attempts,
                )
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

    def prepare_retry_for_call(self, call_id: str) -> tuple[AuditRunDetailOut, bool]:
        """Safely prepare a retry for a failed/stuck call, preserving valid transcripts when complete."""
        with self.session_factory() as db:
            call = db.execute(
                select(Call)
                .options(selectinload(Call.segments), selectinload(Call.processing_jobs))
                .where(Call.id == call_id)
            ).scalar_one_or_none()
            if call is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Call '{call_id}' not found.",
                )

            # Avoid duplicate active retry if already in flight
            active_run = db.execute(
                select(AuditRun)
                .where(
                    AuditRun.call_id == call_id,
                    AuditRun.status.in_(["PENDING", "PROCESSING"]),
                )
                .order_by(AuditRun.created_at.desc())
            ).scalars().first()
            if active_run is not None:
                loaded = self._load_audit_run(db, active_run.id)
                assert loaded is not None
                return to_audit_detail(loaded, duplicate=True), False

            if call.audio_path and (
                call.transcription_status in ("FAILED", "PROCESSING", "PENDING")
                or (call.transcription_status == "COMPLETED" and not call.segments)
            ):
                call.transcription_status = "PENDING"
                call.transcription_error = None
                call.status = "INGESTED"
            elif call.source_type == "audio" and call.transcription_status == "COMPLETED":
                call.status = "TRANSCRIBED"
            else:
                call.status = "INGESTED"
            db.commit()

        return self.create_or_get_audit_run(call_id=call_id)

    def recover_interrupted_runs(self) -> list[str]:
        """Reset interrupted PROCESSING runs/transcriptions/jobs back to QUEUED/PENDING and return run IDs."""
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
                call.status = "INGESTED"

            interrupted_auditing_calls = db.execute(
                select(Call).where(Call.status.in_(["PROCESSING", "AUDITING", "TRANSCRIBING"]))
            ).scalars().all()
            for call in interrupted_auditing_calls:
                if call.transcription_status in ("COMPLETED", "NOT_REQUIRED"):
                    call.status = "TRANSCRIBED" if call.source_type == "audio" else "INGESTED"
                else:
                    call.status = "INGESTED"

            interrupted_jobs = db.execute(
                select(ProcessingJob).where(
                    ProcessingJob.stage.in_(["QUEUED", "TRANSCRIBING", "TRANSCRIBED", "AUDITING"]),
                )
            ).scalars().all()
            for job in interrupted_jobs:
                job.stage = "QUEUED"
                job.status = "PENDING"
                job.worker_id = None
                job.error_stage = None
                job.error_message = "Recovered after worker restart; re-queued."

            db.commit()
            pending_ids = [
                r.id
                for r in db.execute(
                    select(AuditRun).where(AuditRun.status == "PENDING").order_by(AuditRun.created_at.asc())
                )
                .scalars()
                .all()
            ]
            if interrupted_runs or interrupted_calls or interrupted_jobs:
                logger.warning(
                    "Recovered %s interrupted audit run(s), %s transcription(s), and %s processing job(s)",
                    len(interrupted_runs),
                    len(interrupted_calls),
                    len(interrupted_jobs),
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
                        needs_stt = bool(
                            call.audio_path
                            and call.transcription_status in ("PENDING", "FAILED")
                        )
                        call.status = "TRANSCRIBING" if needs_stt else "AUDITING"
                        job = get_or_create_job_for_call(
                            db,
                            call,
                            audit_run_id=run.id,
                            max_attempts=self.max_attempts,
                        )
                        job.status = "RUNNING"
                        job.worker_id = worker_id
                        job.started_at = job.started_at or _utc_now()
                        job.attempt_count = (job.attempt_count or 0) + 1
                        job.error_stage = None
                        job.error_message = None
                        job.completed_at = None
                        job.stage = "QUEUED" if needs_stt else "AUDITING"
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
                return await self._run_pipeline(audit_run_id)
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
                            if call.transcription_status == "PROCESSING":
                                call.transcription_status = "FAILED"
                                call.transcription_error = run.error_message
                            fail_stage = (
                                "TRANSCRIBING"
                                if call.transcription_status == "FAILED"
                                else "AUDITING"
                            )
                            call.status = (
                                "TRANSCRIPTION_FAILED"
                                if call.transcription_status == "FAILED"
                                else "AUDIT_FAILED"
                            )
                            mark_job_failed(
                                db,
                                call.id,
                                error_stage=fail_stage,
                                error_message=run.error_message,
                            )
                        db.commit()
                    failed = self._load_audit_run(db, audit_run_id)
                    assert failed is not None
                    return to_audit_detail(failed)

    def _update_audit_progress(self, call_id: str, is_audio: bool, audit_pct: float) -> None:
        base = 75.0 if is_audio else 15.0
        span = 25.0 if is_audio else 85.0
        overall = round(base + span * (audit_pct / 100.0), 1)
        with self.session_factory() as db:
            job = (
                db.execute(
                    select(ProcessingJob)
                    .where(ProcessingJob.call_id == call_id)
                    .order_by(ProcessingJob.created_at.desc())
                )
                .scalars()
                .first()
            )
            if job is None:
                return
            now = _utc_now()
            job.stage = "AUDITING"
            job.status = "RUNNING"
            job.audit_started_at = job.audit_started_at or now
            job.audit_progress_pct = round(audit_pct, 1)
            job.progress_pct = overall
            hist_audit = estimate_historical_audit_seconds(db)
            hist_rtf = estimate_historical_rtf(db)
            audit_start = job.audit_started_at
            if audit_start.tzinfo is None:
                audit_start = audit_start.replace(tzinfo=now.tzinfo)
            audit_elapsed = max(0.0, (now - audit_start).total_seconds())
            _, est_total, est_rem, est_comp = compute_eta_metrics(
                stage="AUDITING",
                audio_duration_seconds=job.audio_duration_seconds,
                processed_audio_seconds=job.processed_audio_seconds,
                stt_elapsed_seconds=None,
                audit_elapsed_seconds=audit_elapsed,
                historical_rtf=hist_rtf,
                historical_audit_seconds=hist_audit,
                started_at=job.started_at,
            )
            job.estimated_total_seconds = est_total
            job.estimated_remaining_seconds = est_rem
            job.estimated_completion_at = est_comp
            job.updated_at = now
            db.commit()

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
            is_audio = call.source_type == "audio"

        if needs_transcription and self.speech_service is not None:
            # Faster-Whisper enforces its own duration-scaled timeout (max(900s, 1.8x duration + 120s))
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
                call.status = "TRANSCRIPTION_FAILED"
                mark_job_failed(
                    db,
                    call.id,
                    error_stage="TRANSCRIBING",
                    error_message=run.error_message,
                )
                db.commit()
                failed = self._load_audit_run(db, run.id)
                assert failed is not None
                return to_audit_detail(failed)

            call.status = "AUDITING"
            db.commit()

            active_policies = db.execute(
                select(Policy)
                .where(Policy.is_active.is_(True))
                .order_by(Policy.version.desc(), Policy.id.desc())
            ).scalars().all()
            segments_snapshot = list(call.segments)
            policies_snapshot = list(active_policies)
            policy_version = run.policy_version
            policy_weights = {p.policy_code: p.weight for p in policies_snapshot}

        self._update_audit_progress(call_id, is_audio, 15.0)

        async def _execute_audit_analysis():
            # 1. Semantic AI analysis (async, bounded, replaceable)
            ai_res = await self.auditor.analyze_call(segments_snapshot, policies_snapshot)
            self._update_audit_progress(call_id, is_audio, 60.0)

            # 2. Deterministic safety invariant verification (independent of LLM)
            ev = evaluate_invariants(
                segments=segments_snapshot,
                policy_version=policy_version,
                ai_result=ai_res,
            )

            # 3. Context-aware fraud & social engineering detection
            fr_ev = evaluate_fraud_signals(
                segments=segments_snapshot,
                ai_result=ai_res,
            )
            self._update_audit_progress(call_id, is_audio, 85.0)
            return ai_res, ev, fr_ev

        ai_result, evaluation, fraud_eval = await asyncio.wait_for(
            _execute_audit_analysis(),
            timeout=self.processing_timeout_seconds,
        )

        # 4. Separate explainable scoring systems (Policy Score + Fraud Score)
        all_candidates = evaluation.deterministic_violations + evaluation.verified_ai_violations
        risk = calculate_risk(
            violations=all_candidates,
            invariant_outcomes=evaluation.invariant_outcomes,
            policy_weights=policy_weights,
        )
        fraud_risk = calculate_fraud_risk(fraud_eval.findings)

        composite_score = round(max(risk.final_score, fraud_risk.final_score), 2)
        if composite_score >= 75.0 or risk.critical_override_applied or fraud_risk.critical_override_applied:
            composite_level = "Critical"
        elif composite_score >= 45.0:
            composite_level = "High"
        elif composite_score >= 20.0:
            composite_level = "Medium"
        else:
            composite_level = "Low"

        # 5. Determine honest compliance outcome
        has_fail = (
            any(inv.status == "FAIL" for inv in evaluation.invariant_outcomes)
            or bool(risk.deduplicated_violations)
            or fraud_risk.critical_override_applied
        )
        has_unknown = any(inv.status == "UNKNOWN" for inv in evaluation.invariant_outcomes)
        has_review = any(inv.status == "REQUIRES_REVIEW" for inv in evaluation.invariant_outcomes)

        if has_fail:
            compliance_outcome = "FAIL"
            call_final_status = "COMPLETED"
        elif not segments_snapshot or has_unknown:
            compliance_outcome = "UNKNOWN"
            call_final_status = "REQUIRES_REVIEW"
        elif has_review or ai_result.status != "COMPLETED" or (
            ai_result.payload and ai_result.payload.requires_human_review
        ):
            compliance_outcome = "REQUIRES_REVIEW"
            call_final_status = "REQUIRES_REVIEW"
        elif fraud_risk.final_score >= 45.0:
            compliance_outcome = "REQUIRES_REVIEW"
            call_final_status = "REQUIRES_REVIEW"
        else:
            compliance_outcome = "PASS"
            call_final_status = "COMPLETED"

        ai_note = (
            f"AI({ai_result.model_version})={ai_result.status}"
            if ai_result.status == "COMPLETED"
            else f"AI({ai_result.model_version})={ai_result.status}: {ai_result.error_message}"
        )
        ai_summary = ai_result.payload.summary if ai_result.payload else ai_note
        summary_text = (
            f"[{compliance_outcome}] Fraud={fraud_risk.final_score}/100 ({fraud_risk.risk_level}), "
            f"Policy={risk.final_score}/100 ({risk.risk_level}). {ai_summary}"
        )

        # 6. Transactional persistence of full audit + fraud report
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

            for ff in fraud_risk.deduplicated_findings:
                db.add(
                    FraudFinding(
                        audit_run_id=run.id,
                        call_id=call.id,
                        category=ff.category,
                        severity=ff.severity,
                        explanation=ff.explanation,
                        evidence_quote=ff.evidence_quote,
                        speaker=ff.speaker,
                        start_time=ff.start_time,
                        end_time=ff.end_time,
                        confidence=ff.confidence,
                        confidence_source=ff.confidence_source,
                        detection_method=ff.detection_method,
                        recommended_action=ff.recommended_action,
                        related_policy_or_invariant=ff.related_policy_or_invariant,
                        verified_in_transcript=ff.verified_in_transcript,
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

            needs_escalation = (
                evaluation.escalation_required
                or risk.critical_override_applied
                or fraud_risk.critical_override_applied
            )
            if needs_escalation:
                reasons = list(evaluation.escalation_reasons)
                if fraud_risk.critical_override_applied:
                    reasons.append(
                        f"Critical fraud indicators detected ({fraud_risk.final_score}/100): {fraud_eval.context_summary}"
                    )
                reason = "; ".join(reasons) or (
                    f"Critical risk threshold override ({composite_score}/100)"
                )
                merged_inv_triggers = sorted(
                    set(evaluation.triggered_invariants)
                    | ({ "INV-005" } if fraud_risk.critical_override_applied else set())
                )
                # Serialize re-audit escalation check across concurrent transactions on Postgres/SQLite
                db.execute(select(Call.id).where(Call.id == call.id).with_for_update())
                unresolved = db.execute(
                    select(EscalationRecord)
                    .where(
                        EscalationRecord.call_id == call.id,
                        EscalationRecord.status.in_(["OPEN", "ACKNOWLEDGED"]),
                    )
                    .order_by(EscalationRecord.created_at.desc())
                ).scalars().first()
                if unresolved is not None:
                    merged_invariants = sorted(
                        set(unresolved.triggered_by_invariants_json or [])
                        | set(merged_inv_triggers)
                    )
                    unresolved.audit_run_id = run.id
                    unresolved.reason = reason
                    unresolved.triggered_by_invariants_json = merged_invariants
                else:
                    db.add(
                        EscalationRecord(
                            audit_run_id=run.id,
                            call_id=call.id,
                            reason=reason,
                            severity="Critical",
                            status="OPEN",
                            triggered_by_invariants_json=merged_inv_triggers,
                        )
                    )

            run.status = "COMPLETED"
            run.model_version = ai_result.model_version
            run.risk_score = composite_score
            run.risk_level = composite_level
            run.fraud_risk_score = fraud_risk.final_score
            run.fraud_risk_level = fraud_risk.risk_level
            run.policy_violation_score = risk.final_score
            run.compliance_outcome = compliance_outcome
            run.escalation_required = needs_escalation
            run.summary = summary_text
            run.error_message = None if ai_result.status == "COMPLETED" else ai_note
            run.completed_at = _utc_now()
            call.status = call_final_status

            done_job = get_or_create_job_for_call(
                db,
                call,
                audit_run_id=run.id,
                max_attempts=self.max_attempts,
            )
            now_complete = _utc_now()
            done_job.stage = "COMPLETED"
            done_job.status = "COMPLETED"
            done_job.progress_pct = 100.0
            if call.source_type == "audio":
                done_job.transcription_progress_pct = 100.0
            done_job.audit_progress_pct = 100.0
            done_job.estimated_remaining_seconds = 0.0
            done_job.estimated_completion_at = now_complete
            done_job.completed_at = now_complete
            done_job.error_stage = None
            done_job.error_message = None
            done_job.updated_at = now_complete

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
