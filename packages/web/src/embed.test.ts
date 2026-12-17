// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { waitFor } from '@testing-library/dom';
import { mount, normaliseInitialPath } from './embed';
import { VERSION } from './version';

function json(body: unknown) {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });
}

const META = {
  project: { name: 'demo-project' },
  stages: [],
  model_lines: [],
  wizard: { status: 'not_started', completed_steps: [], skipped_steps: [] },
};

beforeEach(() => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => json(META)),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = '';
});

describe('embed entry', () => {
  it('exposes a SemVer version', () => {
    expect(VERSION).toMatch(/^\d+\.\d+\.\d+$/);
  });

  it('renders the embed shell without SideNav or TopBar', async () => {
    const host = document.createElement('div');
    document.body.appendChild(host);
    const handle = mount(host, { baseUrl: 'http://127.0.0.1:8427/', initialPath: '/ops' });

    expect(host.dataset.distillStudioEmbedded).toBe('true');
    expect(host.dataset.distillStudioBaseUrl).toBe('http://127.0.0.1:8427');

    await waitFor(() => expect(host.querySelector('.ds-embed-subnav')).toBeTruthy());
    expect(host.querySelector('.ds-sidenav')).toBeNull();
    expect(host.querySelector('.ds-topbar')).toBeNull();
    expect(host.querySelector('.distill-studio-root')?.getAttribute('data-embed')).toBe('true');
    expect(host.querySelector('.skip-link')).toBeTruthy();

    act(() => handle.unmount());
    expect(host.dataset.distillStudioEmbedded).toBeUndefined();
    expect(host.childElementCount).toBe(0);
  });

  it('applies only whitelisted theme variables and splits aliases', async () => {
    const host = document.createElement('div');
    document.body.appendChild(host);
    const handle = mount(host, {
      baseUrl: 'http://127.0.0.1:8427',
      theme: { accent: '#aa0000', font: 'Georgia, serif', '--status-fail': '#00ff00' },
    });
    await waitFor(() => expect(host.querySelector('.distill-studio-root')).toBeTruthy());
    const root = host.querySelector<HTMLElement>('.distill-studio-root');
    expect(root?.style.getPropertyValue('--accent-clay')).toBe('#aa0000');
    expect(root?.style.getPropertyValue('--font-sans')).toBe('Georgia, serif');
    expect(root?.style.getPropertyValue('--status-fail')).toBe('');
    act(() => handle.unmount());
  });

  it('remounting the same node replaces the previous instance', () => {
    const host = document.createElement('div');
    document.body.appendChild(host);
    const first = mount(host, { baseUrl: 'http://127.0.0.1:8427' });
    const second = mount(host, { baseUrl: 'http://127.0.0.1:8427' });
    expect(host.querySelectorAll('.ds-embed-mount')).toHaveLength(1);
    act(() => first.unmount());
    expect(host.querySelector('.ds-embed-mount')).toBeTruthy();
    act(() => second.unmount());
    expect(host.querySelector('.ds-embed-mount')).toBeNull();
  });

  it('rejects a missing container or base URL', () => {
    const el = null as unknown as HTMLElement;
    expect(() => mount(el, { baseUrl: 'http://127.0.0.1:8427' })).toThrow(TypeError);
    const host = document.createElement('div');
    expect(() => mount(host, { baseUrl: '' })).toThrow(TypeError);
  });

  it('keeps initial paths same-document', () => {
    expect(normaliseInitialPath(undefined)).toBe('/');
    expect(normaliseInitialPath('//evil.example')).toBe('/');
    expect(normaliseInitialPath('https://evil.example')).toBe('/');
    expect(normaliseInitialPath('/ops?tab=doctor')).toBe('/ops?tab=doctor');
  });
});
