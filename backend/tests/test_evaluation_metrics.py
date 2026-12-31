"""Deterministic tests for model-free evaluation metric helpers."""

from __future__ import annotations

import pytest

from linguatw.evaluation_metrics import (
    cer_tokens,
    chrf_score,
    edit_distance,
    percentile_nearest_rank,
    score_transcript,
    summarize_accuracy,
    summarize_values,
    wer_tokens,
)


def test_cer_tokens_removes_punctuation_whitespace_and_casefolds() -> None:
    assert cer_tokens("Hello, 世界！ 123") == list("hello世界123")
    assert cer_tokens("  ，。！？ ") == []
    assert cer_tokens("ＡＢＣ１２３") == list("abc123")


def test_wer_tokens_counts_han_per_character_and_latin_runs_as_words() -> None:
    assert wer_tokens("台北101，Hello world!") == ["台", "北", "101", "hello", "world"]
    assert wer_tokens("我用 iPhone 16 拍照") == ["我", "用", "iphone", "16", "拍", "照"]
    assert wer_tokens("  ,. ") == []


def test_edit_distance_handles_basic_and_empty_cases() -> None:
    assert edit_distance(list("kitten"), list("sitting")) == 3
    assert edit_distance([], []) == 0
    assert edit_distance([], ["a", "b"]) == 2
    assert edit_distance(["a"], []) == 1
    assert edit_distance(["a", "b"], ["a", "b"]) == 0


def test_score_transcript_chinese_cer_and_wer() -> None:
    score = score_transcript("你好世界", "你好是界")
    assert score.cer == pytest.approx(0.25)
    assert score.wer == pytest.approx(0.25)
    assert score.cer_errors == 1
    assert score.cer_reference_tokens == 4
    assert score.wer_errors == 1
    assert score.wer_reference_tokens == 4
    assert score.exact_match is False
    assert score.reference_empty is False
    assert score.hypothesis_empty is False


def test_score_transcript_applies_normalization_before_exact_match() -> None:
    score = score_transcript("你好，世界！", " 你好世界 ")
    assert score.cer == 0.0
    assert score.wer == 0.0
    assert score.exact_match is True


def test_score_transcript_mixed_script_tokenization() -> None:
    score = score_transcript("我用 iPhone 16 拍照", "我用 iphone 十七 拍照")
    assert score.cer == pytest.approx(2 / 12)
    assert score.wer == pytest.approx(2 / 6)
    assert score.cer_reference_tokens == 12
    assert score.wer_reference_tokens == 6


def test_score_transcript_empty_reference_silence_conventions() -> None:
    silent = score_transcript("", "")
    assert silent.cer is None
    assert silent.wer is None
    assert silent.cer_errors == 0
    assert silent.cer_reference_tokens == 0
    assert silent.exact_match is True
    assert silent.reference_empty is True
    assert silent.hypothesis_empty is True
    assert silent.empty_reference_nonempty_output is False

    hallucinated = score_transcript("  ，", "嗯")
    assert hallucinated.cer is None
    assert hallucinated.wer is None
    assert hallucinated.exact_match is False
    assert hallucinated.reference_empty is True
    assert hallucinated.hypothesis_empty is False
    assert hallucinated.empty_reference_nonempty_output is True


def test_summarize_accuracy_pooled_vs_mean_and_empty_reference_activation() -> None:
    scores = [
        score_transcript("你好世界", "你好是界"),
        score_transcript("再見", "再見"),
        score_transcript("", "嗯"),
    ]
    summary = summarize_accuracy(scores, [80.0, 100.0])
    assert summary["items"] == 3
    assert summary["exact_matches"] == 1
    assert summary["exact_match_rate"] == pytest.approx(1 / 3, abs=1e-4)
    assert summary["reference_chars"] == 6
    assert summary["cer"] == pytest.approx(1 / 6, abs=1e-4)
    assert summary["mean_cer"] == pytest.approx(0.125)
    assert summary["reference_words"] == 6
    assert summary["wer"] == pytest.approx(1 / 6, abs=1e-4)
    assert summary["mean_wer"] == pytest.approx(0.125)
    assert summary["empty_reference_items"] == 1
    assert summary["empty_reference_nonempty_outputs"] == 1
    assert summary["empty_reference_activation_rate"] == 1.0
    assert summary["translation_chrf_items"] == 2
    assert summary["translation_chrf"] == 90.0


def test_summarize_accuracy_with_no_items_returns_null_rates() -> None:
    summary = summarize_accuracy([])
    assert summary["items"] == 0
    assert summary["cer"] is None
    assert summary["wer"] is None
    assert summary["exact_match_rate"] is None
    assert summary["empty_reference_activation_rate"] is None
    assert summary["translation_chrf"] is None


def test_chrf_identical_empty_and_disjoint_pairs() -> None:
    assert chrf_score("你好世界", "你好世界") == 100.0
    assert chrf_score("", "") == 100.0
    assert chrf_score("你好", "再見") == 0.0
    assert chrf_score("", "abc") == 0.0
    assert chrf_score("abc", "") == 0.0


def test_chrf_normalizes_case_punctuation_and_whitespace() -> None:
    assert chrf_score("Hello, 世界！", "hello 世界") == 100.0
    assert chrf_score("Hello   WORLD", "hello world") == 100.0


def test_chrf_known_short_value_and_ordering() -> None:
    # n=1: "ab" vs "ac" gives P=R=0.5 and F_beta(beta=2)=0.5; n=2 has zero overlap.
    assert chrf_score("ab", "ac") == pytest.approx(25.0)
    close = chrf_score("hello world", "hello there")
    far = chrf_score("hello world", "completely unrelated")
    assert 0.0 < far < close < 100.0
    assert chrf_score("ab", "ab") == 100.0


def test_chrf_rejects_invalid_parameters() -> None:
    with pytest.raises(ValueError):
        chrf_score("a", "a", max_n=0)
    with pytest.raises(ValueError):
        chrf_score("a", "a", beta=0.0)


def test_percentile_nearest_rank_and_invalid_inputs() -> None:
    values = [5, 1, 4, 2, 3]
    assert percentile_nearest_rank(values, 25) == 2.0
    assert percentile_nearest_rank(values, 50) == 3.0
    assert percentile_nearest_rank(values, 95) == 5.0
    assert percentile_nearest_rank(values, 100) == 5.0
    with pytest.raises(ValueError):
        percentile_nearest_rank([], 50)
    with pytest.raises(ValueError):
        percentile_nearest_rank(values, 0)
    with pytest.raises(ValueError):
        percentile_nearest_rank(values, 101)


def test_summarize_values_returns_basic_statistics_and_none_for_empty() -> None:
    summary = summarize_values([10.0, 20.0, 30.0, 40.0])
    assert summary == {
        "n": 4,
        "mean": 25.0,
        "median": 25.0,
        "p95": 40.0,
        "min": 10.0,
        "max": 40.0,
    }
    assert summarize_values([]) is None
