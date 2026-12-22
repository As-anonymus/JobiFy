// Reads a form and marks its boxes for site_fill.py. Changes nothing but data-jobify marks and outlines.
function jobifyAll(root, sel, out) {
  for (const el of root.querySelectorAll("*")) {
    if (el.matches(sel)) out.push(el);
    if (el.shadowRoot) jobifyAll(el.shadowRoot, sel, out);
  }
  return out;
}
function jobifyFind(ref) {
  return jobifyAll(document, `[data-jobify="${ref}"]`, [])[0] || null;
}
function jobifyText(el) {
  if (!el) return "";
  const copy = el.cloneNode(true);
  copy.querySelectorAll("input, select, textarea, button, script, style, svg, [role=listbox], [aria-live], [role=alert]").forEach((x) => x.remove());
  return (copy.textContent || "").replace(/\s+/g, " ").trim();
}
function jobifyClean(t) {
  if (/^\s*(null|undefined)\s*$/.test(t)) return "";
  return t.replace(/\s*\(?\b(required|optional)\b\)?\s*$/i, "").replace(/[\s*✱:]+$/g, "").replace(/^[\s*✱]+/, "").trim().slice(0, 300);
}
function jobifySeen(el) {
  const r = el.getBoundingClientRect();
  const s = getComputedStyle(el);
  return r.width > 2 && r.height > 2 && s.visibility !== "hidden" && s.display !== "none" && Number(s.opacity) > 0.05
    && r.right > 0 && r.bottom + scrollY > 0;
}
function jobifyIds(el, attr) {
  const root = el.getRootNode();
  return (el.getAttribute(attr) || "").split(/\s+/).filter(Boolean).map((i) => root.getElementById && root.getElementById(i)).filter(Boolean);
}
/** The words a person reads as this box's question. */
function jobifyLabel(el) {
  const by = jobifyIds(el, "aria-labelledby").map(jobifyText).filter(Boolean).join(" ");
  if (by) return by;
  const own = [...(el.labels || [])].map(jobifyText).filter(Boolean).join(" ");
  if (own) return own;
  if (el.getAttribute("aria-label")) return el.getAttribute("aria-label");
  let up = el.parentElement;
  for (let i = 0; up && i < 4; i++, up = up.parentElement) {
    // Only while this box is the only one in there: a wider block belongs to several questions.
    if (jobifyAll(up, "input:not([type=hidden]), select, textarea", []).length > 1) break;
    const l = up.querySelector("label, legend, [class*=label i], [class*=question i]");
    const t = l && !l.contains(el) ? jobifyText(l) : "";
    if (t) return t;
  }
  return el.placeholder || "";
}
/** The question above a set of round or square choices, and the block that holds them. */
function jobifyGroup(els) {
  let box = els[0].closest("fieldset, [role=radiogroup], [role=group]");
  if (!box || !els.every((e) => box.contains(e))) {
    box = els[0].parentElement;
    while (box && !els.every((e) => box.contains(e))) box = box.parentElement;
  }
  if (!box) return { box: els[0], label: "" };
  const legend = box.querySelector("legend");
  let label = jobifyText(legend) || jobifyIds(box, "aria-labelledby").map(jobifyText).join(" ") || box.getAttribute("aria-label") || "";
  const options = els.map(jobifyOption);
  for (let up = box, i = 0; !label && up && i < 4; i++, up = up.parentElement) {
    if (jobifyAll(up, "input:not([type=hidden]), select, textarea", []).some((x) => !els.includes(x))) break;
    const l = [...up.querySelectorAll("label, legend, [class*=label i], [class*=question i], h3, h4, p")]
      .find((x) => !els.some((e) => x.contains(e) || [...(e.labels || [])].includes(x)) && jobifyText(x) && !options.includes(jobifyText(x)));
    label = jobifyText(l);
  }
  return { box, label };
}
function jobifyOption(el) {
  return jobifyClean([...(el.labels || [])].map(jobifyText).join(" ") || el.getAttribute("aria-label") || jobifyText(el.nextElementSibling) || el.value || "");
}
function jobifyScan() {
  const n = (window.__jobifyN = window.__jobifyN || { v: 0, page: Math.random().toString(36).slice(2, 8) });
  const mark = (el) => { if (!el.dataset.jobify) el.dataset.jobify = n.page + "-" + ++n.v; return el.dataset.jobify; };
  const boxes = jobifyAll(document, "input, select, textarea, [role=combobox], button[aria-haspopup=listbox]", []);
  const out = [];
  const groups = new Map();
  const star = (el, label) => el.required || el.getAttribute("aria-required") === "true" || /[*✱]\s*$|\(required\)\s*$/i.test(label);
  for (const el of boxes) {
    const type = (el.getAttribute("type") || (el.tagName === "INPUT" ? "text" : "")).toLowerCase();
    if (el.disabled || ["hidden", "submit", "button", "reset", "image", "range", "color", "search"].includes(type)) {
      if (!(type === "search" && el.getAttribute("role") === "combobox") && !el.matches("button[aria-haspopup=listbox]:not(:disabled)")) continue;
    }
    if (el.tagName !== "INPUT" && el.querySelector && el.querySelector("input")) continue; // the input inside is the box
    if (type === "radio" || type === "checkbox") {
      if (!jobifySeen(el) && ![...(el.labels || [])].some(jobifySeen)) continue;
      const key = type + "|" + (el.name || (el.closest("fieldset, [role=group], [role=radiogroup]") ? "" : mark(el)));
      const home = el.name && type === "radio" ? el.getRootNode() : el.closest("fieldset, [role=group], [role=radiogroup]") || el.getRootNode();
      if (!groups.has(home)) groups.set(home, new Map());
      const g = groups.get(home);
      if (!g.has(key)) { g.set(key, []); out.push({ group: g.get(key), type }); }
      g.get(key).push(el);
      continue;
    }
    if (type !== "file" && !jobifySeen(el)) continue;
    if (type !== "file" && el.getAttribute("aria-hidden") === "true") continue;
    if (el.readOnly && el.getAttribute("role") !== "combobox") continue;
    const raw = jobifyLabel(el);
    const f = { ref: mark(el), label: jobifyClean(raw), name: el.name || el.id || "", type, code: (el.autocomplete || "").split(" ").pop(),
      required: star(el, raw), options: [], refs: [], max: el.maxLength > 0 ? el.maxLength : 0, long: el.tagName === "TEXTAREA",
      secret: type === "password", accept: el.accept || "", kind: "text", how: "type", filled: false };
    if (type === "file") { f.kind = "file"; f.filled = el.files.length > 0; } else if (el.tagName === "SELECT") {
      f.how = "select"; f.kind = el.multiple ? "multi" : "choice";
      f.options = [...el.options].filter((o) => o.value !== "" && !o.disabled && !/^\s*(-+|select|choose|please)/i.test(o.text)).map((o) => o.text.trim());
      const now = el.selectedOptions[0];
      f.filled = !!now && f.options.includes(now.text.trim());
      if (el.multiple) { f.filled = el.selectedOptions.length > 0; f.how = "none"; }
    } else if (el.getAttribute("role") === "combobox" || el.getAttribute("aria-haspopup") === "listbox") {
      f.how = "combo";
      const shell = el.closest("[class*=control i], [class*=select i]") || el.parentElement;
      const shown = el.value || (el.tagName === "INPUT" ? jobifyText(shell && shell.querySelector("[class*=single-value i], [class*=singleValue i], [class*=multi-value i]")) : jobifyText(el));
      f.filled = !!shown && !/^\s*(-+|select|choose|please)/i.test(shown);
    } else {
      f.filled = !!el.value;
      if (type === "number") f.kind = "number";
      if (type === "date" || type === "month") { f.kind = "date"; f.options = [type]; }
    }
    out.push(f);
  }
  return out.map((f) => {
    if (!f.group) return f;
    const els = f.group;
    if (f.type === "checkbox" && els.length === 1) { // one box to tick is a statement: the owner's to make
      const raw = jobifyText((els[0].labels || [])[0]) || jobifyLabel(els[0]);
      const box = (els[0].labels || [])[0] || els[0];
      return { ref: mark(jobifySeen(els[0]) ? els[0] : box), label: jobifyClean(raw), name: els[0].name, type: f.type, code: "", required: star(els[0], raw), options: [], refs: [],
        max: 0, long: false, secret: false, accept: "", kind: "consent", how: "none", filled: els[0].checked };
    }
    const { box, label } = jobifyGroup(els);
    return { ref: mark(box), label: jobifyClean(label), name: els[0].name, type: f.type, code: "", required: els.some((e) => star(e, label)),
      options: els.map(jobifyOption), refs: els.map(mark), max: 0, long: false, secret: false, accept: "",
      kind: f.type === "radio" ? "choice" : "multi", how: f.type === "radio" ? "radio" : "checks", filled: els.some((e) => e.checked) };
  });
}
function jobifyTick(ref) {
  const el = jobifyFind(ref);
  if (el && !el.checked) el.click();
}
function jobifyTicked(refs) {
  return refs.some((r) => { const el = jobifyFind(r); return !!el && el.checked; });
}
function jobifyPaint(ref, level) {
  const el = jobifyFind(ref);
  if (!el) return;
  const at = jobifySeen(el) ? el : (el.labels && el.labels[0]) || el.parentElement;
  const colour = { green: "#10b981", yellow: "#f59e0b", red: "#f43f5e" }[level];
  at.style.setProperty("outline", `2px solid ${colour}`, "important");
  at.style.setProperty("outline-offset", "2px", "important");
  delete el.dataset.jobifyEdited;
  if (level === "green") return;
  const before = jobifyValue(el);
  const kinds = ["input", "change"];
  const edited = () => {
    if (jobifyValue(el) === before) return; // the page's own late event for what was just filled in
    el.dataset.jobifyEdited = "1";
    at.style.removeProperty("outline");
    at.style.removeProperty("outline-offset");
    for (const kind of kinds) el.removeEventListener(kind, edited);
  };
  for (const kind of kinds) el.addEventListener(kind, edited);
}
function jobifyValue(el) {
  if (el.tagName === "SELECT") return el.selectedOptions[0] && el.value !== "" ? el.selectedOptions[0].text.trim() : "";
  if (/^(INPUT|TEXTAREA)$/.test(el.tagName) && !/^(radio|checkbox|file)$/.test(el.type)) return el.value;
  return jobifyAll(el, "input:checked", []).map(jobifyOption).join(", ");
}
/** What the owner put in a box after it was coloured; "" when they did not touch it. */
function jobifyRead(ref) {
  const el = jobifyFind(ref);
  return el && el.dataset.jobifyEdited ? jobifyValue(el) : "";
}
