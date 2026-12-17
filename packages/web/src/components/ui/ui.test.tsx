// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, useState } from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { Dialog, Drawer } from './Dialog';
import { Tabs } from './Tabs';
import { ToastProvider, useToast } from './Toast';
import { Badge, ToggleChip } from './Badge';
import { Button } from './Button';
import { Checkbox } from './Field';

afterEach(cleanup);

function opener() {
  const button = document.createElement('button');
  button.textContent = '打开';
  document.body.appendChild(button);
  button.focus();
  return button;
}

describe('Dialog', () => {
  it('moves focus in, traps Tab and restores focus on close', () => {
    const trigger = opener();
    const onClose = vi.fn();
    const { rerender } = render(
      <Dialog open title="确认" onClose={onClose} footer={<button type="button">确定</button>}>
        <input aria-label="字段" />
      </Dialog>,
    );
    const dialog = screen.getByRole('dialog');
    expect(dialog.contains(document.activeElement)).toBe(true);

    const close = screen.getByRole('button', { name: '关闭' });
    const confirm = screen.getByRole('button', { name: '确定' });
    confirm.focus();
    fireEvent.keyDown(document, { key: 'Tab' });
    expect(document.activeElement).toBe(close);

    fireEvent.keyDown(document, { key: 'Tab', shiftKey: true });
    expect(document.activeElement).toBe(confirm);

    rerender(
      <Dialog
        open={false}
        title="确认"
        onClose={onClose}
        footer={<button type="button">确定</button>}
      >
        <input aria-label="字段" />
      </Dialog>,
    );
    expect(document.activeElement).toBe(trigger);
    trigger.remove();
  });

  it('closes on Escape and overlay click, but not while busy', () => {
    const onClose = vi.fn();
    const { rerender } = render(
      <Dialog open title="忙碌" onClose={onClose} busy>
        <span>内容</span>
      </Dialog>,
    );
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.mouseDown(document.querySelector('.ds-overlay') as Element);
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: '关闭' })).toHaveProperty('disabled', true);

    rerender(
      <Dialog open title="空闲" onClose={onClose}>
        <span>内容</span>
      </Dialog>,
    );
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
    fireEvent.mouseDown(document.querySelector('.ds-overlay') as Element);
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it('renders the drawer with the same modal semantics', () => {
    const onClose = vi.fn();
    render(
      <Drawer open title="抽屉" onClose={onClose}>
        <button type="button">动作</button>
      </Drawer>,
    );
    expect(screen.getByRole('dialog', { name: '抽屉' })).toBeTruthy();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalled();
  });
});

describe('Tabs', () => {
  function Harness() {
    const [value, setValue] = useState('one');
    return (
      <Tabs
        value={value}
        onChange={setValue}
        tabs={[
          { id: 'one', label: '一' },
          { id: 'two', label: '二' },
          { id: 'three', label: '三' },
        ]}
      />
    );
  }

  it('moves with arrow keys and wraps, Home/End jump', () => {
    render(<Harness />);
    const first = screen.getByRole('tab', { name: '一' });
    expect(first.getAttribute('aria-selected')).toBe('true');
    expect(first.getAttribute('tabindex')).toBe('0');

    fireEvent.keyDown(first, { key: 'ArrowRight' });
    expect(screen.getByRole('tab', { name: '二' }).getAttribute('aria-selected')).toBe('true');
    expect(document.activeElement).toBe(screen.getByRole('tab', { name: '二' }));

    fireEvent.keyDown(screen.getByRole('tab', { name: '二' }), { key: 'End' });
    expect(screen.getByRole('tab', { name: '三' }).getAttribute('aria-selected')).toBe('true');

    fireEvent.keyDown(screen.getByRole('tab', { name: '三' }), { key: 'ArrowRight' });
    expect(screen.getByRole('tab', { name: '一' }).getAttribute('aria-selected')).toBe('true');

    fireEvent.keyDown(screen.getByRole('tab', { name: '一' }), { key: 'ArrowLeft' });
    expect(screen.getByRole('tab', { name: '三' }).getAttribute('aria-selected')).toBe('true');
  });
});

describe('Toast', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  function Harness() {
    const toast = useToast();
    return (
      <>
        <button type="button" onClick={() => toast.push('已复制')}>
          成功
        </button>
        <button type="button" onClick={() => toast.push('失败了', 'error')}>
          错误
        </button>
      </>
    );
  }

  it('uses 1.8s for success and 5s for errors, and keeps errors closeable', () => {
    render(
      <ToastProvider>
        <Harness />
      </ToastProvider>,
    );
    fireEvent.click(screen.getByRole('button', { name: '成功' }));
    expect(screen.getByRole('status').textContent).toContain('已复制');
    act(() => vi.advanceTimersByTime(1800));
    expect(screen.queryByText('已复制')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '错误' }));
    const alert = screen.getByRole('alert');
    expect(alert.textContent).toContain('失败了');
    act(() => vi.advanceTimersByTime(4000));
    expect(screen.queryByText('失败了')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '关闭提示' }));
    expect(screen.queryByText('失败了')).toBeNull();
  });
});

describe('atoms', () => {
  it('renders a disabled button with its reason as the title', () => {
    render(
      <Button disabled disabledReason="先选择数据版本">
        开始
      </Button>,
    );
    const button = screen.getByRole('button', { name: '开始' });
    expect(button).toHaveProperty('disabled', true);
    expect(button.getAttribute('title')).toBe('先选择数据版本');
  });

  it('marks a busy button aria-busy', () => {
    render(<Button loading>保存</Button>);
    const button = screen.getByRole('button', { name: '保存' });
    expect(button.getAttribute('aria-busy')).toBe('true');
    expect(button).toHaveProperty('disabled', true);
  });

  it('toggles chips with aria-pressed', () => {
    const onToggle = vi.fn();
    render(
      <ToggleChip pressed={false} onToggle={onToggle}>
        只看失败
      </ToggleChip>,
    );
    const chip = screen.getByRole('button', { name: '只看失败' });
    expect(chip.getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(chip);
    expect(onToggle).toHaveBeenCalled();
  });

  it('renders a tone badge with a title', () => {
    render(<Badge tone="warn">许可待核实</Badge>);
    expect(screen.getByTitle('许可待核实').getAttribute('data-tone')).toBe('warn');
  });

  it('drives checkboxes through onChange', () => {
    const onChange = vi.fn();
    render(
      <Checkbox checked={false} onChange={onChange} id="ack">
        我已保存
      </Checkbox>,
    );
    fireEvent.click(screen.getByLabelText('我已保存'));
    expect(onChange).toHaveBeenCalledWith(true);
  });
});
