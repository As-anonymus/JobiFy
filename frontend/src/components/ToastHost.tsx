import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

/** How long a toast stays: plain messages, and messages with Undo. */
export const TOAST_MS = 4000;
export const UNDO_MS = 5000;

export interface ToastOptions {
  text: string;
  /** Reverses the action. A rejection replaces the toast with "Can't undo". */
  undo?: () => Promise<void>;
}
interface ToastApi {
  show: (opts: ToastOptions) => void;
}
type Current = ToastOptions & { id: number };

const ToastContext = createContext<ToastApi | null>(null);

/** The app's single toast host: one message at a time; a new one replaces the old. Mount once. */
export function ToastHost({ children }: { children: ReactNode }) {
  const [current, setCurrent] = useState<Current | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const seq = useRef(0);

  const show = useCallback((opts: ToastOptions) => {
    clearTimeout(timer.current);
    const id = ++seq.current;
    setCurrent({ ...opts, id });
    timer.current = setTimeout(() => setCurrent((c) => (c?.id === id ? null : c)), opts.undo ? UNDO_MS : TOAST_MS);
  }, []);
  useEffect(() => () => clearTimeout(timer.current), []);

  const undo = async () => {
    if (!current?.undo) return;
    const run = current.undo;
    clearTimeout(timer.current);
    setCurrent(null); // hide at once so Undo cannot be tapped twice
    try {
      await run();
    } catch {
      show({ text: "Can't undo" });
    }
  };

  const api = useMemo(() => ({ show }), [show]);
  return (
    <ToastContext.Provider value={api}>
      {children}
      {current && (
        <div className="toast" role="status" key={current.id}>
          <span>{current.text}</span>
          {current.undo && (
            <button type="button" className="undo" onClick={undo}>
              Undo
            </button>
          )}
        </div>
      )}
    </ToastContext.Provider>
  );
}

export function useToast(): ToastApi {
  const api = useContext(ToastContext);
  if (!api) throw new Error("useToast must be used inside <ToastHost>");
  return api;
}
