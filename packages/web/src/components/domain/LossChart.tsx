import { useState } from 'react';
import type { PointerEvent as ReactPointerEvent } from 'react';
import type { LossPoint } from '../../lib/types';
import { Button } from '../ui/Button';

export interface LossChartProps {
  loss: LossPoint[];
  downsampled?: boolean;
  totalSteps?: number;
  label?: string;
}

const WIDTH = 640;
const HEIGHT = 220;
const PAD = { left: 44, right: 14, top: 12, bottom: 28 };

/** Training loss as a single series; no legend, because there is one line. */
export function LossChart({
  loss,
  downsampled = false,
  totalSteps,
  label = 'Loss 曲线',
}: LossChartProps) {
  const [showTable, setShowTable] = useState(false);
  const [hover, setHover] = useState<number | null>(null);
  const points = loss.filter((point) => Number.isFinite(point.loss));
  if (points.length === 0) {
    return <div className="ds-empty ds-small">还没有训练曲线数据。</div>;
  }
  const plotW = WIDTH - PAD.left - PAD.right;
  const plotH = HEIGHT - PAD.top - PAD.bottom;
  const maxLoss = Math.max(...points.map((point) => point.loss), 0.1);
  const minLoss = Math.max(0, Math.min(...points.map((point) => point.loss)));
  const span = maxLoss - minLoss || 1;
  const xFor = (index: number) =>
    points.length <= 1 ? PAD.left + plotW / 2 : PAD.left + (plotW * index) / (points.length - 1);
  const yFor = (value: number) => PAD.top + plotH - ((value - minLoss) / span) * plotH;
  const path = points
    .map((point, index) => `${index === 0 ? 'M' : 'L'}${xFor(index)},${yFor(point.loss)}`)
    .join(' ');
  const first = points[0];
  const last = points[points.length - 1];
  const hovered = hover === null ? null : (points[hover] ?? null);
  const hoverIndex = hover ?? 0;

  /** Nearest point to the pointer, so a hover always reports step and loss. */
  const onPointerMove = (event: ReactPointerEvent<SVGRectElement>) => {
    const svg = event.currentTarget.ownerSVGElement;
    if (!svg) return;
    const rect = svg.getBoundingClientRect();
    if (rect.width <= 0) return;
    const x = ((event.clientX - rect.left) / rect.width) * WIDTH;
    const raw = ((x - PAD.left) / plotW) * Math.max(points.length - 1, 0);
    setHover(Math.max(0, Math.min(points.length - 1, Math.round(raw))));
  };

  return (
    <div className="ds-loss-chart">
      <div className="ds-chart-toolbar">
        <span className="ds-small ds-muted">{label}</span>
        <span className="ds-grow" />
        <Button variant="ghost" size="sm" onClick={() => setShowTable((value) => !value)}>
          {showTable ? '查看曲线' : '查看数据'}
        </Button>
      </div>
      {showTable ? (
        <div className="ds-table-wrap ds-loss-table" style={{ maxHeight: 240 }}>
          <table className="ds-table">
            <caption className="sr-only">Loss 数据</caption>
            <thead>
              <tr>
                <th scope="col" data-align="right">
                  step
                </th>
                <th scope="col" data-align="right">
                  loss
                </th>
              </tr>
            </thead>
            <tbody>
              {points.map((point, index) => (
                <tr key={index}>
                  <td data-align="right">{point.step ?? index}</td>
                  <td data-align="right">{point.loss.toFixed(4)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div
          className="ds-chart-wrap"
          role="img"
          aria-label={`训练 loss 曲线，共 ${points.length} 个点，最终 loss ${last.loss.toFixed(3)}`}
        >
          <svg
            className="ds-chart-svg ds-loss-svg"
            viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
            preserveAspectRatio="none"
            aria-hidden="true"
            focusable="false"
          >
            {[0, 0.5, 1].map((tick) => {
              const value = minLoss + span * tick;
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
                    x={PAD.left - 6}
                    y={y + 4}
                    textAnchor="end"
                    fontSize="10"
                    fill="var(--ink-muted)"
                  >
                    {value.toFixed(2)}
                  </text>
                </g>
              );
            })}
            <path d={path} fill="none" stroke="var(--chart-series-1)" strokeWidth="2" />
            <text x={PAD.left} y={HEIGHT - 8} fontSize="10" fill="var(--ink-muted)">
              step {first.step ?? 0}
            </text>
            <text
              x={WIDTH - PAD.right}
              y={HEIGHT - 8}
              textAnchor="end"
              fontSize="10"
              fill="var(--ink-muted)"
            >
              step {last.step ?? points.length}
              {totalSteps ? ` / ${totalSteps}` : ''}
            </text>
            {hovered ? (
              <g pointerEvents="none">
                <line
                  x1={xFor(hoverIndex)}
                  x2={xFor(hoverIndex)}
                  y1={PAD.top}
                  y2={PAD.top + plotH}
                  stroke="var(--ink-muted)"
                  strokeDasharray="3 3"
                />
                <circle
                  cx={xFor(hoverIndex)}
                  cy={yFor(hovered.loss)}
                  r="3"
                  fill="var(--chart-series-1)"
                />
                <text x={PAD.left + 4} y={PAD.top + 12} fontSize="11" fill="var(--ink-primary)">
                  step {hovered.step ?? hoverIndex} · loss {hovered.loss.toFixed(3)}
                </text>
              </g>
            ) : null}
            <rect
              x={PAD.left}
              y={PAD.top}
              width={plotW}
              height={plotH}
              fill="transparent"
              onPointerMove={onPointerMove}
              onPointerLeave={() => setHover(null)}
            />
          </svg>
          <div className="ds-chart-note">
            最终 loss {last.loss.toFixed(3)}
            {downsampled ? ' · 数据点已降采样' : ''}
          </div>
        </div>
      )}
      <span className="sr-only">
        {downsampled ? '曲线数据点已降采样。' : ''}
        {totalSteps ? `总步数 ${totalSteps}。` : ''}
      </span>
    </div>
  );
}
