import { useRef } from 'react';
import type { KeyboardEvent } from 'react';
import type { BoardIteration } from '../../lib/types';
import { verdictTone } from '../../lib/statusMap';
import { formatDateTime } from '../../lib/format';

export interface IterationBarProps {
  iterations: BoardIteration[];
  selectedRunId?: string | null;
  onSelect: (runId: string) => void;
}

/** Ordered iteration tabs; order is server order, never re-sorted by time. */
export function IterationBar({ iterations, selectedRunId, onSelect }: IterationBarProps) {
  const refs = useRef<Array<HTMLButtonElement | null>>([]);
  if (iterations.length === 0) return null;

  const selectedIndex = Math.max(
    0,
    iterations.findIndex((iteration) => iteration.run_id === selectedRunId),
  );
  const activeIndex = selectedRunId
    ? selectedIndex
    : iterations.findIndex((iteration) => iteration.is_current) >= 0
      ? iterations.findIndex((iteration) => iteration.is_current)
      : iterations.length - 1;

  const move = (next: number) => {
    const bounded = (next + iterations.length) % iterations.length;
    const iteration = iterations[bounded];
    if (iteration) {
      onSelect(iteration.run_id);
      refs.current[bounded]?.focus();
    }
  };

  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    if (event.key === 'ArrowRight') {
      event.preventDefault();
      move(index + 1);
    } else if (event.key === 'ArrowLeft') {
      event.preventDefault();
      move(index - 1);
    } else if (event.key === 'Home') {
      event.preventDefault();
      move(0);
    } else if (event.key === 'End') {
      event.preventDefault();
      move(iterations.length - 1);
    }
  };

  return (
    <div className="ds-iterbar" role="tablist" aria-label="迭代版本">
      {iterations.map((iteration, index) => {
        const selected = index === activeIndex;
        const tone = iteration.verdict ? verdictTone(iteration.verdict) : 'idle';
        return (
          <button
            key={iteration.run_id}
            ref={(node) => {
              refs.current[index] = node;
            }}
            type="button"
            role="tab"
            aria-selected={selected}
            tabIndex={selected ? 0 : -1}
            className="ds-iter-item"
            onClick={() => onSelect(iteration.run_id)}
            onKeyDown={(event) => onKeyDown(event, index)}
            title={`${iteration.label} · ${iteration.run_id}${iteration.created_at ? ` · ${formatDateTime(iteration.created_at)}` : ''}`}
          >
            <span className="ds-ii-dot" data-tone={tone} aria-hidden="true" />
            {iteration.label}
            {iteration.is_current ? <span className="ds-cur">当前</span> : null}
            {iteration.comparable === false ? (
              <span className="ds-tiny ds-muted">不可比</span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}
