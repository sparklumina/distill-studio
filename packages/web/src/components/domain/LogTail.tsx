import { useEffect, useRef, useState } from 'react';
import type { RunLogLine } from '../../lib/types';
import { Button } from '../ui/Button';
import { Icon } from '../ui/icons';

export interface LogTailProps {
  lines: RunLogLine[];
  label: string;
  loading?: boolean;
  /** Optional callback to fetch more or refresh. */
  onRefresh?: () => void;
  emptyText?: string;
}

function isErrorLine(line: RunLogLine): boolean {
  const level = (line.level ?? '').toLowerCase();
  return level === 'error' || level === 'err' || level === 'stderr' || level === 'fatal';
}

/**
 * Monospace log tail. Follows new lines until the reader scrolls up, then
 * keeps the position and offers an explicit jump back to the newest line.
 */
export function LogTail({ lines, label, loading = false, onRefresh, emptyText }: LogTailProps) {
  const boxRef = useRef<HTMLDivElement>(null);
  const [following, setFollowing] = useState(true);
  const [hasNew, setHasNew] = useState(false);
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    const box = boxRef.current;
    if (!box || paused) return;
    if (!following) {
      setHasNew(true);
      return;
    }
    box.scrollTop = box.scrollHeight;
  }, [lines, following, paused]);

  const togglePause = () => {
    setPaused((current) => {
      const next = !current;
      if (!next) {
        const box = boxRef.current;
        if (box) box.scrollTop = box.scrollHeight;
        setFollowing(true);
        setHasNew(false);
      }
      return next;
    });
  };

  const onScroll = () => {
    const box = boxRef.current;
    if (!box) return;
    const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 24;
    setFollowing(atBottom);
    if (atBottom) setHasNew(false);
  };

  const jump = () => {
    const box = boxRef.current;
    if (box) box.scrollTop = box.scrollHeight;
    setFollowing(true);
    setHasNew(false);
  };

  return (
    <div className="ds-logtail-wrap">
      <div className="ds-row ds-small" style={{ justifyContent: 'space-between' }}>
        <span className="ds-muted">
          {label}
          {paused ? ' · 已暂停跟随' : ''}
        </span>
        <span className="ds-row">
          <Button
            variant="ghost"
            size="sm"
            aria-pressed={paused}
            onClick={togglePause}
            title={paused ? '恢复自动滚动到最新日志' : '暂停自动滚动，便于阅读历史日志'}
          >
            {paused ? '继续跟随' : '暂停跟随'}
          </Button>
          {onRefresh ? (
            <Button variant="ghost" size="sm" icon="refresh" onClick={onRefresh} loading={loading}>
              刷新
            </Button>
          ) : null}
        </span>
      </div>
      <div
        className="ds-logtail"
        ref={boxRef}
        onScroll={onScroll}
        role="log"
        aria-label={label}
        aria-live="off"
        tabIndex={0}
      >
        {lines.length === 0 ? (
          <div className="ds-muted ds-small">{emptyText ?? '暂无日志。'}</div>
        ) : (
          lines.map((line, index) => {
            const bad = isErrorLine(line);
            return (
              <div
                className="ds-lg"
                data-level={bad ? 'error' : (line.level ?? undefined)}
                key={index}
              >
                {line.ts ? <span className="ds-lg-ts">{line.ts} </span> : null}
                {bad ? <span className="ds-lg-level">[error] </span> : null}
                <span>{line.text}</span>
              </div>
            );
          })
        )}
        {!following ? (
          <button type="button" className="ds-btn ds-jump-latest" data-size="sm" onClick={jump}>
            <Icon name="chevronDown" size={13} />
            {hasNew ? '有新日志 · 跳到最新' : '跳到最新'}
          </button>
        ) : null}
      </div>
    </div>
  );
}
