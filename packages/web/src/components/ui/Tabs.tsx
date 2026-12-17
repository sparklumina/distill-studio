import { useRef } from 'react';
import type { ReactNode } from 'react';

export interface TabItem {
  id: string;
  label: ReactNode;
  count?: number;
}

export interface TabsProps {
  tabs: TabItem[];
  value: string;
  onChange: (id: string) => void;
  label?: string;
}

/**
 * Underline tabs. Arrow keys move and activate, Home/End jump to the ends,
 * and only the active tab is in the tab order.
 */
export function Tabs({ tabs, value, onChange, label = '视图切换' }: TabsProps) {
  const refs = useRef<Array<HTMLButtonElement | null>>([]);

  const activate = (index: number) => {
    const next = tabs[(index + tabs.length) % tabs.length];
    if (!next) return;
    onChange(next.id);
    refs.current[(index + tabs.length) % tabs.length]?.focus();
  };

  return (
    <div className="ds-tabs" role="tablist" aria-label={label}>
      {tabs.map((tab, index) => {
        const selected = tab.id === value;
        return (
          <button
            key={tab.id}
            ref={(node) => {
              refs.current[index] = node;
            }}
            type="button"
            role="tab"
            id={`tab-${tab.id}`}
            aria-selected={selected}
            aria-controls={`panel-${tab.id}`}
            tabIndex={selected ? 0 : -1}
            className="ds-tab"
            onClick={() => onChange(tab.id)}
            onKeyDown={(event) => {
              if (event.key === 'ArrowRight') {
                event.preventDefault();
                activate(index + 1);
              } else if (event.key === 'ArrowLeft') {
                event.preventDefault();
                activate(index - 1);
              } else if (event.key === 'Home') {
                event.preventDefault();
                activate(0);
              } else if (event.key === 'End') {
                event.preventDefault();
                activate(tabs.length - 1);
              }
            }}
          >
            {tab.label}
            {typeof tab.count === 'number' ? (
              <span className="ds-badge" data-mono="true">
                {tab.count}
              </span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}

export interface SegmentedOption {
  id: string;
  label: ReactNode;
  disabled?: boolean;
  disabledReason?: string;
}

export interface SegmentedControlProps {
  options: SegmentedOption[];
  value: string;
  onChange: (id: string) => void;
  label: string;
}

/** Two-to-four mutually exclusive view options (`aria-pressed`). */
export function SegmentedControl({ options, value, onChange, label }: SegmentedControlProps) {
  return (
    <div className="ds-seg" role="group" aria-label={label}>
      {options.map((option) => (
        <button
          key={option.id}
          type="button"
          aria-pressed={option.id === value}
          disabled={option.disabled}
          title={option.disabled ? option.disabledReason : undefined}
          onClick={() => onChange(option.id)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
