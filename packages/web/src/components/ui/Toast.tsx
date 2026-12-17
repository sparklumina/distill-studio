import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import type { ReactNode } from 'react';
import { Icon } from './icons';

export type ToastTone = 'success' | 'error' | 'info';

interface ToastItem {
  id: number;
  message: string;
  tone: ToastTone;
}

interface ToastApi {
  push: (message: string, tone?: ToastTone) => void;
}

const ToastContext = createContext<ToastApi | null>(null);

/** Success and info toasts fade after 1.8s; errors stay for 5s. */
const DURATION: Record<ToastTone, number> = {
  success: 1800,
  info: 1800,
  error: 5000,
};

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const nextId = useRef(1);
  const timers = useRef(new Set<ReturnType<typeof setTimeout>>());

  useEffect(() => {
    const current = timers.current;
    return () => {
      current.forEach((timer) => clearTimeout(timer));
      current.clear();
    };
  }, []);

  const dismiss = useCallback((id: number) => {
    setItems((current) => current.filter((item) => item.id !== id));
  }, []);

  const push = useCallback(
    (message: string, tone: ToastTone = 'success') => {
      const id = nextId.current++;
      setItems((current) => [...current.slice(-2), { id, message, tone }]);
      const timer = setTimeout(() => {
        dismiss(id);
        timers.current.delete(timer);
      }, DURATION[tone]);
      timers.current.add(timer);
    },
    [dismiss],
  );

  const api = useMemo(() => ({ push }), [push]);

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className="ds-toast-wrap" aria-live="polite" aria-atomic="false">
        {items.map((item) => (
          <div
            key={item.id}
            className="ds-toast"
            data-tone={item.tone === 'error' ? 'fail' : undefined}
            role={item.tone === 'error' ? 'alert' : 'status'}
          >
            <Icon name={item.tone === 'error' ? 'alert' : 'check'} size={14} />
            <span className="ds-grow">{item.message}</span>
            {item.tone === 'error' ? (
              <button
                type="button"
                className="ds-icon-btn"
                aria-label="关闭提示"
                onClick={() => dismiss(item.id)}
              >
                <Icon name="x" size={14} />
              </button>
            ) : null}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastApi {
  const api = useContext(ToastContext);
  if (!api) {
    // Toasts are decorative; a missing provider should not crash a page.
    return { push: () => undefined };
  }
  return api;
}
