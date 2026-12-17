// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { SESSION_KEY, clearKey, readKey, resetMemoryKeyForTests, writeKey } from './keyStore';
import { THEME_WHITELIST, applyTheme, sanitiseTheme } from './theme';

afterEach(() => {
  clearKey();
  resetMemoryKeyForTests();
  localStorage.clear();
  sessionStorage.clear();
});

describe('keyStore', () => {
  it('stores the key in session storage and memory only', () => {
    writeKey('secret-value');
    expect(readKey()).toBe('secret-value');
    expect(sessionStorage.getItem(SESSION_KEY)).toBe('secret-value');
    expect(localStorage.getItem(SESSION_KEY)).toBeNull();
    expect(localStorage.length).toBe(0);
  });

  it('restores the key from session storage after losing memory', () => {
    writeKey('secret-value');
    resetMemoryKeyForTests();
    expect(readKey()).toBe('secret-value');
  });

  it('clears both copies', () => {
    writeKey('secret-value');
    clearKey();
    expect(readKey()).toBe('');
    expect(sessionStorage.getItem(SESSION_KEY)).toBeNull();
  });
});

describe('theme', () => {
  it('accepts only whitelisted variables', () => {
    const overrides = sanitiseTheme({
      '--accent-clay': '#aa0000',
      '--font-sans': 'Georgia, serif',
      '--status-fail': '#00ff00',
      '--bg-paper': '#000000',
      '--radius-md': '2px',
      '--accent-clay-hover': 42,
    });
    expect(overrides).toEqual({
      '--accent-clay': '#aa0000',
      '--font-sans': 'Georgia, serif',
      '--radius-md': '2px',
    });
    expect(Object.keys(overrides).every((key) => THEME_WHITELIST.includes(key as never))).toBe(
      true,
    );
  });

  it('writes the whitelist onto the root element and removes stale values', () => {
    const root = document.createElement('div');
    applyTheme(root, { '--accent-clay-strong': '#111111', '--status-pass': '#000000' });
    expect(root.style.getPropertyValue('--accent-clay-strong')).toBe('#111111');
    expect(root.style.getPropertyValue('--status-pass')).toBe('');
    applyTheme(root, {});
    expect(root.style.getPropertyValue('--accent-clay-strong')).toBe('');
  });
});
