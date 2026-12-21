import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ConversationEntry } from '../conversation';
import type { AppMode, CardOrder, LocalCaptureMode } from '../mode';
import { EntryCard } from './EntryCard';

export interface ConversationListProps {
  entries: ConversationEntry[];
  order: CardOrder;
  forceShowTimings: boolean;
  mode?: AppMode;
  captureMode?: LocalCaptureMode;
  onCopy: (text: string, label: string) => void;
}

const NEAR_EDGE_PX = 96;

export function ConversationList({
  entries,
  order,
  forceShowTimings,
  mode = 'local',
  captureMode = 'live',
  onCopy,
}: ConversationListProps) {
  const scrollRef = useRef<HTMLElement | null>(null);
  const [unseenCount, setUnseenCount] = useState(0);
  const prevCountRef = useRef(entries.length);

  const ordered = useMemo(
    () => (order === 'newest_bottom' ? entries : [...entries].reverse()),
    [entries, order],
  );

  const isNearLatest = useCallback((): boolean => {
    const el = scrollRef.current;
    if (!el) return true;
    if (order === 'newest_bottom') {
      return el.scrollHeight - el.scrollTop - el.clientHeight < NEAR_EDGE_PX;
    }
    return el.scrollTop < NEAR_EDGE_PX;
  }, [order]);

  const scrollToLatest = useCallback((): void => {
    const el = scrollRef.current;
    if (!el) return;
    if (typeof el.scrollTo === 'function') {
      el.scrollTo({
        top: order === 'newest_bottom' ? el.scrollHeight : 0,
        behavior: 'smooth',
      });
    } else {
      el.scrollTop = order === 'newest_bottom' ? el.scrollHeight : 0;
    }
    setUnseenCount(0);
  }, [order]);

  useEffect(() => {
    const delta = entries.length - prevCountRef.current;
    if (delta > 0) {
      if (isNearLatest()) {
        scrollToLatest();
      } else {
        setUnseenCount((prev) => prev + delta);
      }
    } else if (entries.length === 0) {
      setUnseenCount(0);
    }
    prevCountRef.current = entries.length;
  }, [entries.length, isNearLatest, scrollToLatest]);

  const handleScroll = (): void => {
    if (unseenCount > 0 && isNearLatest()) {
      setUnseenCount(0);
    }
  };

  const emptyHint =
    mode === 'demo'
      ? 'Tap Add demo phrase below to preview sample Taiwan Mandarin cards offline.'
      : captureMode === 'single'
        ? 'Tap Record single clip below to capture and translate one WAV phrase.'
        : 'Tap Start listening below to capture Taiwan Mandarin phrases.';

  return (
    <div className="feed-wrap">
      <main
        ref={scrollRef}
        onScroll={handleScroll}
        aria-live="polite"
        aria-label="Translated conversation"
        className="feed"
      >
        <div className="feed__meta">
          <span>
            {entries.length} {entries.length === 1 ? 'phrase' : 'phrases'} ·{' '}
            {order === 'newest_bottom' ? 'newest at bottom' : 'newest first'}
          </span>
          <span>Session only</span>
        </div>

        {ordered.length === 0 ? (
          <div className="feed__empty">
            <p className="feed__empty-title">No translations yet</p>
            <p className="feed__empty-hint">{emptyHint}</p>
          </div>
        ) : (
          ordered.map((entry, idx) => {
            const sequentialNumber =
              order === 'newest_bottom' ? idx + 1 : ordered.length - idx;
            return (
              <EntryCard
                key={entry.id}
                entry={entry}
                indexNumber={sequentialNumber}
                forceShowTimings={forceShowTimings}
                onCopy={onCopy}
              />
            );
          })
        )}
      </main>

      {unseenCount > 0 ? (
        <button
          type="button"
          onClick={scrollToLatest}
          className={`new-pill ${
            order === 'newest_bottom' ? 'new-pill--bottom' : 'new-pill--top'
          }`}
        >
          {unseenCount > 1 ? `${unseenCount} new translations` : 'New translation'}{' '}
          {order === 'newest_bottom' ? '↓' : '↑'}
        </button>
      ) : null}
    </div>
  );
}
