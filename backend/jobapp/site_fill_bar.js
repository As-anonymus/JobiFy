// The small JobiFy bar on a company's page. Runs in its own script world; only a real press by a person counts.
(() => {
  if (window.top !== window || !/^https?:$/.test(location.protocol) || globalThis.jobifySay) return;
  const host = document.createElement("div");
  host.style.cssText = "all:initial;position:fixed;right:16px;bottom:16px;z-index:2147483647";
  const root = host.attachShadow({ mode: "closed" });
  const sheet = new CSSStyleSheet(); // not an inline style: many sites forbid those
  sheet.replaceSync(`
    .bar{font:13px/1.4 -apple-system,"Segoe UI",sans-serif;background:#18181b;color:#fff;border-radius:12px;padding:10px 12px;
      box-shadow:0 8px 24px rgba(0,0,0,.3);display:grid;gap:8px;max-width:260px}
    .row{display:flex;gap:8px;align-items:center}
    b{flex:1}
    button{font:inherit;font-weight:600;border:0;border-radius:8px;padding:7px 10px;cursor:pointer;background:#5b5ef0;color:#fff}
    button.quiet{background:#3f3f46}
    button.x{background:none;padding:2px 6px}
    button:disabled{opacity:.6;cursor:default}
    button:focus-visible{outline:2px solid #fff;outline-offset:2px}
    p{margin:0;color:#d4d4d8}
    .small .more,[hidden]{display:none}
  `);
  root.adoptedStyleSheets = [sheet];
  const make = (tag, cls, text, into) => {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text) el.textContent = text;
    into.appendChild(el);
    return el;
  };
  const bar = make("div", "bar", "", root);
  bar.setAttribute("role", "region");
  bar.setAttribute("aria-label", "JobiFy");
  const head = make("div", "row", "", bar);
  make("b", "", "JobiFy", head);
  const size = make("button", "x", "\u2013", head);
  size.setAttribute("aria-label", "Make smaller");
  const status = make("p", "more", "Fills the empty boxes from your saved answers. You check it and submit.", bar);
  status.setAttribute("role", "status");
  const acts = make("div", "row more", "", bar);
  const fill = make("button", "fill", "Fill this page", acts);
  const learn = make("button", "quiet learn", "Save my answers", acts);
  learn.hidden = true;
  const ask = (what, busy) => (e) => {
    if (!e.isTrusted) return;
    status.textContent = busy;
    fill.disabled = learn.disabled = true;
    globalThis.jobifyCall(JSON.stringify({ do: what }));
  };
  fill.addEventListener("click", ask("fill", "Filling…"));
  learn.addEventListener("click", ask("learn", "Saving…"));
  size.addEventListener("click", (e) => {
    const small = bar.classList.toggle("small");
    size.textContent = small ? "+" : "\u2013";
    size.setAttribute("aria-label", small ? "Make larger" : "Make smaller");
  });
  globalThis.jobifySay = (text) => {
    status.textContent = text;
    fill.disabled = learn.disabled = false;
    learn.hidden = false;
  };
  const show = () => { if (!host.isConnected && document.documentElement) document.documentElement.appendChild(host); };
  show();
  document.addEventListener("DOMContentLoaded", show);
  setInterval(show, 2000); // some sites rebuild the whole page
})();
