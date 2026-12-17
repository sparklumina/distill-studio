export interface WizardStep {
  id: string;
  label: string;
  shortLabel?: string;
}

export interface StepProgressProps {
  steps: WizardStep[];
  /** 1-based step number. */
  current: number;
  completed: number[];
  skipped?: number[];
  onNavigate?: (step: number) => void;
}

/** Horizontal seven-step progress. Only reached steps are focusable. */
export function StepProgress({
  steps,
  current,
  completed,
  skipped = [],
  onNavigate,
}: StepProgressProps) {
  return (
    <ol className="ds-step-progress" role="list" aria-label="向导步骤">
      {steps.map((step, index) => {
        const number = index + 1;
        const state =
          number === current
            ? 'current'
            : completed.includes(number)
              ? 'done'
              : skipped.includes(number)
                ? 'skipped'
                : 'todo';
        const reached = state !== 'todo';
        return (
          <li
            key={step.id}
            data-state={state}
            aria-current={state === 'current' ? 'step' : undefined}
          >
            <button
              type="button"
              className="ds-sp-btn"
              disabled={!reached || !onNavigate}
              aria-disabled={!reached || !onNavigate}
              onClick={() => onNavigate?.(number)}
            >
              <span className="ds-sp-num" aria-hidden="true">
                {state === 'done' ? '✓' : number}
              </span>
              <span className="ds-sp-label">{step.shortLabel ?? step.label}</span>
              <span className="sr-only">
                第 {number} 步，{step.label}，
                {state === 'current'
                  ? '当前步骤'
                  : state === 'done'
                    ? '已完成'
                    : state === 'skipped'
                      ? '已跳过'
                      : '未开始'}
              </span>
            </button>
            {index < steps.length - 1 ? <span className="ds-sp-conn" aria-hidden="true" /> : null}
          </li>
        );
      })}
    </ol>
  );
}
