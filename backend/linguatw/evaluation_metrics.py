"""Model-free scoring helpers for the LinguaTW evaluation runner.

The conventions implemented here are documented in ``docs/EVALUATION_PROTOCOL.md``:
CER/WER tokenization for Chinese and mixed-script text, character n-gram F-score
(chrF) for downstream translation, and simple nearest-rank summaries. Nothing
in this module loads a model, touches the filesystem, or performs network I/O.
"""

from __future__ import annotations

import math
import statistics
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any


def _is_han(ch: str) -> bool:
    code = ord(ch)
    return (
        0x3400 <= code <= 0x4DBF
        or 0x4E00 <= code <= 0x9FFF
        or 0xF900 <= code <= 0xFAFF
        or 0x20000 <= code <= 0x2A6DF
        or 0x2A700 <= code <= 0x2EBEF
        or 0x2F800 <= code <= 0x2FA1F
        or 0x30000 <= code <= 0x323AF
    )


def _clean_for_cer(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return "".join(ch for ch in normalized if unicodedata.category(ch)[0] in ("L", "N"))


def cer_tokens(text: str) -> list[str]:
    """Return character-level tokens: NFKC, casefolded letters/numbers only.

    Unicode punctuation, symbols, control characters, and whitespace are
    removed before every remaining character is counted as one token.
    """

    return list(_clean_for_cer(text))


def wer_tokens(text: str) -> list[str]:
    """Return word-level tokens with each Han character counted separately.

    NFKC + casefold are applied first. Han ideographs become one token each;
    contiguous runs of other Unicode letters/digits become one token; all
    other characters separate tokens.
    """

    normalized = unicodedata.normalize("NFKC", text).casefold()
    tokens: list[str] = []
    buffer: list[str] = []

    def flush() -> None:
        if buffer:
            tokens.append("".join(buffer))
            buffer.clear()

    for ch in normalized:
        if _is_han(ch):
            flush()
            tokens.append(ch)
        elif unicodedata.category(ch)[0] in ("L", "N"):
            buffer.append(ch)
        else:
            flush()
    flush()
    return tokens


def edit_distance(reference: Sequence[str], hypothesis: Sequence[str]) -> int:
    """Levenshtein edit distance with unit insertion/deletion/substitution cost."""

    if reference == hypothesis:
        return 0
    if not reference:
        return len(hypothesis)
    if not hypothesis:
        return len(reference)
    previous = list(range(len(hypothesis) + 1))
    for i, ref_token in enumerate(reference, start=1):
        current = [i]
        for j, hyp_token in enumerate(hypothesis, start=1):
            substitution = previous[j - 1] + (0 if ref_token == hyp_token else 1)
            current.append(min(current[j - 1] + 1, previous[j] + 1, substitution))
        previous = current
    return previous[-1]


@dataclass(frozen=True)
class ItemAccuracy:
    """Accuracy measurements for one successful recognition response."""

    cer: float | None
    wer: float | None
    cer_errors: int
    cer_reference_tokens: int
    wer_errors: int
    wer_reference_tokens: int
    exact_match: bool
    reference_empty: bool
    hypothesis_empty: bool

    @property
    def empty_reference_nonempty_output(self) -> bool:
        return self.reference_empty and not self.hypothesis_empty


def score_transcript(reference: str, hypothesis: str) -> ItemAccuracy:
    """Score one ASR hypothesis against its reference transcript.

    CER and WER are ``None`` when the normalized reference has no tokens
    (silence clips); callers track empty-reference activation separately.
    """

    cer_ref = cer_tokens(reference)
    cer_hyp = cer_tokens(hypothesis)
    wer_ref = wer_tokens(reference)
    wer_hyp = wer_tokens(hypothesis)
    cer_errors = edit_distance(cer_ref, cer_hyp)
    wer_errors = edit_distance(wer_ref, wer_hyp)
    reference_empty = not cer_ref
    hypothesis_empty = not cer_hyp
    return ItemAccuracy(
        cer=None if reference_empty else cer_errors / len(cer_ref),
        wer=None if not wer_ref else wer_errors / len(wer_ref),
        cer_errors=cer_errors,
        cer_reference_tokens=len(cer_ref),
        wer_errors=wer_errors,
        wer_reference_tokens=len(wer_ref),
        exact_match=cer_ref == cer_hyp,
        reference_empty=reference_empty,
        hypothesis_empty=hypothesis_empty,
    )


def _chrf_normalize(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    cleaned = [
        " " if unicodedata.category(ch)[0] in ("P", "S", "C", "Z") else ch
        for ch in normalized
    ]
    return " ".join("".join(cleaned).split())


def _ngram_counts(text: str, n: int) -> Counter[str]:
    if len(text) < n:
        return Counter()
    return Counter(text[index : index + n] for index in range(len(text) - n + 1))


def chrf_score(
    reference: str,
    hypothesis: str,
    *,
    max_n: int = 6,
    beta: float = 2.0,
) -> float:
    """Character n-gram F-score (0-100) with per-order averaging.

    Normalization: NFKC, casefold, punctuation/symbols/control characters
    replaced by spaces, whitespace collapsed. For each n in ``1..max_n`` the
    multiset n-gram precision and recall are combined with ``F_beta``; the
    final score is ``100 * mean(F_n)`` over orders with at least one n-gram in
    either text. Identical normalized texts score 100 and empty-vs-nonempty
    pairs score 0.
    """

    if max_n < 1:
        raise ValueError("max_n must be >= 1")
    if beta <= 0:
        raise ValueError("beta must be > 0")
    ref_norm = _chrf_normalize(reference)
    hyp_norm = _chrf_normalize(hypothesis)
    if not ref_norm and not hyp_norm:
        return 100.0
    if not ref_norm or not hyp_norm:
        return 0.0
    beta_sq = beta * beta
    order_scores: list[float] = []
    for n in range(1, max_n + 1):
        ref_counts = _ngram_counts(ref_norm, n)
        hyp_counts = _ngram_counts(hyp_norm, n)
        ref_total = sum(ref_counts.values())
        hyp_total = sum(hyp_counts.values())
        if ref_total == 0 and hyp_total == 0:
            continue
        if ref_total == 0 or hyp_total == 0:
            order_scores.append(0.0)
            continue
        overlap = sum((ref_counts & hyp_counts).values())
        precision = overlap / hyp_total
        recall = overlap / ref_total
        if precision == 0.0 or recall == 0.0:
            order_scores.append(0.0)
        else:
            order_scores.append(
                (1.0 + beta_sq) * precision * recall / (beta_sq * precision + recall)
            )
    if not order_scores:
        return 100.0
    return 100.0 * sum(order_scores) / len(order_scores)


def round_metric(value: float | None, digits: int = 4) -> float | None:
    if value is None:
        return None
    return round(float(value), digits)


def summarize_accuracy(
    scores: Sequence[ItemAccuracy],
    chrf_scores: Sequence[float] = (),
) -> dict[str, Any]:
    """Aggregate item accuracy into pooled and mean rates (0..1 proportions)."""

    total_items = len(scores)
    reference_items = [score for score in scores if not score.reference_empty]
    empty_reference = [score for score in scores if score.reference_empty]
    cer_errors = sum(score.cer_errors for score in reference_items)
    cer_reference_tokens = sum(score.cer_reference_tokens for score in reference_items)
    wer_errors = sum(score.wer_errors for score in reference_items)
    wer_reference_tokens = sum(score.wer_reference_tokens for score in reference_items)
    exact_matches = sum(1 for score in scores if score.exact_match)
    per_item_cer = [score.cer for score in reference_items if score.cer is not None]
    per_item_wer = [score.wer for score in reference_items if score.wer is not None]
    empty_nonempty = sum(1 for score in empty_reference if score.empty_reference_nonempty_output)
    chrf_values = list(chrf_scores)
    return {
        "items": total_items,
        "exact_matches": exact_matches,
        "exact_match_rate": round_metric(exact_matches / total_items) if total_items else None,
        "reference_chars": cer_reference_tokens,
        "cer": round_metric(cer_errors / cer_reference_tokens) if cer_reference_tokens else None,
        "mean_cer": round_metric(statistics.fmean(per_item_cer)) if per_item_cer else None,
        "reference_words": wer_reference_tokens,
        "wer": round_metric(wer_errors / wer_reference_tokens) if wer_reference_tokens else None,
        "mean_wer": round_metric(statistics.fmean(per_item_wer)) if per_item_wer else None,
        "empty_reference_items": len(empty_reference),
        "empty_reference_nonempty_outputs": empty_nonempty,
        "empty_reference_activation_rate": (
            round_metric(empty_nonempty / len(empty_reference)) if empty_reference else None
        ),
        "translation_chrf_items": len(chrf_values),
        "translation_chrf": round_metric(statistics.fmean(chrf_values)) if chrf_values else None,
    }


def percentile_nearest_rank(values: Sequence[float], percentile: float) -> float:
    """Nearest-rank percentile (matching the convention used in docs/EVALS.md)."""

    if not values:
        raise ValueError("values must not be empty")
    if not 0.0 < percentile <= 100.0:
        raise ValueError("percentile must be in (0, 100]")
    ordered = sorted(values)
    rank = math.ceil(percentile / 100.0 * len(ordered))
    index = min(max(rank - 1, 0), len(ordered) - 1)
    return ordered[index]


def summarize_values(values: Sequence[float], digits: int = 2) -> dict[str, Any] | None:
    if not values:
        return None
    ordered = sorted(values)
    return {
        "n": len(ordered),
        "mean": round(statistics.fmean(ordered), digits),
        "median": round(statistics.median(ordered), digits),
        "p95": round(percentile_nearest_rank(ordered, 95.0), digits),
        "min": round(ordered[0], digits),
        "max": round(ordered[-1], digits),
    }
