/** A loading placeholder. Announced to screen readers as busy; `block` draws card-sized blocks instead of text lines. */
export function Skeleton({ lines = 3, block = false, label = "Loading" }: { lines?: number; block?: boolean; label?: string }) {
  return (
    <div className={`skel${block ? " block" : ""}`} role="status" aria-busy="true" aria-label={label}>
      {Array.from({ length: lines }, (_, i) => (
        <i key={i} aria-hidden="true" />
      ))}
    </div>
  );
}
