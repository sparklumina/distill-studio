import { describe, expect, it } from 'vitest';
import {
  gateTone,
  gatewayLabel,
  gatewayTone,
  stageLabel,
  stageTone,
  toneForStatus,
  unknownLabel,
  verdictLabel,
  verdictTone,
} from './statusMap';

describe('statusMap', () => {
  it('maps known statuses and never turns an unknown value into pass', () => {
    expect(toneForStatus('pass')).toBe('pass');
    expect(toneForStatus('succeeded')).toBe('pass');
    expect(toneForStatus('running')).toBe('run');
    expect(toneForStatus('skipped')).toBe('warn');
    expect(toneForStatus('failed')).toBe('fail');
    expect(toneForStatus('idle')).toBe('idle');
    expect(toneForStatus('starting')).toBe('unknown');
    expect(toneForStatus(undefined)).toBe('unknown');
    expect(toneForStatus(42)).toBe('unknown');
  });

  it('maps gateway statuses to the ratified labels', () => {
    expect(gatewayTone('online')).toBe('pass');
    expect(gatewayTone('loading')).toBe('run');
    expect(gatewayTone('error')).toBe('fail');
    expect(gatewayTone('stopped')).toBe('idle');
    expect(gatewayTone('booting')).toBe('unknown');
    expect(gatewayLabel('stopped')).toBe('已停止');
    expect(gatewayLabel('booting')).toBe('未知状态（booting）');
  });

  it('shows the raw unknown value', () => {
    expect(unknownLabel('warp')).toBe('未知状态（warp）');
    expect(unknownLabel('')).toBe('未知状态');
    expect(unknownLabel(null)).toBe('未知状态');
  });

  it('treats only explicit pass as a passing verdict', () => {
    expect(verdictTone('pass')).toBe('pass');
    expect(verdictTone('fail')).toBe('fail');
    expect(verdictTone('partial')).toBe('warn');
    expect(verdictTone(null)).toBe('idle');
    expect(verdictTone('something-else')).toBe('idle');
    expect(verdictLabel(null)).toBe('尚未完成评测');
  });

  it('maps stage statuses and labels', () => {
    expect(stageTone('succeeded')).toBe('pass');
    expect(stageTone('running')).toBe('run');
    expect(stageTone('failed')).toBe('fail');
    expect(stageLabel('skipped')).toBe('已跳过');
    expect(stageLabel('paused')).toBe('未知状态（paused）');
  });

  it('marks an unmeasured gate as idle rather than a pass', () => {
    expect(gateTone({ measured: false, status: 'pass', rate: null })).toBe('idle');
    expect(gateTone({ status: 'pass', rate: 0.9 })).toBe('pass');
    expect(gateTone({ status: undefined, rate: null })).toBe('idle');
  });
});
