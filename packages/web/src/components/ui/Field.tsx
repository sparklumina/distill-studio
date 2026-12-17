import type { ComponentPropsWithRef, ReactNode } from 'react';
import { Icon } from './icons';

export interface FieldProps {
  label: ReactNode;
  htmlFor?: string;
  hint?: ReactNode;
  error?: ReactNode;
  optional?: ReactNode;
  children: ReactNode;
  className?: string;
}

export function Field({ label, htmlFor, hint, error, optional, children, className }: FieldProps) {
  const hintId = htmlFor ? `${htmlFor}-hint` : undefined;
  const errorId = htmlFor ? `${htmlFor}-error` : undefined;
  return (
    <div className={['ds-field', className].filter(Boolean).join(' ')}>
      <label htmlFor={htmlFor}>
        {label}
        {optional ? <span className="ds-fopt">{optional}</span> : null}
      </label>
      {children}
      {hint && !error ? (
        <span className="ds-fhint" id={hintId}>
          {hint}
        </span>
      ) : null}
      {error ? (
        <span className="ds-ferr" id={errorId} role="alert">
          <Icon name="alert" size={14} />
          {error}
        </span>
      ) : null}
    </div>
  );
}

export function Input({ className, ...rest }: ComponentPropsWithRef<'input'>) {
  return <input {...rest} className={['ds-input', className].filter(Boolean).join(' ')} />;
}

export function Select({ className, children, ...rest }: ComponentPropsWithRef<'select'>) {
  return (
    <select {...rest} className={['ds-select', className].filter(Boolean).join(' ')}>
      {children}
    </select>
  );
}

export function Textarea({ className, ...rest }: ComponentPropsWithRef<'textarea'>) {
  return <textarea {...rest} className={['ds-textarea', className].filter(Boolean).join(' ')} />;
}

export interface CheckboxProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  children: ReactNode;
  disabled?: boolean;
  id?: string;
}

export function Checkbox({ checked, onChange, children, disabled, id }: CheckboxProps) {
  return (
    <label className="ds-check" htmlFor={id}>
      <input
        id={id}
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(event) => onChange(event.target.checked)}
      />
      <span>{children}</span>
    </label>
  );
}

export interface SwitchProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
  disabled?: boolean;
}

export function Switch({ checked, onChange, label, disabled }: SwitchProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      className="ds-btn"
      data-variant={checked ? 'primary' : 'secondary'}
      data-size="sm"
      disabled={disabled}
      onClick={() => onChange(!checked)}
    >
      {checked ? '已开启' : '已关闭'}
    </button>
  );
}

export interface RadioCardProps {
  checked: boolean;
  onSelect: () => void;
  title: ReactNode;
  description?: ReactNode;
  meta?: ReactNode;
  disabled?: boolean;
  /**
   * Roving tabindex for a radiogroup: exactly one card in the group is in the
   * tab order so arrow keys can move the selection.
   */
  tabIndex?: number;
  onKeyDown?: (event: React.KeyboardEvent<HTMLButtonElement>) => void;
  id?: string;
}

export function RadioCard({
  checked,
  onSelect,
  title,
  description,
  meta,
  disabled,
  tabIndex = -1,
  onKeyDown,
  id,
}: RadioCardProps) {
  return (
    <button
      type="button"
      id={id}
      role="radio"
      aria-checked={checked}
      tabIndex={disabled ? -1 : tabIndex}
      className="ds-card-radio"
      disabled={disabled}
      onClick={onSelect}
      onKeyDown={onKeyDown}
    >
      <span className="ds-cr-check" aria-hidden="true">
        {checked ? <Icon name="check" size={12} /> : null}
      </span>
      <span className="ds-cr-title">{title}</span>
      {description ? <span className="ds-cr-desc">{description}</span> : null}
      {meta ? <span className="ds-cr-meta">{meta}</span> : null}
    </button>
  );
}
