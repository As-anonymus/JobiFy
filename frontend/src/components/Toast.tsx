import { useCallback } from "react";
import { useToast as useToastHost } from "./ToastHost";

/** The older string-only toast call, now drawn by the single `ToastHost`. Screens move to
 * `useToast().show` from `./ToastHost` as they are restyled. */
export function useToast(): (message: string) => void {
  const { show } = useToastHost();
  return useCallback((text: string) => show({ text }), [show]);
}
