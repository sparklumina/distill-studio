import { useEffect, useState } from 'react';
import type { RefObject } from 'react';

export type Breakpoint = 'xs' | 'sm' | 'md' | 'lg';

export function breakpointFor(width: number): Breakpoint {
  if (width < 480) return 'xs';
  if (width < 768) return 'sm';
  if (width < 1024) return 'md';
  return 'lg';
}

/**
 * Write `data-bp` from the container width, not the window: an embedded
 * Studio may be narrower than the host viewport.
 */
export function useContainerBreakpoint(ref: RefObject<HTMLElement | null>): void {
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const apply = (width: number) => {
      element.dataset.bp = breakpointFor(width);
    };
    const initial = element.getBoundingClientRect().width;
    apply(initial > 0 ? initial : window.innerWidth);

    if (typeof ResizeObserver !== 'undefined') {
      const observer = new ResizeObserver((entries) => {
        const width = entries[0]?.contentRect.width ?? 0;
        if (width > 0) apply(width);
      });
      observer.observe(element);
      return () => observer.disconnect();
    }

    const onResize = () => {
      const width = element.getBoundingClientRect().width;
      apply(width > 0 ? width : window.innerWidth);
    };
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, [ref]);
}

function isBreakpoint(value: string | undefined): value is Breakpoint {
  return value === 'xs' || value === 'sm' || value === 'md' || value === 'lg';
}

/**
 * Follow the nearest mounted root's `data-bp`. The shell writes it from the
 * container width (so an embed answers with its host width), and pages that
 * must match the shell read it instead of measuring their own content column.
 * `null` means the root has not been measured yet; callers treat that as the
 * widest layout to match the shell's pre-measurement render.
 */
export function useRootBreakpoint(ref: RefObject<HTMLElement | null>): Breakpoint | null {
  const [breakpoint, setBreakpoint] = useState<Breakpoint | null>(null);

  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const root = element.closest<HTMLElement>('.distill-studio-root');
    if (!root) {
      setBreakpoint(null);
      return;
    }

    const read = () => {
      const value = root.dataset.bp;
      setBreakpoint(isBreakpoint(value) ? value : null);
    };
    read();

    if (typeof MutationObserver === 'undefined') return;
    const observer = new MutationObserver(read);
    observer.observe(root, { attributes: true, attributeFilter: ['data-bp'] });
    return () => observer.disconnect();
  }, [ref]);

  return breakpoint;
}
