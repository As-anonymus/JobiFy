/** Take over wire protocol (plan: "Take over wire protocol"). Nothing here logs or stores what the owner types or any frame. */

export type TakeoverState = "waiting" | "live" | "offhost" | "warning" | "ended";
export type EndReason = "done" | "cancel" | "timeout" | "restart";

export type ServerMessage =
  | { type: "state"; state: TakeoverState; host?: string; reason?: EndReason | string; status?: string; site?: boolean; can_allow?: boolean; where?: "window" | "phone"; closed?: boolean; url?: string }
  | { type: "notice"; text: string }
  | { type: "frame"; data: string; w: number; h: number };

export const SPECIAL_KEYS = ["Enter", "Backspace", "Tab", "Escape", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"] as const;
export type SpecialKey = (typeof SPECIAL_KEYS)[number];
export const isSpecialKey = (k: string): k is SpecialKey => (SPECIAL_KEYS as readonly string[]).includes(k);

export type ClientMessage =
  | { type: "tap"; x: number; y: number }
  | { type: "text"; text: string }
  | { type: "key"; key: SpecialKey }
  | { type: "wheel"; x: number; y: number; dy: number }
  | { type: "allow"; host: string };

/** Same origin, `ws(s)://<host>/api/takeover/{id}/stream`; the session cookie authenticates. */
export function streamUrl(appId: string | number, loc: Pick<Location, "protocol" | "host"> = window.location): string {
  return `${loc.protocol === "https:" ? "wss" : "ws"}://${loc.host}/api/takeover/${appId}/stream`;
}

export interface Rect { left: number; top: number; width: number; height: number }

/** A touch or click point on screen → page CSS pixels. `rect` is the frame element's bounding rect as it is
 * drawn now, so it already includes the local pinch-zoom scale and pan; `frame` is the page size from the
 * newest frame. Returns null for a point outside the frame (or before the first frame). */
export function toPage(clientX: number, clientY: number, rect: Rect, frame: { w: number; h: number } | null): { x: number; y: number } | null {
  if (!frame || rect.width <= 0 || rect.height <= 0) return null;
  const fx = (clientX - rect.left) / rect.width;
  const fy = (clientY - rect.top) / rect.height;
  if (fx < 0 || fx > 1 || fy < 0 || fy > 1) return null;
  return { x: fx * frame.w, y: fy * frame.h };
}

export const MIN_ZOOM = 1;
export const MAX_ZOOM = 4;

export interface View { scale: number; tx: number; ty: number }

/** Zoom by `ratio` around the screen point (cx, cy) inside a viewport of the given size, then keep the
 * frame covering the viewport. The frame is drawn with `translate(tx,ty) scale(s)` from its top-left. */
export function zoomView(v: View, ratio: number, cx: number, cy: number, vw: number, vh: number): View {
  const scale = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, v.scale * ratio));
  const k = scale / v.scale;
  return clampView({ scale, tx: cx - (cx - v.tx) * k, ty: cy - (cy - v.ty) * k }, vw, vh);
}

export function clampView(v: View, vw: number, vh: number): View {
  const minTx = vw - vw * v.scale;
  const minTy = vh - vh * v.scale;
  return { scale: v.scale, tx: Math.min(0, Math.max(minTx, v.tx)), ty: Math.min(0, Math.max(minTy, v.ty)) };
}
