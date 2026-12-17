import { useMemo, useRef, useState } from 'react';
import type { KeyboardEvent, MouseEvent as ReactMouseEvent } from 'react';
import type { BoardMetric, BoardIteration, BoardPoint } from '../../lib/types';
import { formatPp, formatRatio } from '../../lib/format';
import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { Icon } from '../ui/icons';

export interface CompareCurvesProps {
  metrics: BoardMetric[];
  iterations: BoardIteration[];
  series: Record<string, BoardPoint[]>;
  baseline?: { run_id: string; label?: string } | null;
  note?: string;
  loading?: boolean;
}

const MAX_SERIES = 6;
const SERIES_VARS = [
  'var(--chart-series-1)',
  'var(--chart-series-2)',
  'var(--chart-series-3)',
  'var(--chart-series-4)',
  'var(--chart-series-5)',
  'var(--chart-series-6)',
];

const WIDTH = 720;
const HEIGHT = 280;
const PAD = { left: 46, right: 16, top: 16, bottom: 36 };
const PLOT_W = WIDTH - PAD.left - PAD.right;
const PLOT_H = HEIGHT - PAD.top - PAD.bottom;

function isRatio(metric: BoardMetric | undefined): boolean {
  return (metric?.unit ?? 'ratio') === 'ratio';
}

function pointValue(point: BoardPoint | undefined, metric: BoardMetric | undefined): number | null {
  if (!point || !point.measured) return null;
  if (isRatio(metric)) return point.percent !== null ? point.percent / 100 : point.value;
  return point.value;
}

function formatValue(value: number | null, metric: BoardMetric | undefined): string {
  if (value === null) return '未测';
  if (isRatio(metric)) return formatRatio(value);
  return new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 }).format(value);
}

function defaultSelection(iterations: BoardIteration[]): string[] {
  if (iterations.length <= MAX_SERIES) return iterations.map((iteration) => iteration.run_id);
  const kept = iterations.slice(0, MAX_SERIES - 1).map((iteration) => iteration.run_id);
  const current = iterations.find((iteration) => iteration.is_current);
  if (current && !kept.includes(current.run_id)) kept.push(current.run_id);
  return kept;
}

/** Single-axis iteration chart with fixed per-run colour slots. */
export function CompareCurves({
  metrics,
  iterations,
  series,
  baseline,
  note,
  loading = false,
}: CompareCurvesProps) {
  const [metricId, setMetricId] = useState<string>(metrics[0]?.id ?? '');
  const [visible, setVisible] = useState<string[]>(() => defaultSelection(iterations));
  const [showTable, setShowTable] = useState(false);
  const [active, setActive] = useState<number | null>(null);
  const svgRef = useRef<SVGSVGElement>(null);

  const metric = metrics.find((entry) => entry.id === metricId) ?? metrics[0];
  const points = useMemo(() => (metric ? (series[metric.id] ?? []) : []), [metric, series]);

  const values = iterations.map((iteration) =>
    pointValue(
      points.find((point) => point.run_id === iteration.run_id),
      metric,
    ),
  );
  const measured = values.filter((value): value is number => value !== null);
  const maxValue = Math.max(isRatio(metric) ? 1 : 0, ...measured, 0);
  const upper = isRatio(metric) ? 1 : maxValue === 0 ? 1 : maxValue * 1.1;

  const xFor = (index: number) =>
    iterations.length <= 1
      ? PAD.left + PLOT_W / 2
      : PAD.left + (PLOT_W * index) / (iterations.length - 1);
  const yFor = (value: number) => PAD.top + PLOT_H - (value / (upper || 1)) * PLOT_H;

  const labelStep = Math.max(1, Math.ceil(iterations.length / 8));
  const ticks = [0, 0.25, 0.5, 0.75, 1];

  const toggleRun = (runId: string) => {
    setVisible((current) => {
      if (current.includes(runId)) return current.filter((id) => id !== runId);
      if (current.length >= MAX_SERIES) return current;
      return [...current, runId];
    });
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (iterations.length === 0) return;
    if (event.key === 'ArrowRight') {
      event.preventDefault();
      setActive((current) => (current === null ? 0 : Math.min(iterations.length - 1, current + 1)));
    } else if (event.key === 'ArrowLeft') {
      event.preventDefault();
      setActive((current) => (current === null ? 0 : Math.max(0, current - 1)));
    } else if (event.key === 'Escape') {
      setActive(null);
    }
  };

  const onPointerMove = (event: ReactMouseEvent<SVGSVGElement>) => {
    const svg = svgRef.current;
    if (!svg || iterations.length === 0) return;
    const rect = svg.getBoundingClientRect();
    if (rect.width === 0) return;
    const ratio = (event.clientX - rect.left) / rect.width;
    const plotRatio = (ratio * WIDTH - PAD.left) / PLOT_W;
    const index = Math.round(plotRatio * Math.max(1, iterations.length - 1));
    setActive(Math.max(0, Math.min(iterations.length - 1, index)));
  };

  if (loading) {
    return (
      <div className="ds-card" aria-busy="true">
        <div className="ds-sk" data-shape="block" style={{ height: 240 }} aria-hidden="true" />
        <span className="sr-only" role="status">
          正在加载对比曲线…
        </span>
      </div>
    );
  }

  if (!metric || iterations.length === 0) {
    return (
      <div className="ds-empty">
        <Icon name="eval" size={22} />
        <h3>还没有可对比的评测数据</h3>
        <p>完成一次评测后，这里会显示各迭代 run 的指标变化。</p>
      </div>
    );
  }

  const baselinePoint = baseline
    ? points.find((point) => point.run_id === baseline.run_id)
    : undefined;
  const baselineValue = pointValue(baselinePoint, metric);

  return (
    <div>
      <div className="ds-chart-toolbar">
        <label className="ds-small ds-muted" htmlFor="ds-metric-select">
          指标
        </label>
        <select
          id="ds-metric-select"
          className="ds-select"
          value={metric.id}
          onChange={(event) => {
            setMetricId(event.target.value);
            setActive(null);
          }}
        >
          {metrics.map((entry) => (
            <option key={entry.id} value={entry.id}>
              {entry.label ?? entry.id}
            </option>
          ))}
        </select>
        <span className="ds-grow" />
        <Button variant="ghost" size="sm" onClick={() => setShowTable((value) => !value)}>
          {showTable ? '查看曲线' : '查看数据表'}
        </Button>
      </div>

      {note ? <div className="ds-chart-note">{note}</div> : null}

      <div
        className="ds-chart-wrap"
        tabIndex={0}
        role="img"
        aria-label={`${metric.label ?? metric.id} 随迭代变化曲线，共 ${iterations.length} 个 run，已选择 ${visible.length} 条曲线；使用左右方向键查看每个点。`}
        onKeyDown={onKeyDown}
        onBlur={() => setActive(null)}
      >
        {showTable ? (
          <div className="ds-table-wrap">
            <table className="ds-table">
              <caption className="sr-only">各迭代 run 的指标数据</caption>
              <thead>
                <tr>
                  <th scope="col">迭代</th>
                  {metrics.map((entry) => (
                    <th scope="col" data-align="right" key={entry.id}>
                      {entry.label ?? entry.id}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {iterations.map((iteration) => (
                  <tr key={iteration.run_id}>
                    <td>
                      {iteration.label}
                      {iteration.is_current ? <Badge tone="accent">当前</Badge> : null}
                    </td>
                    {metrics.map((entry) => {
                      const point = (series[entry.id] ?? []).find(
                        (candidate) => candidate.run_id === iteration.run_id,
                      );
                      const value = pointValue(point, entry);
                      return (
                        <td data-align="right" key={entry.id}>
                          {value === null ? (
                            <span className="ds-muted">未测</span>
                          ) : (
                            formatValue(value, entry)
                          )}
                          {point?.comparable === false ? (
                            <span className="ds-tiny ds-muted"> 不可比</span>
                          ) : null}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <svg
            ref={svgRef}
            className="ds-chart-svg"
            viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
            onMouseMove={onPointerMove}
            onMouseLeave={() => setActive(null)}
            aria-hidden="true"
            focusable="false"
          >
            {ticks.map((tick) => {
              const value = tick * upper;
              const y = yFor(value);
              return (
                <g key={tick}>
                  <line
                    x1={PAD.left}
                    x2={WIDTH - PAD.right}
                    y1={y}
                    y2={y}
                    stroke="var(--chart-grid)"
                    strokeDasharray="3 4"
                  />
                  <text
                    x={PAD.left - 8}
                    y={y + 4}
                    textAnchor="end"
                    fontSize="10"
                    fill="var(--ink-muted)"
                  >
                    {isRatio(metric) ? `${Math.round(tick * 100)}%` : formatValue(value, metric)}
                  </text>
                </g>
              );
            })}

            {iterations.map((iteration, index) => {
              if (index % labelStep !== 0 && index !== iterations.length - 1) return null;
              return (
                <text
                  key={iteration.run_id}
                  x={xFor(index)}
                  y={HEIGHT - 12}
                  textAnchor="middle"
                  fontSize="10"
                  fill="var(--ink-muted)"
                >
                  {iteration.label.length > 10
                    ? `${iteration.label.slice(0, 10)}…`
                    : iteration.label}
                </text>
              );
            })}

            {baselineValue !== null ? (
              <g>
                <line
                  x1={PAD.left}
                  x2={WIDTH - PAD.right}
                  y1={yFor(baselineValue)}
                  y2={yFor(baselineValue)}
                  stroke="var(--chart-ref)"
                  strokeDasharray="5 4"
                />
                <text
                  x={WIDTH - PAD.right}
                  y={yFor(baselineValue) - 5}
                  textAnchor="end"
                  fontSize="10"
                  fill="var(--ink-muted)"
                >
                  基线 · {formatValue(baselineValue, metric)}
                </text>
              </g>
            ) : null}

            {active !== null ? (
              <line
                x1={xFor(active)}
                x2={xFor(active)}
                y1={PAD.top}
                y2={PAD.top + PLOT_H}
                stroke="var(--border-strong)"
              />
            ) : null}

            {iterations.map((iteration, index) => {
              if (!visible.includes(iteration.run_id)) return null;
              const point = points.find((candidate) => candidate.run_id === iteration.run_id);
              const previousIteration = iterations[index - 1];
              const previousPoint = previousIteration
                ? points.find((candidate) => candidate.run_id === previousIteration.run_id)
                : undefined;
              const value = pointValue(point, metric);
              const previousValue = pointValue(previousPoint, metric);
              if (value === null || previousValue === null) return null;
              return (
                <line
                  key={`seg-${iteration.run_id}`}
                  x1={xFor(index - 1)}
                  y1={yFor(previousValue)}
                  x2={xFor(index)}
                  y2={yFor(value)}
                  stroke={SERIES_VARS[index % SERIES_VARS.length]}
                  strokeWidth="2"
                  strokeDasharray={point?.comparable === false ? '4 4' : undefined}
                />
              );
            })}

            {iterations.map((iteration, index) => {
              const color = SERIES_VARS[index % SERIES_VARS.length];
              const point = points.find((candidate) => candidate.run_id === iteration.run_id);
              const value = pointValue(point, metric);
              if (!visible.includes(iteration.run_id)) return null;
              if (value === null) {
                const x = xFor(index);
                const y = PAD.top + PLOT_H;
                return (
                  <g key={`missing-${iteration.run_id}`}>
                    <circle
                      cx={x}
                      cy={y}
                      r={4}
                      fill="none"
                      stroke="var(--ink-muted)"
                      strokeWidth="1.5"
                    />
                    <text x={x} y={y - 8} textAnchor="middle" fontSize="9" fill="var(--ink-muted)">
                      未测
                    </text>
                  </g>
                );
              }
              return (
                <circle
                  key={`dot-${iteration.run_id}`}
                  cx={xFor(index)}
                  cy={yFor(value)}
                  r={active === index ? 6 : 4}
                  fill={point?.comparable === false ? 'var(--bg-card)' : color}
                  stroke={point?.comparable === false ? 'var(--ink-muted)' : 'var(--bg-card)'}
                  strokeWidth="2"
                />
              );
            })}
          </svg>
        )}

        {active !== null && !showTable ? (
          <div className="ds-chart-tip" role="status">
            <div className="ds-tt-h">
              {iterations[active]?.label}
              {iterations[active]?.is_current ? ' · 当前' : ''}
            </div>
            {iterations.map((iteration, index) => {
              if (!visible.includes(iteration.run_id)) return null;
              const point = points.find((candidate) => candidate.run_id === iteration.run_id);
              const value = pointValue(point, metric);
              return (
                <div className="ds-tt-row" key={iteration.run_id}>
                  <span
                    className="ds-sw"
                    style={{ background: SERIES_VARS[index % SERIES_VARS.length] }}
                    aria-hidden="true"
                  />
                  <span className="ds-nm">{iteration.label}</span>
                  <span className="ds-vl">{formatValue(value, metric)}</span>
                </div>
              );
            })}
            {baselineValue !== null && values[active] !== null ? (
              <div className="ds-tt-row">
                <span className="ds-nm ds-muted">与基线</span>
                <span className="ds-vl">
                  {formatPp(
                    (values[active] ?? 0) * (isRatio(metric) ? 100 : 1) -
                      baselineValue * (isRatio(metric) ? 100 : 1),
                  )}
                </span>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>

      <div className="ds-chart-legend" role="group" aria-label="曲线图例">
        {iterations.map((iteration, index) => {
          const pressed = visible.includes(iteration.run_id);
          const disabled = !pressed && visible.length >= MAX_SERIES;
          const point = points.find((candidate) => candidate.run_id === iteration.run_id);
          const value = pointValue(point, metric);
          return (
            <button
              key={iteration.run_id}
              type="button"
              className="ds-legend-item"
              aria-pressed={pressed}
              disabled={disabled}
              title={disabled ? '最多同时对比 6 个 run' : undefined}
              onClick={() => toggleRun(iteration.run_id)}
            >
              <span
                className="ds-sw"
                style={{ background: SERIES_VARS[index % SERIES_VARS.length] }}
                aria-hidden="true"
              />
              {iteration.label}
              <span className="ds-lv">{formatValue(value, metric)}</span>
              {point?.comparable === false ? <span className="ds-tiny">不可比</span> : null}
            </button>
          );
        })}
      </div>
      <p className="ds-chart-note">
        颜色按 run 固定分配；未测点断线处理；最多同时对比 {MAX_SERIES} 个 run。
      </p>
    </div>
  );
}

export default CompareCurves;
