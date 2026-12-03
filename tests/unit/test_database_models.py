"""Unit tests for SQLAlchemy models, constraints, and policy seeding."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database.models import Call, Policy, TranscriptSegment
from app.database.seed import seed_default_policies


def test_default_policies_seeded_idempotently(db_session: Session) -> None:
    count_before = db_session.execute(select(func.count(Policy.id))).scalar_one()
    assert count_before == 7

    seed_default_policies(db_session)
    db_session.commit()
    count_after = db_session.execute(select(func.count(Policy.id))).scalar_one()
    assert count_after == 7


def test_call_unique_idempotency_key_and_cascade_delete(db_session: Session) -> None:
    c1 = Call(
        id="call_unit_1",
        idempotency_key="idem-unit-1",
        source_type="transcript",
        status="INGESTED",
    )
    c1.segments.append(
        TranscriptSegment(segment_index=0, speaker="agent", text="Hello there")
    )
    db_session.add(c1)
    db_session.commit()

    c2 = Call(
        id="call_unit_2",
        idempotency_key="idem-unit-1",
        source_type="transcript",
        status="INGESTED",
    )
    db_session.add(c2)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    loaded = db_session.get(Call, "call_unit_1")
    assert loaded is not None
    assert loaded.created_at is not None
    db_session.delete(loaded)
    db_session.commit()

    seg_count = db_session.execute(select(func.count(TranscriptSegment.id))).scalar_one()
    assert seg_count == 0
