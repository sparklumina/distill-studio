// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AppProvider } from '../../app/context';
import { TEST_CONFIG } from '../../test/helpers';
import { StatusBar } from './StatusBar';

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('StatusBar slow start', () => {
  it('stops reporting 检测中 when both checks stay unanswered for two seconds', async () => {
    vi.useFakeTimers();
    vi.stubGlobal(
      'fetch',
      vi.fn(() => new Promise<Response>(() => {})),
    );
    render(
      <AppProvider config={TEST_CONFIG}>
        <MemoryRouter>
          <StatusBar />
        </MemoryRouter>
      </AppProvider>,
    );
    expect(screen.getAllByLabelText('检测中').length).toBe(2);

    await act(async () => {
      vi.advanceTimersByTime(2100);
    });
    expect(screen.getAllByLabelText('响应较慢').length).toBe(2);
  });
});
