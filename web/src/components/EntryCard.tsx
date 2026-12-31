import { useState } from 'react';
import {
  detectRepetition,
  formatEntryTime,
  type ConversationEntry,
} from '../conversation';
import { CopyIcon } from './icons';

export interface EntryCardProps {
  entry: ConversationEntry;
  indexNumber?: number;
  forceShowTimings: boolean;
  onCopy: (text: string, label: string) => void;
}

export function EntryCard({
  entry,
  indexNumber,
  forceShowTimings,
  onCopy,
}: EntryCardProps) {
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [repeatExpanded, setRepeatExpanded] = useState(false);

  const isDemo = entry.source === 'demo';
  const showDetails = !isDemo && (forceShowTimings || detailsOpen);
  const repetitionDetected =
    entry.repetitionDetected ?? (!isDemo && detectRepetition(entry.translationEn));
  const isClamped = Boolean(repetitionDetected && !repeatExpanded);

  const badgeLabel = isDemo
    ? 'Demo'
    : entry.source === 'live'
      ? 'Live'
      : 'Clip';

  const cardNumber =
    entry.meta?.live?.liveNumber ??
    (entry.meta?.live?.sequence !== undefined
      ? entry.meta.live.sequence + 1
      : indexNumber);

  const timestampLabel = isDemo ? 'Demo' : formatEntryTime(entry.createdAt);

  return (
    <article
      className={`entry-card${isDemo ? ' entry-card--demo' : ''}`}
      data-sequence={entry.meta?.live?.sequence}
    >
      <div className="entry-card__head">
        <div className="entry-card__meta">
          {cardNumber !== undefined ? (
            <span
              className={`entry-card__num${isDemo ? ' entry-card__num--demo' : ''}`}
            >
              #{cardNumber}
            </span>
          ) : null}
          <span>{badgeLabel}</span>
          <span aria-hidden="true">·</span>
          <time
            className="entry-card__time"
            dateTime={isDemo ? undefined : new Date(entry.createdAt).toISOString()}
          >
            {timestampLabel}
          </time>
        </div>

        <div className="entry-card__actions">
          <button
            type="button"
            onClick={() =>
              onCopy(`${entry.transcriptZhTw}\n${entry.translationEn}`, 'Copied pair')
            }
            title="Copy Chinese and English"
            aria-label="Copy Chinese and English"
            className="entry-action-btn"
          >
            <CopyIcon width={14} height={14} />
            <span>Copy</span>
          </button>

          {!isDemo && !forceShowTimings ? (
            <button
              type="button"
              onClick={() => setDetailsOpen((prev) => !prev)}
              aria-expanded={detailsOpen}
              className="entry-action-btn"
            >
              {detailsOpen ? 'Hide' : 'Details'}
            </button>
          ) : null}
        </div>
      </div>

      {/* Traditional Chinese Source */}
      <div className="entry-block entry-block--zh">
        <p className="entry-zh" lang="zh-Hant-TW">
          {entry.transcriptZhTw}
        </p>
        <button
          type="button"
          onClick={() => onCopy(entry.transcriptZhTw, 'Copied Chinese')}
          className="copy-chip"
          aria-label="Copy Chinese text"
        >
          ZH
        </button>
      </div>

      {/* English Translation */}
      <div className="entry-block entry-block--en">
        <div className="entry-block__en-row">
          <p
            className={`entry-en${isClamped ? ' line-clamp-2' : ''}`}
            lang="en"
          >
            {entry.translationEn}
          </p>
          <button
            type="button"
            onClick={() => onCopy(entry.translationEn, 'Copied English')}
            className="copy-chip"
            aria-label="Copy English text"
          >
            EN
          </button>
        </div>

        {repetitionDetected ? (
          <button
            type="button"
            onClick={() => setRepeatExpanded((prev) => !prev)}
            className="repetition-btn"
            aria-expanded={!isClamped}
          >
            <span>⚠ Possible repetition</span>
            <span className="repetition-btn__action">
              {isClamped ? 'Show full' : 'Collapse'}
            </span>
          </button>
        ) : null}
      </div>

      {/* Collapsible Telemetry Footer */}
      {showDetails && entry.meta ? (
        <div className="entry-details">
          {entry.meta.live !== undefined ? (
            <span>seq {entry.meta.live.sequence}</span>
          ) : null}
          <span title={entry.meta.asrModel}>
            {`ASR: ${entry.meta.asrEngineName ?? entry.meta.asrModel}`}
          </span>
          {entry.meta.asrRuntime ? <span>{entry.meta.asrRuntime}</span> : null}
          <span>{entry.meta.audioDurationMs} ms audio</span>
          <span>{entry.meta.totalMs} ms infer</span>
          <span>
            {entry.meta.traditionalConversion === 'opencc-s2twp'
              ? 'OpenCC s2twp'
              : 'Raw output'}
          </span>
        </div>
      ) : null}
    </article>
  );
}
