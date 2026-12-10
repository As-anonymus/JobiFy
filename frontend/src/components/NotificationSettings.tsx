import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, apiSend } from "../api/client";
import { useToast } from "./ToastHost";

const supported = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
const standaloneOff = () => (navigator as Navigator & { standalone?: boolean }).standalone === false;

/** base64url VAPID key to the bytes pushManager.subscribe wants. */
function keyBytes(b64: string): Uint8Array<ArrayBuffer> {
  const raw = atob(b64.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(b64.length / 4) * 4, "="));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

const getSub = async () => (await navigator.serviceWorker.ready).pushManager.getSubscription();

/** Profile → Settings: turn push notifications on or off for this device, and send a test. */
export function NotificationSettings() {
  const qc = useQueryClient();
  const { show } = useToast();
  const ok = supported();
  const ios = standaloneOff();
  const status = useQuery({
    queryKey: ["push-status"],
    enabled: ok && !ios,
    queryFn: async () => {
      const sub = await getSub();
      if (!sub) return false;
      const r = await apiGet<{ subscribed: boolean }>(`/api/push/status?endpoint=${encodeURIComponent(sub.endpoint)}`);
      return r.subscribed;
    },
  });
  const done = () => qc.invalidateQueries({ queryKey: ["push-status"] });
  const fail = (e: unknown) => show({ text: e instanceof Error ? e.message : "Request failed" });
  const enable = useMutation({
    mutationFn: async () => {
      if ((await Notification.requestPermission()) !== "granted") throw new Error("Notifications are blocked for this app");
      const { key } = await apiGet<{ key: string }>("/api/push/key");
      const reg = await navigator.serviceWorker.ready;
      const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key) });
      const j = sub.toJSON();
      await apiSend<void>("POST", "/api/push/subscribe", { endpoint: j.endpoint, keys: { p256dh: j.keys?.p256dh, auth: j.keys?.auth } });
    },
    onSuccess: done,
    onError: fail,
  });
  const disable = useMutation({
    mutationFn: async () => {
      const sub = await getSub();
      if (!sub) return;
      await apiSend<void>("DELETE", "/api/push/subscribe", { endpoint: sub.endpoint });
      await sub.unsubscribe();
    },
    onSuccess: done,
    onError: fail,
  });
  const test = useMutation({
    mutationFn: () => apiSend<{ sent: number }>("POST", "/api/push/test"),
    onSuccess: (r) => show({ text: r.sent > 0 ? "Test sent" : "No device to send to" }),
    onError: fail,
  });
  const on = status.data === true;
  return (
    <div className="set">
      <div className="main">
        <div className="t">Notifications</div>
        {!ok && !ios && <div className="xs muted">Not supported in this browser</div>}
        {ios && <div className="xs muted">On iPhone, add the app to your Home Screen (Share, then Add to Home Screen) and open it from there to turn on notifications.</div>}
        {ok && !ios && (
          <div className="btns">
            {on ? (
              <>
                <button type="button" className="btn sec" disabled={disable.isPending} onClick={() => disable.mutate()}>Disable</button>
                <button type="button" className="btn sec" disabled={test.isPending} onClick={() => test.mutate()}>Send test</button>
              </>
            ) : (
              <button type="button" className="btn sec" disabled={enable.isPending || status.isLoading} onClick={() => enable.mutate()}>Enable</button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
