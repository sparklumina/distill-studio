// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AppProvider } from '../../app/context';
import { ToastProvider } from '../ui/Toast';
import { mockFetch } from '../../test/helpers';
import { EmbedSubnav } from './EmbedSubnav';

const EMBED_CONFIG = { apiBase: 'http://studio.test:8427', embed: true };

beforeEach(() => {
  mockFetch({
    'GET /api/meta': {
      project: { name: 'demo-project' },
      stages: [],
      model_lines: [],
      wizard: { status: 'not_started', completed_steps: [], skipped_steps: [] },
      embed: { domain_label: '演示领域' },
    },
    'GET /api/health': { status: 'ok' },
  });
});

afterEach(() => {
  cleanup();
});

describe('EmbedSubnav', () => {
  it('keeps workspace navigation and never links to the first-run wizard', () => {
    render(
      <AppProvider config={EMBED_CONFIG}>
        <ToastProvider>
          <MemoryRouter initialEntries={['/']}>
            <EmbedSubnav />
          </MemoryRouter>
        </ToastProvider>
      </AppProvider>,
    );

    const nav = screen.getByRole('navigation', { name: '嵌入导航' });
    const paths = Array.from(nav.querySelectorAll('a')).map((link) => link.getAttribute('href'));
    expect(paths).toEqual([
      '/',
      '/data',
      '/train',
      '/eval',
      '/reports',
      '/models',
      '/playground',
      '/ops',
    ]);
    expect(screen.queryByRole('link', { name: '向导' })).toBeNull();
    expect(nav.textContent).not.toContain('向导');
  });
});
