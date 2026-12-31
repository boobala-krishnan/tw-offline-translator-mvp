"""Markdown rendering for LinguaTW evaluation reports (standard library only)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def _fmt_rate(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "—"
    return f"{value * 100:.2f}%"


def _fmt_num(value: Any, digits: int = 2, suffix: str = "") -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "—"
    return f"{value:.{digits}f}{suffix}"


def _md_cell(value: Any) -> str:
    text = "—" if value is None else str(value)
    return text.replace("|", "\\|").replace("\n", " ")


def _render_engine(lines: list[str], engine_id: str, engine: Mapping[str, Any]) -> None:
    def add(line: str = "") -> None:
        lines.append(line)

    metadata = engine.get("metadata") or {}
    add(f"## Engine: `{_md_cell(engine_id)}`")
    add()
    add(f"- Name: {_md_cell(metadata.get('name'))}")
    add(
        f"- Runtime: `{_md_cell(metadata.get('runtime'))}` · family: `{_md_cell(metadata.get('family'))}` · "
        f"language: `{_md_cell(metadata.get('language'))}` · script: `{_md_cell(metadata.get('script'))}`"
    )
    add(
        f"- Compressed download: `{_md_cell(metadata.get('download_bytes'))}` bytes "
        f"({_md_cell(metadata.get('download_label'))}) · loaded before run: "
        f"`{_md_cell(engine.get('loaded_before_run'))}`"
    )
    add(
        f"- Storage source: {_md_cell(metadata.get('source'))} · license: "
        f"{_md_cell(metadata.get('license'))}"
    )
    add(f"- RAM note (labelled): {_md_cell(metadata.get('ram_note'))}")
    add()

    accuracy = engine.get("accuracy") or {}
    add("### Accuracy")
    add()
    add("| Metric | Value |")
    add("|---|---|")
    accuracy_rows = [
        ("Successful items", _md_cell(accuracy.get("items"))),
        ("Exact match rate", _fmt_rate(accuracy.get("exact_match_rate"))),
        ("Pooled CER", _fmt_rate(accuracy.get("cer"))),
        ("Mean per-clip CER", _fmt_rate(accuracy.get("mean_cer"))),
        ("Pooled WER", _fmt_rate(accuracy.get("wer"))),
        ("Mean per-clip WER", _fmt_rate(accuracy.get("mean_wer"))),
        ("Reference characters", _md_cell(accuracy.get("reference_chars"))),
        ("Reference words", _md_cell(accuracy.get("reference_words"))),
        ("Empty-reference clips", _md_cell(accuracy.get("empty_reference_items"))),
        (
            "Empty-reference clips with non-empty output",
            _md_cell(accuracy.get("empty_reference_nonempty_outputs")),
        ),
        (
            "Empty-reference activation rate",
            _fmt_rate(accuracy.get("empty_reference_activation_rate")),
        ),
        ("Translation chrF (0-100)", _fmt_num(accuracy.get("translation_chrf"), 2)),
        ("Translation chrF items", _md_cell(accuracy.get("translation_chrf_items"))),
    ]
    for label, value in accuracy_rows:
        add(f"| {label} | {value} |")
    add()

    condition_blocks = engine.get("conditions") or {}
    if condition_blocks:
        add("### Condition-wise accuracy")
        add()
        for axis in sorted(condition_blocks):
            buckets = condition_blocks[axis] or {}
            add(f"**{_md_cell(axis)}**")
            add()
            add(
                "| Value | Successes | Failures | Pooled CER | Pooled WER | Exact match | chrF | "
                "Empty-ref activation |"
            )
            add("|---|---|---|---|---|---|---|---|")
            for value in sorted(buckets):
                bucket = buckets[value] or {}
                cells = [
                    _md_cell(value),
                    _md_cell(bucket.get("items")),
                    _md_cell(bucket.get("failures")),
                    _fmt_rate(bucket.get("cer")),
                    _fmt_rate(bucket.get("wer")),
                    _fmt_rate(bucket.get("exact_match_rate")),
                    _fmt_num(bucket.get("translation_chrf"), 2),
                    _fmt_rate(bucket.get("empty_reference_activation_rate")),
                ]
                add("| " + " | ".join(cells) + " |")
            add()

    latency = engine.get("latency") or {}
    add("### Latency and RTF")
    add()
    first = latency.get("first_request") or {}
    if first:
        if first.get("ok"):
            add(
                f"- First request: OK · wall {_fmt_num(first.get('wall_ms'), 2, ' ms')} · "
                f"server total/asr/translation {_fmt_num(first.get('server_total_ms'), 2, ' ms')} / "
                f"{_fmt_num(first.get('server_asr_ms'), 2, ' ms')} / "
                f"{_fmt_num(first.get('server_translation_ms'), 2, ' ms')} · "
                f"wall RTF {_fmt_num(first.get('wall_rtf'), 4)}"
            )
        else:
            add(f"- First request: failed (`{_md_cell(first.get('error_code'))}`)")
    add(
        f"- Cold first-request wall ms: {_fmt_num(latency.get('cold_first_request_wall_ms'), 2)} · "
        f"cold first-request server ASR ms: "
        f"{_fmt_num(latency.get('cold_first_request_server_asr_ms'), 2)}"
    )
    for label, key in (
        ("Subsequent successful requests", "subsequent"),
        ("All successful requests", "all_successful"),
    ):
        stats = latency.get(key) or {}
        add()
        add(f"**{label}**")
        add()
        add("| Metric | n | mean | median | p95 | min | max |")
        add("|---|---|---|---|---|---|---|")
        for metric, digits in (
            ("wall_ms", 2),
            ("server_total_ms", 2),
            ("server_asr_ms", 2),
            ("server_translation_ms", 2),
            ("wall_rtf", 4),
            ("server_rtf", 4),
        ):
            summary = stats.get(metric)
            if not isinstance(summary, Mapping):
                add(f"| {metric} | — | — | — | — | — | — |")
                continue
            cells = [
                metric,
                _md_cell(summary.get("n")),
                _fmt_num(summary.get("mean"), digits),
                _fmt_num(summary.get("median"), digits),
                _fmt_num(summary.get("p95"), digits),
                _fmt_num(summary.get("min"), digits),
                _fmt_num(summary.get("max"), digits),
            ]
            add("| " + " | ".join(cells) + " |")
    add()

    stability = engine.get("stability") or {}
    add("### Stability")
    add()
    add(
        f"- Requests: {_md_cell(stability.get('requests'))} · successes: "
        f"{_md_cell(stability.get('successes'))} · failures: {_md_cell(stability.get('failures'))} · "
        f"success rate: {_fmt_rate(stability.get('success_rate'))} · failure rate: "
        f"{_fmt_rate(stability.get('failure_rate'))}"
    )
    add(
        f"- Engine echo mismatches: {_md_cell(stability.get('engine_echo_mismatches'))} · "
        f"missing echo: {_md_cell(stability.get('engine_echo_missing'))} · "
        f"connection/timeout failures: {_md_cell(stability.get('connection_or_timeout_failures'))} · "
        f"aborted early: `{_md_cell(stability.get('aborted_early'))}`"
    )
    errors = stability.get("error_codes") or {}
    if errors:
        error_text = ", ".join(
            f"`{_md_cell(code)}` × {_md_cell(count)}" for code, count in sorted(errors.items())
        )
        add(f"- Error codes: {error_text}")
    add()


def render_markdown(report: Mapping[str, Any]) -> str:
    """Render an evaluation report dictionary as a Markdown summary."""

    lines: list[str] = []

    def add(line: str = "") -> None:
        lines.append(line)

    manifest = report.get("manifest") or {}
    backend = report.get("backend") or {}
    runner = report.get("runner") or {}
    health_before = backend.get("health_before") or {}
    health_after = backend.get("health_after") or {}
    environment = report.get("environment") or {}

    add("# LinguaTW ASR Evaluation Report")
    add()
    add(f"- Protocol version: `{_md_cell(report.get('protocol_version'))}`")
    add(f"- Generated: `{_md_cell(report.get('generated_at'))}`")
    add(f"- Runner: `{_md_cell(runner.get('name'))}` {_md_cell(runner.get('version'))}")
    name = manifest.get("name")
    name_text = f" — {_md_cell(name)}" if name else ""
    add(
        f"- Manifest: `{_md_cell(manifest.get('file'))}`{name_text} "
        f"(license `{_md_cell(manifest.get('license'))}`, consent confirmed: "
        f"`{_md_cell(manifest.get('consent_confirmed'))}`)"
    )
    add(
        f"- Clips: {_md_cell(manifest.get('items'))} · audio: "
        f"{_fmt_num(manifest.get('total_audio_s'), 2, ' s')} · speakers: "
        f"{_md_cell(manifest.get('speakers'))} · reference translations: "
        f"{_md_cell(manifest.get('reference_translations'))} · empty-reference clips: "
        f"{_md_cell(manifest.get('empty_reference_items'))}"
    )
    add(
        f"- Backend: `{_md_cell(backend.get('base_url'))}` · before: status "
        f"`{_md_cell(health_before.get('status'))}`, models_ready "
        f"`{_md_cell(health_before.get('models_ready'))}` · after: reachable "
        f"`{_md_cell(health_after.get('reachable'))}`, status "
        f"`{_md_cell(health_after.get('status'))}`"
    )
    add(
        f"- Peak backend RSS: {_fmt_num(backend.get('peak_rss_mb'), 2, ' MB')} "
        f"({_md_cell(backend.get('peak_rss_note') or 'not sampled')})"
    )
    add(
        f"- Environment: `{_md_cell(environment.get('platform'))}`, Python "
        f"`{_md_cell(environment.get('python'))}`"
    )
    add()
    add(
        '> No engine is marked "recommended" by this report. Release gate assessment is manual using '
        "[`docs/EVALUATION_PROTOCOL.md`](EVALUATION_PROTOCOL.md); passing/failing gates is not certified here."
    )
    add()
    conditions = manifest.get("conditions") or {}
    if conditions:
        add("## Manifest coverage")
        add()
        add("| Condition axis | Value | Clips |")
        add("|---|---|---|")
        for axis in sorted(conditions):
            values = conditions[axis] or {}
            for value in sorted(values):
                add(f"| {_md_cell(axis)} | {_md_cell(value)} | {_md_cell(values[value])} |")
        add()
    skipped = report.get("skipped_engines") or []
    if skipped:
        skipped_text = ", ".join(
            f"`{_md_cell(item.get('id'))}` ({_md_cell(item.get('state'))})"
            for item in skipped
            if isinstance(item, Mapping)
        )
        add(f"Skipped engines (not ready): {skipped_text}")
        add()
    engines = report.get("engines") or {}
    for engine_id in report.get("evaluated_engines") or []:
        engine = engines.get(engine_id)
        if isinstance(engine, Mapping):
            _render_engine(lines, str(engine_id), engine)
    return "\n".join(lines).rstrip() + "\n"
