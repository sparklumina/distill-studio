// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { LogTail } from './LogTail';
import { LossChart } from './LossChart';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('LogTail', () => {
  it('does not announce every appended line', () => {
    render(<LogTail lines={[{ ts: '00:00', text: 'started' }]} label="运行日志" />);
    const log = screen.getByRole('log', { name: '运行日志' });
    expect(log.getAttribute('aria-live')).toBe('off');
  });

  it('keeps the newest line in view and offers jump-to-latest after scrolling up', () => {
    const { container } = render(
      <LogTail
        lines={[
          { ts: '00:01', text: 'first' },
          { ts: '00:02', text: 'second' },
        ]}
        label="运行日志"
      />,
    );
    const log = container.querySelector<HTMLElement>('.ds-logtail') as HTMLElement;
    Object.defineProperty(log, 'scrollHeight', { value: 400, configurable: true });
    Object.defineProperty(log, 'clientHeight', { value: 320, configurable: true });
    log.scrollTop = 0;
    fireEvent.scroll(log);
    expect(screen.getByRole('button', { name: /跳到最新/ })).toBeTruthy();
  });
});

describe('LossChart', () => {
  it('reports step and loss on hover and can show the data table', () => {
    const { container } = render(
      <LossChart
        loss={[
          { step: 0, loss: 2 },
          { step: 10, loss: 1 },
        ]}
      />,
    );
    const svg = container.querySelector('svg') as SVGSVGElement;
    vi.spyOn(svg, 'getBoundingClientRect').mockReturnValue({
      left: 0,
      top: 0,
      width: 640,
      height: 180,
      right: 640,
      bottom: 180,
      x: 0,
      y: 0,
      toJSON: () => ({}),
    });
    const overlay = svg.querySelector('rect[fill="transparent"]') as SVGRectElement;
    fireEvent.pointerMove(overlay, { clientX: 320 });
    expect(container.textContent).toContain('step 0 · loss 2.000');

    fireEvent.click(screen.getByRole('button', { name: '查看数据' }));
    expect(screen.getByRole('table', { name: 'Loss 数据' })).toBeTruthy();
  });
});
