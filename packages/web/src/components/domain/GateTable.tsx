import { Fragment } from 'react';
import type { GateResult } from '../../lib/types';
import { formatPp, formatRatio } from '../../lib/format';
import { gateTone, type Tone } from '../../lib/statusMap';
import { Button } from '../ui/Button';
import { Table, TableEmptyRow, TableWrap } from '../ui/Table';
import { StatusDot } from './StatusDot';

export interface GateTableProps {
  gates: GateResult[];
  /** Top-level `eval.comparable`; false hides the whole delta column. */
  comparable: boolean;
  baselineLabel?: string;
  showGroups?: boolean;
  onFailureClick?: (gate: GateResult) => void;
  activeGateId?: string | null;
}

interface GateStatus {
  tone: Tone;
  label: string;
  raw?: string;
}

const STATUS_LABELS: Record<string, string> = {
  pass: '通过',
  passed: '通过',
  fail: '未通过',
  failed: '未通过',
  warn: '警告',
  warning: '警告',
  skip: '跳过',
  skipped: '跳过',
  partial: '部分缺失',
};

export function gateStatus(gate: GateResult): GateStatus {
  if (gate.measured === false) return { tone: 'idle', label: '未测' };
  const raw = typeof gate.status === 'string' ? gate.status.trim() : '';
  const token = raw.toLowerCase();
  if (token === '') {
    if (gate.rate === null || gate.rate === undefined) return { tone: 'idle', label: '未测' };
    return { tone: 'unknown', label: '未知状态' };
  }
  const label = STATUS_LABELS[token];
  if (label) return { tone: gateTone(gate), label, raw };
  return { tone: 'unknown', label: `未知状态（${raw}）`, raw };
}

export function formatThreshold(gate: GateResult): string {
  const threshold = gate.threshold ?? null;
  const op = threshold?.op ?? gate.op;
  const rawValue = threshold?.value ?? gate.value;
  if (op === undefined && (rawValue === undefined || rawValue === null)) return '未设置';
  const symbols: Record<string, string> = {
    '>=': '≥',
    '>': '>',
    '<=': '≤',
    '<': '<',
    '==': '=',
    '=': '=',
  };
  const symbol = op ? (symbols[op] ?? op) : '';
  if (rawValue === undefined || rawValue === null) return symbol || '未设置';
  const numeric = typeof rawValue === 'number' ? rawValue : Number(rawValue);
  if (!Number.isFinite(numeric)) return `${symbol} ${String(rawValue)}`.trim();
  // Ratio gates use a 0–1 value; counts are whole numbers above 1.
  const isRatio =
    Number.isInteger(numeric) === false ||
    (numeric <= 1 && /rate|ratio|pass|acc|f1|score/i.test(`${gate.metric ?? ''} ${gate.id}`));
  const text = isRatio ? formatRatio(numeric) : String(numeric);
  return `${symbol} ${text}`.trim();
}

function groupLabel(group: string): string {
  if (group === 'blocking') return '门禁项（阻断）';
  if (group === 'report') return '报告指标';
  if (group === 'observe') return '观察项';
  return group;
}

function groupOrder(group: string): number {
  if (group === 'blocking') return 0;
  if (group === 'report') return 1;
  if (group === 'observe') return 2;
  return 3;
}

function failureCapable(gate: GateResult): boolean {
  if (gate.status === 'fail' || gate.status === 'partial') return true;
  return (
    typeof gate.passed === 'number' && typeof gate.total === 'number' && gate.passed < gate.total
  );
}

export function GateTable({
  gates,
  comparable,
  baselineLabel,
  showGroups = true,
  onFailureClick,
  activeGateId,
}: GateTableProps) {
  const anyPassed = gates.some((gate) => gate.passed !== undefined);
  const anyRate = gates.some((gate) => gate.rate !== undefined && gate.rate !== null);
  const anyThreshold = gates.some(
    (gate) =>
      gate.op !== undefined ||
      (gate.threshold?.op !== undefined && gate.threshold?.value !== undefined) ||
      gate.value !== undefined,
  );
  const showDelta =
    comparable &&
    gates.some(
      (gate) => gate.comparable !== false && gate.delta_pp !== null && gate.delta_pp !== undefined,
    );
  const anyMissing = gates.some((gate) => gate.missing !== undefined && gate.missing !== null);
  const grouped =
    showGroups && gates.some((gate) => typeof gate.group === 'string' && gate.group !== '');
  const groups = new Map<string, GateResult[]>();
  if (grouped) {
    for (const gate of gates) {
      const key = gate.group && gate.group !== '' ? gate.group : '其他';
      const list = groups.get(key);
      if (list) list.push(gate);
      else groups.set(key, [gate]);
    }
  }

  const columns = [
    '评测项',
    ...(anyPassed ? ['通过 / 总数'] : []),
    ...(anyRate ? ['通过率'] : []),
    ...(anyThreshold ? ['门槛'] : []),
    '状态',
    ...(showDelta ? ['差值'] : []),
    ...(anyMissing ? ['缺结果'] : []),
    ...(onFailureClick ? ['操作'] : []),
  ];
  const columnCount = columns.length;
  const missingCount = gates.filter((gate) => (gate.missing ?? 0) > 0).length;

  const renderRows = (list: GateResult[]) =>
    list.map((gate) => {
      const status = gateStatus(gate);
      const fail = status.tone === 'fail';
      const warn = status.tone === 'warn';
      const hasDelta =
        showDelta &&
        gate.comparable !== false &&
        gate.delta_pp !== null &&
        gate.delta_pp !== undefined;
      return (
        <tr
          key={gate.id}
          data-fail={fail ? 'true' : undefined}
          data-warn={warn ? 'true' : undefined}
          aria-current={activeGateId === gate.id ? 'true' : undefined}
        >
          <td data-wrap="true">
            <div style={{ fontWeight: 600 }}>{gate.label ?? gate.id}</div>
            <div className="ds-tiny ds-muted">
              <code translate="no">{gate.metric ?? gate.id}</code>
              {gate.suite ? <span className="ds-badge"> {gate.suite}</span> : null}
            </div>
          </td>
          {anyPassed ? (
            <td data-align="right">
              {gate.passed === null || gate.passed === undefined ? (
                <span className="ds-muted">未测</span>
              ) : gate.total === null || gate.total === undefined ? (
                <span className="ds-muted">未测</span>
              ) : (
                `${gate.passed}/${gate.total}`
              )}
            </td>
          ) : null}
          {anyRate ? (
            <td data-align="right">
              {gate.rate === null || gate.rate === undefined || gate.measured === false ? (
                <span className="ds-muted">未测</span>
              ) : (
                formatRatio(gate.rate)
              )}
            </td>
          ) : null}
          {anyThreshold ? <td data-align="right">{formatThreshold(gate)}</td> : null}
          <td>
            <StatusDot tone={status.tone} label={status.label} raw={status.raw} size="sm" />
            {gate.reason ? (
              <div className="ds-tiny ds-muted" title={gate.reason}>
                {gate.reason}
              </div>
            ) : null}
          </td>
          {showDelta ? (
            <td data-align="right">
              {hasDelta ? (
                <span
                  className="ds-delta"
                  data-direction={
                    (gate.delta_pp ?? 0) > 0 ? 'up' : (gate.delta_pp ?? 0) < 0 ? 'down' : 'zero'
                  }
                >
                  {(gate.delta_pp ?? 0) > 0 ? '↑ ' : (gate.delta_pp ?? 0) < 0 ? '↓ ' : ''}
                  {formatPp(gate.delta_pp)}
                </span>
              ) : (
                <span className="ds-muted" title={!comparable ? '不可比' : '无可用差值'}>
                  —
                </span>
              )}
            </td>
          ) : null}
          {anyMissing ? (
            <td data-align="right">
              {typeof gate.missing === 'number' && gate.missing > 0 ? (
                <span className="ds-warn-text">缺 {gate.missing} 项</span>
              ) : null}
            </td>
          ) : null}
          {onFailureClick ? (
            <td>
              {failureCapable(gate) ? (
                <Button variant="ghost" size="sm" onClick={() => onFailureClick(gate)}>
                  失败样例
                </Button>
              ) : null}
            </td>
          ) : null}
        </tr>
      );
    });

  return (
    <div>
      <TableWrap label="门禁结果">
        <Table caption="评测项、通过数、通过率、门槛、状态、差值">
          <thead>
            <tr>
              {columns.map((column) => (
                <th
                  key={column}
                  scope="col"
                  data-align={
                    ['通过 / 总数', '通过率', '门槛', '差值', '缺结果'].includes(column)
                      ? 'right'
                      : undefined
                  }
                >
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {gates.length === 0 ? (
              <TableEmptyRow colSpan={columnCount}>
                尚未配置门禁项。在配置中定义门槛，或使用模板默认门禁。
              </TableEmptyRow>
            ) : grouped ? (
              Array.from(groups.entries())
                .sort(([a], [b]) => groupOrder(a) - groupOrder(b))
                .map(([group, list]) => (
                  <Fragment key={`group-${group}`}>
                    {groups.size > 1 ? (
                      <tr className="ds-group-row">
                        <td colSpan={columnCount}>{groupLabel(group)}</td>
                      </tr>
                    ) : null}
                    {renderRows(list)}
                  </Fragment>
                ))
            ) : (
              renderRows(gates)
            )}
          </tbody>
        </Table>
      </TableWrap>
      {!comparable ? (
        <p className="ds-chart-note">本次评测与基线口径不同（不可比），未计算差值。</p>
      ) : null}
      {baselineLabel && showDelta ? (
        <p className="ds-chart-note">差值基准：{baselineLabel}</p>
      ) : null}
      {missingCount > 0 ? (
        <p className="ds-chart-note">有 {missingCount} 项缺结果，结论以服务端判定为准。</p>
      ) : null}
    </div>
  );
}
