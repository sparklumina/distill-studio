import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { Button, IconButton } from './Button';

const FOCUSABLE =
  'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * Whether a matched element can actually receive focus.
 *
 * `querySelectorAll` alone is not enough: a sidebar link hidden by a
 * responsive rule still matches `a[href]`, focusing it silently fails, and the
 * Tab loop then escapes to the document body or the skip link. jsdom reports
 * an empty `getClientRects()` for every element, so visibility is resolved by
 * walking the ancestor chain and reading the computed `display`/`visibility`
 * together with the `hidden` and `inert` attributes. The selector already
 * excludes disabled controls and `tabindex="-1"` elements.
 */
function isVisibleFocusable(element: HTMLElement): boolean {
  if (typeof window === 'undefined' || typeof window.getComputedStyle !== 'function') {
    return true;
  }
  let node: HTMLElement | null = element;
  while (node) {
    if (node.hidden || node.hasAttribute('inert')) return false;
    const style = window.getComputedStyle(node);
    if (
      style.display === 'none' ||
      style.visibility === 'hidden' ||
      style.visibility === 'collapse'
    ) {
      return false;
    }
    node = node.parentElement;
  }
  return true;
}

function focusables(root: HTMLElement | null): HTMLElement[] {
  if (!root) return [];
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(isVisibleFocusable);
}

/**
 * Resolve the token scope from the component's own place in the tree.
 *
 * An inert anchor span stays in the page subtree; its nearest
 * `.distill-studio-root` is the mounted app (or embed) that owns the design
 * tokens. Portalling there keeps every `var(...)` in the overlay resolving,
 * and `closest()` keeps concurrent roots isolated. Units rendered without a
 * root fall back to `document.body`.
 *
 * The target is resolved in a layout effect so the portal can mount in the
 * same paint as the open state, and the anchor persists while closed so
 * reopening never flashes a body-level overlay.
 */
function useTokenScope(anchor: HTMLSpanElement | null): HTMLElement | null {
  const [target, setTarget] = useState<HTMLElement | null>(null);

  useLayoutEffect(() => {
    if (!anchor) {
      setTarget(null);
      return;
    }
    const root = anchor.closest('.distill-studio-root');
    setTarget(root instanceof HTMLElement ? root : document.body);
  }, [anchor]);

  return target;
}

/**
 * Shared modal behaviour: initial focus, Tab cycling, Escape (unless busy),
 * background scroll lock and focus restoration on close.
 */
export function useModalFocus(
  open: boolean,
  containerRef: React.RefObject<HTMLElement | null>,
  onClose: () => void,
  busy: boolean,
  ready = true,
): void {
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  const busyRef = useRef(busy);
  busyRef.current = busy;

  useEffect(() => {
    if (!open || !ready) return;
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const container = containerRef.current;
    const autofocus = container?.querySelector<HTMLElement>('[data-autofocus]');
    const preferred = autofocus && isVisibleFocusable(autofocus) ? autofocus : undefined;
    const initial = preferred ?? focusables(container)[0] ?? container;
    initial?.focus();

    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !busyRef.current) {
        event.stopPropagation();
        closeRef.current();
        return;
      }
      if (event.key !== 'Tab') return;
      const items = focusables(containerRef.current);
      if (items.length === 0) {
        event.preventDefault();
        containerRef.current?.focus();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement as HTMLElement | null;
      // Focus may sit outside the drawer, or on a node that is not part of the
      // visible loop (the panel itself, a heading). Wrap it back in rather than
      // letting the browser move focus to the page behind the dialog.
      const inLoop = active !== null && items.includes(active);
      if (event.shiftKey && (!inLoop || active === first)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (!inLoop || active === last)) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener('keydown', onKeyDown, true);
    return () => {
      document.removeEventListener('keydown', onKeyDown, true);
      document.body.style.overflow = previousOverflow;
      previous?.focus?.();
    };
  }, [open, containerRef, ready]);
}

export interface DialogProps {
  open: boolean;
  title: string;
  onClose: () => void;
  /** While busy the dialog cannot be dismissed with Escape or the overlay. */
  busy?: boolean;
  children: ReactNode;
  footer?: ReactNode;
  size?: 'sm' | 'md' | 'lg';
  /** A short sentence describing the dialog contents. */
  description?: string;
}

export function Dialog({
  open,
  title,
  onClose,
  busy = false,
  children,
  footer,
  size = 'md',
  description,
}: DialogProps) {
  const panelRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const descId = useId();
  const [anchor, setAnchor] = useState<HTMLSpanElement | null>(null);
  const portalTarget = useTokenScope(anchor);
  useModalFocus(open, panelRef, onClose, busy, portalTarget !== null);

  if (typeof document === 'undefined') return null;

  // The anchor stays mounted while closed so the token root is resolved
  // before the first open and the target is stable across re-renders.
  const anchorNode = <span ref={setAnchor} hidden aria-hidden="true" />;
  if (!open || !portalTarget) return anchorNode;

  return (
    <>
      {anchorNode}
      {createPortal(
        <div
          className="ds-overlay"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !busy) onClose();
          }}
        >
          <div
            ref={panelRef}
            className="ds-modal"
            data-size={size === 'md' ? undefined : size}
            role="dialog"
            aria-modal="true"
            aria-labelledby={titleId}
            aria-describedby={description ? descId : undefined}
            tabIndex={-1}
          >
            <div className="ds-m-head">
              <h2 id={titleId} tabIndex={-1}>
                {title}
              </h2>
              <IconButton label="关闭" icon="x" onClick={onClose} disabled={busy} />
            </div>
            <div className="ds-m-body">
              {description ? (
                <p id={descId} className="ds-small ds-muted" style={{ marginBottom: 12 }}>
                  {description}
                </p>
              ) : null}
              {children}
            </div>
            {footer ? <div className="ds-m-foot">{footer}</div> : null}
          </div>
        </div>,
        portalTarget,
      )}
    </>
  );
}

export interface DrawerProps {
  open: boolean;
  title: string;
  onClose: () => void;
  busy?: boolean;
  children: ReactNode;
  footer?: ReactNode;
  description?: string;
}

export function Drawer({
  open,
  title,
  onClose,
  busy = false,
  children,
  footer,
  description,
}: DrawerProps) {
  const panelRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const descId = useId();
  const [anchor, setAnchor] = useState<HTMLSpanElement | null>(null);
  const portalTarget = useTokenScope(anchor);
  useModalFocus(open, panelRef, onClose, busy, portalTarget !== null);

  if (typeof document === 'undefined') return null;

  const anchorNode = <span ref={setAnchor} hidden aria-hidden="true" />;
  if (!open || !portalTarget) return anchorNode;

  return (
    <>
      {anchorNode}
      {createPortal(
        <div
          className="ds-drawer-overlay"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !busy) onClose();
          }}
        >
          <div
            ref={panelRef}
            className="ds-drawer"
            role="dialog"
            aria-modal="true"
            aria-labelledby={titleId}
            aria-describedby={description ? descId : undefined}
            tabIndex={-1}
          >
            <div className="ds-d-head">
              <h2 id={titleId} tabIndex={-1}>
                {title}
              </h2>
              <IconButton label="关闭" icon="x" onClick={onClose} disabled={busy} />
            </div>
            <div className="ds-d-body">
              {description ? (
                <p id={descId} className="ds-small ds-muted" style={{ marginBottom: 12 }}>
                  {description}
                </p>
              ) : null}
              {children}
            </div>
            {footer ? <div className="ds-m-foot">{footer}</div> : null}
          </div>
        </div>,
        portalTarget,
      )}
    </>
  );
}

export interface ConfirmDialogProps {
  open: boolean;
  title: string;
  description?: ReactNode;
  confirmLabel: string;
  cancelLabel?: string;
  danger?: boolean;
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
  children?: ReactNode;
}

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel,
  cancelLabel = '取消',
  danger = false,
  busy = false,
  onConfirm,
  onCancel,
  children,
}: ConfirmDialogProps) {
  return (
    <Dialog
      open={open}
      title={title}
      onClose={onCancel}
      busy={busy}
      size="sm"
      footer={
        <>
          <Button variant="secondary" onClick={onCancel} disabled={busy} data-autofocus={danger}>
            {cancelLabel}
          </Button>
          <Button
            variant={danger ? 'danger' : 'primary'}
            onClick={onConfirm}
            loading={busy}
            data-autofocus={!danger}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      {description ? (
        <div className="ds-small ds-muted" style={{ marginBottom: 8 }}>
          {description}
        </div>
      ) : null}
      {children}
    </Dialog>
  );
}
