import { useQueryClient } from "@tanstack/react-query";
import { Hourglass, Keyboard, MonitorCheck } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ChangeEvent, type KeyboardEvent, type PointerEvent } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { apiSend } from "../api/client";
import {
  clampView,
  isSpecialKey,
  streamUrl,
  toPage,
  zoomView,
  type ClientMessage,
  type ServerMessage,
  type View,
} from "../api/takeover";
import { Sheet } from "../components/Sheet";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { Skeleton } from "../components/Skeleton";
import { useToast } from "../components/ToastHost";
import { useMachine } from "../api/machine";

type Phase = "connecting" | "waiting" | "live" | "offhost" | "ended" | "dropped";

const ENDED_TEXT: Record<string, string> = {
  done: "Finished. The app checked the page.",
  site_done: "Marked as applied.",
  cancel: "Take over cancelled.",
  timeout: "Take over ended after 15 minutes without input.",
  restart: "Take over ended because the app restarted.",
};

/** Leaves the app for another one (the phone's screen-sharing app); a seam for tests. */
export const leave = { to: (url: string) => { window.location.href = url; } };

/** The Mac's address for a screen-sharing (VNC) app: the same name the phone reaches the app by. */
export const macScreenUrl = () => `vnc://${window.location.hostname}`;

/** A phone or tablet (touch first): reach the Mac's screen through a VNC app. A computer is taken to be
 * the Mac itself, where the real Chrome window simply comes to the front. */
export const onPhone = () => !!window.matchMedia?.("(pointer: coarse)").matches;

const SIGNIN_ENDED: Record<string, string> = {
  cancel: "Sign-in cancelled. The site still needs you to sign in.",
  timeout: "Sign-in closed after 15 minutes without input.",
  restart: "Sign-in closed because the app restarted.",
  done: "Not signed in yet: the site still shows its login page.",
};

const TAP_SLOP = 10; // px a finger may drift and still be a tap
const TAP_MS = 400;
const WHEEL_STEP = 4; // px of two-finger travel before a scroll is sent
const ONE: View = { scale: 1, tx: 0, ty: 0 };

/** The phone's live view of the app's browser tab, so the owner can finish a stuck application. */
export default function Takeover() {
  const machine = useMachine();
  const { appId = "" } = useParams();
  const signIn = Number(appId) < 0; // a site sign-in, not a job
  const back = signIn ? { label: "Back to Profile", to: "/profile" } : { label: "Back to the job", to: `/tracker/${appId}` };
  const qc = useQueryClient();
  const { show } = useToast();
  const [phase, setPhase] = useState<Phase>("connecting");
  const [warning, setWarning] = useState(false);
  const [host, setHost] = useState("");
  const [site, setSite] = useState(false);
  const [canAllow, setCanAllow] = useState(false);
  const [confirmDone, setConfirmDone] = useState(false);
  const [onMac, setOnMac] = useState(false);
  const [where, setWhere] = useState<"window" | "phone" | null>(null); // the job is being finished outside the live view
  const [closed, setClosed] = useState(false);
  const [siteUrl, setSiteUrl] = useState("");
  const [ended, setEnded] = useState<{ reason: string; status?: string } | null>(null);
  const [frameSrc, setFrameSrc] = useState("");
  const [frame, setFrame] = useState<{ w: number; h: number } | null>(null);
  const [view, setView] = useState<View>(ONE);
  const [finishing, setFinishing] = useState<"done" | "cancel" | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [filling, setFilling] = useState(false);
  const [params] = useSearchParams();
  const wantsWindow = useRef(params.get("window") === "1"); // "Fill on company site": straight to the big window

  const ws = useRef<WebSocket | null>(null);
  const phaseRef = useRef<Phase>("connecting");
  const finishingRef = useRef<"done" | "cancel" | null>(null);
  const frameRef = useRef<{ w: number; h: number } | null>(null);
  const viewRef = useRef<View>(ONE);
  const stage = useRef<HTMLDivElement>(null);
  const img = useRef<HTMLImageElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const composing = useRef(false);

  const changePhase = (p: Phase) => {
    phaseRef.current = p;
    setPhase(p);
  };
  const changeView = (v: View) => {
    viewRef.current = v;
    setView(v);
  };

  const finish = useCallback(
    (reason: string, status?: string) => {
      changePhase("ended");
      setWarning(false);
      setEnded({ reason, status });
      void qc.invalidateQueries();
    },
    [qc],
  );

  // One socket per attempt. A drop while the session is live (not ended, not finishing) is a reconnect state.
  useEffect(() => {
    changePhase("connecting");
    const sock = new WebSocket(streamUrl(appId));
    ws.current = sock;
    sock.onmessage = (ev) => {
      let m: ServerMessage;
      try {
        m = JSON.parse(String(ev.data));
      } catch {
        return;
      }
      if (m.type === "frame") {
        frameRef.current = { w: m.w, h: m.h };
        setFrame({ w: m.w, h: m.h });
        setFrameSrc(`data:image/jpeg;base64,${m.data}`);
        return;
      }
      if (m.type === "notice") {
        show({ text: m.text });
        return;
      }
      if (m.type !== "state") return;
      if (m.site) setSite(true);
      if (m.url) setSiteUrl(m.url);
      setWhere(m.where ?? null);
      setClosed(m.closed === true);
      if (m.state === "ended") return finish(m.reason ?? "done", m.status);
      if (m.state === "warning") {
        setWarning(true);
        if (phaseRef.current === "connecting") changePhase("live");
        return;
      }
      setWarning(false);
      if (m.state === "offhost") {
        setHost(m.host ?? "");
        setCanAllow(m.can_allow === true);
      }
      changePhase(m.state);
    };
    sock.onclose = () => {
      if (ws.current !== sock) return;
      if (phaseRef.current === "ended") return;
      // We ended it ourselves (Done or Cancel) and the server hung up before its "ended" message.
      if (finishingRef.current) return finish(finishingRef.current);
      changePhase("dropped");
    };
    return () => {
      sock.onclose = null;
      sock.onmessage = null;
      sock.close();
      if (ws.current === sock) ws.current = null;
    };
  }, [appId, attempt, finish, show]);

  const live = phase === "live" || phase === "offhost";

  /** Owner input: sent only while the page is the portal's; any input also dismisses the idle warning. */
  const send = (m: ClientMessage) => {
    if (phaseRef.current !== "live" || ws.current?.readyState !== WebSocket.OPEN) return;
    ws.current.send(JSON.stringify(m));
    setWarning(false);
  };

  /** Lets the page's current site through for this session (company-site take over only). */
  const allow = () => {
    if (ws.current?.readyState === WebSocket.OPEN) ws.current.send(JSON.stringify({ type: "allow", host } satisfies ClientMessage));
  };

  const point = (clientX: number, clientY: number) => {
    const el = img.current;
    return el ? toPage(clientX, clientY, el.getBoundingClientRect(), frameRef.current) : null;
  };

  // Touch: one finger taps; two fingers pinch-zoom, pan while zoomed, or scroll the page when not.
  const pts = useRef(new Map<number, { x: number; y: number }>());
  const tap = useRef<{ x: number; y: number; t: number; ok: boolean } | null>(null);
  const pinch = useRef<{ d: number; mx: number; my: number } | null>(null);
  const scrollAcc = useRef(0);

  const pair = () => {
    const [a, b] = [...pts.current.values()];
    return { d: Math.hypot(a.x - b.x, a.y - b.y), mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2 };
  };

  const onDown = (e: PointerEvent) => {
    pts.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pts.current.size === 1) tap.current = { x: e.clientX, y: e.clientY, t: Date.now(), ok: true };
    else {
      if (tap.current) tap.current.ok = false;
      pinch.current = pair();
      scrollAcc.current = 0;
    }
  };

  const onMove = (e: PointerEvent) => {
    if (!pts.current.has(e.pointerId)) return;
    pts.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pts.current.size === 1 && tap.current?.ok) {
      if (Math.hypot(e.clientX - tap.current.x, e.clientY - tap.current.y) > TAP_SLOP) tap.current.ok = false;
      return;
    }
    if (pts.current.size < 2 || !pinch.current) return;
    const now = pair();
    const prev = pinch.current;
    pinch.current = now;
    const box = stage.current?.getBoundingClientRect();
    const ratio = prev.d > 0 ? now.d / prev.d : 1;
    if (box && Math.abs(ratio - 1) > 0.01) {
      changeView(zoomView(viewRef.current, ratio, now.mx - box.left, now.my - box.top, box.width, box.height));
    } else if (box && viewRef.current.scale > 1) {
      const v = viewRef.current;
      changeView(clampView({ ...v, tx: v.tx + now.mx - prev.mx, ty: v.ty + now.my - prev.my }, box.width, box.height));
    } else {
      scrollAcc.current += prev.my - now.my; // fingers up scrolls the page down
      if (Math.abs(scrollAcc.current) >= WHEEL_STEP) {
        const p = point(now.mx, now.my);
        if (p) send({ type: "wheel", x: p.x, y: p.y, dy: scrollAcc.current });
        scrollAcc.current = 0;
      }
    }
  };

  const onUp = (e: PointerEvent) => {
    const t = tap.current;
    const had = pts.current.delete(e.pointerId);
    if (pts.current.size < 2) pinch.current = null;
    if (!had || !t || !t.ok || pts.current.size > 0) return;
    tap.current = null;
    if (Date.now() - t.t > TAP_MS) return;
    const p = point(e.clientX, e.clientY);
    if (p) send({ type: "tap", x: p.x, y: p.y });
  };

  const onCancel = (e: PointerEvent) => {
    pts.current.delete(e.pointerId);
    pinch.current = null;
    tap.current = null;
  };

  const onWheel = (e: React.WheelEvent) => {
    const p = point(e.clientX, e.clientY);
    if (p) send({ type: "wheel", x: p.x, y: p.y, dy: e.deltaY });
  };

  // The hidden input keeps the iOS keyboard available. Typed text and keys go straight to the socket.
  const onText = (e: ChangeEvent<HTMLInputElement>) => {
    if (composing.current) return;
    const text = e.target.value;
    e.target.value = "";
    if (text) send({ type: "text", text });
  };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.nativeEvent.isComposing || !isSpecialKey(e.key)) return;
    e.preventDefault();
    send({ type: "key", key: e.key });
  };

  const end = async (kind: "done" | "cancel") => {
    finishingRef.current = kind;
    setFinishing(kind);
    try {
      await apiSend("POST", `/api/takeover/${appId}/${kind}`);
      // The socket's "ended" message normally follows; if the socket is already gone, say so ourselves.
      if (phaseRef.current !== "ended" && ws.current?.readyState !== WebSocket.OPEN) finish(kind);
    } catch (e) {
      finishingRef.current = null;
      setFinishing(null);
      show({ text: e instanceof Error && e.message ? e.message : `Couldn't reach the ${machine}` });
    }
  };

  /** Sign in on the Mac's own screen: real touch, so press-and-hold and drag checks work. */
  const openMacScreen = async () => {
    try {
      await apiSend("POST", `/api/takeover/${appId}/mac-screen`);
      setOnMac(true);
      if (onPhone() && machine === "Mac") leave.to(macScreenUrl());
    } catch (e) {
      show({ text: e instanceof Error && e.message ? e.message : `Couldn't reach the ${machine}` });
    }
  };

  // On a phone the live view has its own Fill button; on the computer the real window opens by itself.
  useEffect(() => {
    if (!wantsWindow.current || phase !== "live" || where || onPhone()) return;
    wantsWindow.current = false;
    void openMacScreen();
  });

  /** Fills the page now open from the saved answers; Next and Submit stay the owner's. */
  const fillPage = async () => {
    setFilling(true);
    try {
      const got = await apiSend<{ text: string }>("POST", `/api/takeover/${appId}/fill`);
      show({ text: got.text });
    } catch (e) {
      show({ text: e instanceof Error && e.message ? e.message : `Couldn't reach the ${machine}` });
    } finally {
      setFilling(false);
    }
  };
  const fillButton = site && live && where !== "phone" && !closed && (
    <button type="button" className="btn sec" disabled={filling || phase !== "live"} onClick={() => void fillPage()}>
      {filling ? "Filling…" : "Fill this page"}
    </button>
  );

  /** The company's page in this device's own browser: the take over waits here for "I submitted it". */
  const ownBrowser = () => {
    apiSend("POST", `/api/takeover/${appId}/own-browser`).catch((e) =>
      show({ text: e instanceof Error && e.message ? e.message : `Couldn't reach the ${machine}` }));
  };

  const retry = () => {
    finishingRef.current = null;
    setAttempt((n) => n + 1);
  };

  const buttons = (
    <div className="to-bar">
      {live && !where && (
        <button type="button" className="btn sec" aria-label="Keyboard" onClick={() => input.current?.focus()}>
          <Keyboard size={20} aria-hidden="true" />
        </button>
      )}
      {live && (
        <button type="button" className="btn pri" disabled={finishing !== null || phase !== "live"} onClick={() => (site ? setConfirmDone(true) : end("done"))}>
          {site ? "I submitted it" : signIn ? "I'm signed in" : "I'm done"}
        </button>
      )}
      <button type="button" className="btn sec" disabled={finishing !== null} onClick={() => end("cancel")}>Cancel</button>
    </div>
  );
  const phone = onPhone();
  const windowLabel = phone && machine === "Mac" ? "Open on the Mac's screen" : "Open in Chrome window";
  const ownLink = phone && site && /^https?:/i.test(siteUrl) && (
    <a className="btn sec" href={siteUrl} target="_blank" rel="noopener noreferrer" onClick={ownBrowser}>
      Open in this phone's browser
    </a>
  );
  const macHint = signIn && (live || phase === "waiting") && (
    onMac && !phone ? (
      <p className="t-meta to-mac" role="status">
        The sign-in page is open in the app's Chrome window on this {machine}. Sign in there; this page updates by itself.
      </p>
    ) : (
      <p className="t-meta to-mac">
        Check won't work here (press and hold, sliders)?{" "}
        <button type="button" className="btn ter" onClick={() => void openMacScreen()}>
          {phone ? `Open ${machine} screen` : "Use the real Chrome window"}
        </button>
        {phone && <><br />Needs Screen Sharing on the Mac and a VNC app on this phone (Help › Sign in from your phone).</>}
      </p>
    )
  );

  if (phase === "ended" && ended) {
    return (
      <div className="screen to">
        <EmptyState
          icon={MonitorCheck}
          title={signIn
            ? (ended.status === "signed_in" ? "Signed in. Waiting jobs on this site carry on now." : SIGNIN_ENDED[ended.reason] ?? "Not signed in yet.")
            : ENDED_TEXT[site && ended.reason === "done" ? "site_done" : ended.reason] ?? "Take over ended."}
          hint={!signIn && ended.status ? `Status: ${ended.status}` : undefined}
          action={back}
        />
      </div>
    );
  }
  if (phase === "dropped") {
    return (
      <div className="screen to">
        {onMac
          ? <ErrorState title={`Signing in on the ${machine}'s screen`} message="Finish signing in there; it closes by itself once you're in. Come back and tap Retry to see the result." onRetry={retry} />
          : <ErrorState title="Connection lost" message={`The live view dropped. The session may still be running on the ${machine}.`} onRetry={retry} />}
        <Link to={back.to} className="back">‹ {back.label}</Link>
      </div>
    );
  }
  if (phase === "connecting") return <div className="screen to"><Skeleton block lines={4} /></div>;
  if (phase === "waiting") {
    return (
      <div className="screen to">
        <EmptyState icon={Hourglass} title={signIn ? "Opening the sign-in page…" : "Waiting for the current application to finish"}
          hint={signIn ? "Sign in on the page that appears; it closes by itself when you're in." : `Take over starts as soon as the ${machine} is free.`} />
        {macHint}
        {buttons}
      </div>
    );
  }

  const doneSheet = (
    <Sheet open={confirmDone} onClose={() => setConfirmDone(false)} title="Mark this job as applied?">
      <div className="btns">
        <button type="button" className="btn pri" onClick={() => { setConfirmDone(false); void end("done"); }}>Yes, mark applied</button>
        <button type="button" className="btn sec" onClick={() => setConfirmDone(false)}>Not yet</button>
      </div>
    </Sheet>
  );
  if (where) {
    const finish = site ? "I submitted it" : "I'm done";
    return (
      <div className="screen to">
        <EmptyState
          icon={MonitorCheck}
          title={closed ? "The page was closed"
            : where === "phone" ? "Finish it in this phone's browser" : `The page is open in Chrome on the ${machine}`}
          hint={closed ? `Did you submit it? Tap ${finish}, or Cancel to put the job back.`
            : where === "phone"
              ? `Fill it in and submit it there, then come back and tap ${finish}. Your resume is not attached for you there.`
              : site ? `Open the application form there and press Fill this page on the JobiFy bar. Check the yellow boxes, answer the red ones, submit it yourself, then come back and tap ${finish}.`
              : `Fill it in and submit it there, then come back and tap ${finish}. When the site asks for your resume, it is attached for you.`}
        />
        {!closed && (
          <div className="btns">
            <button type="button" className="btn sec" onClick={() => void openMacScreen()}>
              {where === "window" ? "Show the window again" : windowLabel}
            </button>
            {fillButton}
            {ownLink}
          </div>
        )}
        {phone && machine === "Mac" && !closed && (
          <p className="t-meta to-mac">The {machine}'s screen needs Screen Sharing on the Mac and a VNC app on this phone (Help › Sign in from your phone).</p>
        )}
        {warning && <div className="to-warn" role="alert">This take over ends in 2 minutes. Tap Show the window again to keep it.</div>}
        {buttons}
        {doneSheet}
      </div>
    );
  }

  return (
    <div className="screen to">
      {!signIn && (
        <div className="btns to-out">
          <button type="button" className="btn sec" onClick={() => void openMacScreen()}>{windowLabel}</button>
          {fillButton}
          {ownLink}
        </div>
      )}
      {warning && (
        <div className="to-warn" role="alert">
          This session ends in 2 minutes without input. Tap the screen to keep it.
        </div>
      )}
      <div className="to-stage" ref={stage} onWheel={onWheel}>
        {frameSrc && (
          <img
            ref={img}
            className="to-frame"
            src={frameSrc}
            alt="Live view of the browser tab"
            draggable={false}
            style={{
              transform: `translate(${view.tx}px, ${view.ty}px) scale(${view.scale})`,
              aspectRatio: frame ? `${frame.w} / ${frame.h}` : undefined,
              visibility: phase === "offhost" ? "hidden" : "visible",
            }}
            onPointerDown={onDown}
            onPointerMove={onMove}
            onPointerUp={onUp}
            onPointerCancel={onCancel}
          />
        )}
        {phase === "offhost" && (
          <div className="to-off" role="status">
            {canAllow ? (
              <>
                <p>This page left the company site ({host})</p>
                <button type="button" className="btn sec" onClick={allow}>Allow</button>
              </>
            ) : (
              <>This step is on {host}. Finish on the laptop or Cancel.</>
            )}
          </div>
        )}
      </div>
      <input
        ref={input}
        className="to-input"
        aria-label="Type into the page"
        autoCapitalize="off"
        autoCorrect="off"
        autoComplete="off"
        spellCheck={false}
        enterKeyHint="enter"
        onChange={onText}
        onKeyDown={onKey}
        onCompositionStart={() => { composing.current = true; }}
        onCompositionEnd={(e) => {
          composing.current = false;
          const text = e.currentTarget.value;
          e.currentTarget.value = "";
          if (text) send({ type: "text", text });
        }}
      />
      {macHint}
      {buttons}
      {doneSheet}
    </div>
  );
}
