"""Evidence matching and SHA-256 verification against call transcript segments."""

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass

_WS_RE = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    """Collapse whitespace and lowercase for deterministic substring matching."""
    return _WS_RE.sub(" ", text).strip().lower()


def compute_evidence_hash(segment_index: int | None, quote: str) -> str:
    """Compute stable SHA-256 hash for an evidence quote and segment position."""
    payload = f"{segment_index if segment_index is not None else 'none'}:{quote.strip()}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class EvidenceMatch:
    """Result of verifying a quote against stored transcript segments."""

    segment_index: int | None
    quote: str
    start_time: float | None
    end_time: float | None
    evidence_hash: str
    verified_in_transcript: bool


def verify_quote_in_segments(quote: str, segments: Sequence[object]) -> EvidenceMatch:
    """Verify that an evidence quote exists verbatim (or whitespace-normalized) in transcript segments."""
    cleaned_quote = (quote or "").strip()
    norm_quote = normalize_text(cleaned_quote)

    if len(norm_quote) < 3:
        return EvidenceMatch(
            segment_index=None,
            quote=cleaned_quote,
            start_time=None,
            end_time=None,
            evidence_hash=compute_evidence_hash(None, cleaned_quote),
            verified_in_transcript=False,
        )

    for seg in segments:
        seg_text = getattr(seg, "text", "") or ""
        norm_seg = normalize_text(seg_text)
        if norm_quote in norm_seg:
            seg_idx = getattr(seg, "segment_index", None)
            return EvidenceMatch(
                segment_index=seg_idx,
                quote=cleaned_quote,
                start_time=getattr(seg, "start_time", None),
                end_time=getattr(seg, "end_time", None),
                evidence_hash=compute_evidence_hash(seg_idx, cleaned_quote),
                verified_in_transcript=True,
            )

    # Check across adjacent segment boundaries in case quote spans two consecutive turns
    for i in range(len(segments) - 1):
        combined = normalize_text(
            f"{getattr(segments[i], 'text', '')} {getattr(segments[i + 1], 'text', '')}"
        )
        if norm_quote in combined:
            seg_idx = getattr(segments[i], "segment_index", None)
            return EvidenceMatch(
                segment_index=seg_idx,
                quote=cleaned_quote,
                start_time=getattr(segments[i], "start_time", None),
                end_time=getattr(segments[i + 1], "end_time", None),
                evidence_hash=compute_evidence_hash(seg_idx, cleaned_quote),
                verified_in_transcript=True,
            )

    return EvidenceMatch(
        segment_index=None,
        quote=cleaned_quote,
        start_time=None,
        end_time=None,
        evidence_hash=compute_evidence_hash(None, cleaned_quote),
        verified_in_transcript=False,
    )
