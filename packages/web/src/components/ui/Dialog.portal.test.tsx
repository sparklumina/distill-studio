// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import type { ReactNode } from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { Dialog, Drawer } from './Dialog';

afterEach(cleanup);

/** Mirrors the shell: the page subtree lives inside the token root. */
function Root({ children }: { children: ReactNode }) {
  return <div className="distill-studio-root">{children}</div>;
}

describe('modal portal scope', () => {
  it('mounts a dialog overlay inside the nearest token root', () => {
    const view = render(
      <Root>
        <Dialog open title="作用域" onClose={() => {}}>
          <span>内容</span>
        </Dialog>
      </Root>,
    );

    const root = view.container.querySelector('.distill-studio-root') as HTMLElement;
    const overlay = document.querySelector('.ds-overlay') as HTMLElement;
    expect(overlay).toBeTruthy();
    expect(overlay.parentElement).toBe(root);
    expect(overlay.closest('.distill-studio-root')).toBe(root);
    expect(screen.getByRole('dialog', { name: '作用域' })).toBeTruthy();
  });

  it('mounts a drawer overlay inside the nearest token root', () => {
    const view = render(
      <Root>
        <Drawer open title="抽屉" onClose={() => {}}>
          <span>内容</span>
        </Drawer>
      </Root>,
    );

    const root = view.container.querySelector('.distill-studio-root') as HTMLElement;
    const overlay = document.querySelector('.ds-drawer-overlay') as HTMLElement;
    expect(overlay).toBeTruthy();
    expect(overlay.parentElement).toBe(root);
    expect(overlay.closest('.distill-studio-root')).toBe(root);
  });

  it('keeps concurrent roots isolated', () => {
    render(
      <>
        <Root>
          <Dialog open title="第一个" onClose={() => {}}>
            <span>一</span>
          </Dialog>
        </Root>
        <Root>
          <Dialog open title="第二个" onClose={() => {}}>
            <span>二</span>
          </Dialog>
        </Root>
      </>,
    );

    const roots = [...document.querySelectorAll('.distill-studio-root')];
    const overlays = [...document.querySelectorAll('.ds-overlay')];
    expect(roots).toHaveLength(2);
    expect(overlays).toHaveLength(2);
    expect(overlays[0].parentElement).toBe(roots[0]);
    expect(overlays[1].parentElement).toBe(roots[1]);
  });

  it('keeps the resolved root when the dialog closes and reopens', () => {
    const view = render(
      <Root>
        <Dialog open title="首次" onClose={() => {}}>
          <span>内容</span>
        </Dialog>
      </Root>,
    );
    const root = view.container.querySelector('.distill-studio-root') as HTMLElement;
    expect((document.querySelector('.ds-overlay') as HTMLElement).parentElement).toBe(root);

    view.rerender(
      <Root>
        <Dialog open={false} title="首次" onClose={() => {}}>
          <span>内容</span>
        </Dialog>
      </Root>,
    );
    expect(document.querySelector('.ds-overlay')).toBeNull();

    view.rerender(
      <Root>
        <Dialog open title="再次" onClose={() => {}}>
          <span>内容</span>
        </Dialog>
      </Root>,
    );
    const reopened = document.querySelector('.ds-overlay') as HTMLElement;
    expect(reopened.parentElement).toBe(root);
  });

  it('keeps the document-body fallback when no token root exists', () => {
    render(
      <Dialog open title="无作用域" onClose={() => {}}>
        <span>内容</span>
      </Dialog>,
    );

    const overlay = document.querySelector('.ds-overlay') as HTMLElement;
    expect(overlay.parentElement).toBe(document.body);
  });
});

describe('modal focus trap and hidden content', () => {
  it('starts on the first visible focusable when earlier links are hidden or disabled', () => {
    render(
      <Root>
        <Drawer open title="导航" busy onClose={() => {}}>
          {/* Hidden by an ancestor, by the hidden attribute, and disabled. */}
          <span style={{ display: 'none' }}>
            <a href="#hidden-ancestor">隐藏祖先</a>
            <button type="button">隐藏按钮</button>
          </span>
          <a href="#hidden-attribute" hidden>
            隐藏属性
          </a>
          <button type="button" disabled>
            禁用按钮
          </button>
          <a href="#visible-one">可见一</a>
          <a href="#visible-two">可见二</a>
        </Drawer>
      </Root>,
    );

    const visibleOne = screen.getByText('可见一');
    expect(document.activeElement).toBe(visibleOne);

    // The trailing link is the last visible focusable: Tab wraps to the first.
    const visibleTwo = screen.getByText('可见二');
    visibleTwo.focus();
    fireEvent.keyDown(document, { key: 'Tab' });
    expect(document.activeElement).toBe(visibleOne);

    fireEvent.keyDown(document, { key: 'Tab', shiftKey: true });
    expect(document.activeElement).toBe(visibleTwo);
  });

  it('wraps only among visible focusables and never restores focus to hidden ones', () => {
    const trigger = document.createElement('button');
    trigger.textContent = '打开';
    document.body.appendChild(trigger);
    trigger.focus();

    const { rerender } = render(
      <Root>
        <Drawer open title="导航" onClose={() => {}}>
          <span style={{ display: 'none' }}>
            <a href="#hidden-1">隐藏一</a>
          </span>
          <a href="#hidden-2" hidden>
            隐藏二
          </a>
          <a href="#visible-end">可见末项</a>
        </Drawer>
      </Root>,
    );

    const close = screen.getByRole('button', { name: '关闭' });
    const visibleEnd = screen.getByText('可见末项');
    // Close button leads the drawer; the hidden links are skipped entirely.
    expect(document.activeElement).toBe(close);

    // Shift+Tab on the first visible focusable wraps to the last visible one.
    fireEvent.keyDown(document, { key: 'Tab', shiftKey: true });
    expect(document.activeElement).toBe(visibleEnd);

    // Tab on the last visible wraps back to the first.
    fireEvent.keyDown(document, { key: 'Tab' });
    expect(document.activeElement).toBe(close);

    for (const hidden of [screen.getByText('隐藏一'), screen.getByText('隐藏二')]) {
      expect(document.activeElement).not.toBe(hidden);
    }

    rerender(
      <Root>
        <Drawer open={false} title="导航" onClose={() => {}}>
          <a href="#visible-end">可见末项</a>
        </Drawer>
      </Root>,
    );
    expect(document.activeElement).toBe(trigger);
    trigger.remove();
  });

  it('recovers when focus sits outside the open drawer', () => {
    render(
      <Root>
        <Drawer open title="导航" onClose={() => {}}>
          <a href="#only-visible">唯一可见</a>
        </Drawer>
      </Root>,
    );

    const outside = document.createElement('button');
    outside.textContent = '外部';
    document.body.appendChild(outside);
    outside.focus();

    const close = screen.getByRole('button', { name: '关闭' });
    fireEvent.keyDown(document, { key: 'Tab' });
    expect(document.activeElement).toBe(close);

    outside.remove();
  });
});
