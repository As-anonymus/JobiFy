import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { expect, test, vi } from "vitest";
import { Segmented } from "./Segmented";
import { Sheet } from "./Sheet";
import { StickyBar } from "./StickyBar";

test("Sheet renders a titled dialog only when open and closes on Escape or the backdrop", async () => {
  const onClose = vi.fn();
  const { rerender } = render(<Sheet open={false} onClose={onClose} title="Apply?"><p>body</p></Sheet>);
  expect(screen.queryByRole("dialog")).toBeNull();
  rerender(<Sheet open onClose={onClose} title="Apply?"><button type="button">Confirm</button></Sheet>);
  const dialog = screen.getByRole("dialog", { name: "Apply?" });
  expect(dialog).toHaveAttribute("aria-modal", "true");
  await userEvent.click(screen.getByRole("button", { name: "Confirm" }));
  expect(onClose).not.toHaveBeenCalled(); // clicks inside the sheet do not close it
  await userEvent.keyboard("{Escape}");
  expect(onClose).toHaveBeenCalledTimes(1);
  await userEvent.click(document.querySelector(".sheet-backdrop")!);
  expect(onClose).toHaveBeenCalledTimes(2);
});

test("Sheet traps Tab and Shift+Tab inside the panel", async () => {
  render(
    <>
      <button type="button">Outside</button>
      <Sheet open onClose={() => {}} title="Pick">
        <button type="button">First</button>
        <button type="button" disabled>Off</button>
        <button type="button">Last</button>
      </Sheet>
    </>,
  );
  const panel = document.querySelector(".bsheet") as HTMLElement;
  expect(panel).toHaveFocus(); // the panel takes focus on open
  await userEvent.tab({ shift: true });
  expect(document.activeElement).toHaveTextContent("Last");
  await userEvent.tab();
  expect(document.activeElement).toHaveTextContent("First"); // wraps forward from the last
  await userEvent.tab({ shift: true });
  expect(document.activeElement).toHaveTextContent("Last"); // wraps back from the first
  await userEvent.tab({ shift: true });
  expect(document.activeElement).toHaveTextContent("First"); // the disabled button is skipped
});

test("Sheet locks page scroll and hides the page while open, and restores both on close", () => {
  document.body.style.overflow = "scroll";
  const page = document.createElement("main");
  page.setAttribute("aria-hidden", "false");
  document.body.appendChild(page);
  const { rerender, container } = render(<Sheet open onClose={() => {}} title="Lock"><p>body</p></Sheet>);
  expect(document.body.style.overflow).toBe("hidden");
  for (const el of [page, container]) {
    expect(el).toHaveAttribute("inert");
    expect(el).toHaveAttribute("aria-hidden", "true");
  }
  const root = screen.getByRole("dialog").closest("body > *") as HTMLElement;
  expect(root).not.toHaveAttribute("inert");

  rerender(<Sheet open={false} onClose={() => {}} title="Lock"><p>body</p></Sheet>);
  expect(document.body.style.overflow).toBe("scroll");
  expect(container).not.toHaveAttribute("inert");
  expect(container).not.toHaveAttribute("aria-hidden");
  expect(page).not.toHaveAttribute("inert");
  expect(page).toHaveAttribute("aria-hidden", "false");
  expect(screen.queryByRole("dialog")).toBeNull();
  page.remove();
  document.body.style.overflow = "";
});

test("Escape closes only the top sheet of a stack", async () => {
  const outerClose = vi.fn();
  const innerClose = vi.fn();
  function Stack() {
    const [inner, setInner] = useState(false);
    return (
      <Sheet open onClose={outerClose} title="Outer">
        <button type="button" onClick={() => setInner(true)}>More</button>
        <Sheet open={inner} onClose={() => { innerClose(); setInner(false); }} title="Inner">
          <button type="button">Inner action</button>
        </Sheet>
      </Sheet>
    );
  }
  render(<Stack />);
  await userEvent.click(screen.getByRole("button", { name: "More" }));
  expect(screen.getByRole("dialog", { name: "Inner" })).toBeInTheDocument();
  await userEvent.keyboard("{Escape}");
  expect(innerClose).toHaveBeenCalledTimes(1);
  expect(outerClose).not.toHaveBeenCalled();
  expect(screen.queryByRole("dialog", { name: "Inner" })).toBeNull();
  expect(screen.getByRole("dialog", { name: "Outer" })).toBeInTheDocument(); // usable again, not left hidden
  await userEvent.keyboard("{Escape}");
  expect(outerClose).toHaveBeenCalledTimes(1);
});

/** The child of body that holds this dialog (a sheet's own root). */
const rootOf = (name: string) => screen.getByRole("dialog", { name, hidden: true }).closest("body > *") as HTMLElement;

function Nested({ inner = true }: { inner?: boolean }) {
  const [innerOpen, setInnerOpen] = useState(inner);
  return (
    <Sheet open onClose={() => {}} title="Outer">
      <button type="button" onClick={() => setInnerOpen(true)}>More</button>
      <Sheet open={innerOpen} onClose={() => setInnerOpen(false)} title="Inner">
        <button type="button">Inner action</button>
      </Sheet>
    </Sheet>
  );
}

function withPage(attrs: Record<string, string>) {
  const page = document.createElement("main");
  for (const [k, v] of Object.entries(attrs)) page.setAttribute(k, v);
  document.body.appendChild(page);
  return page;
}

test("stacked sheets torn down outer-first give the page back its original state", async () => {
  document.body.style.overflow = "auto";
  const page = withPage({});
  const { unmount, container } = render(<Nested inner={false} />);
  await userEvent.click(screen.getByRole("button", { name: "More" })); // inner opens on top of outer
  unmount(); // both go at once, and React cleans up the outer sheet before the inner one
  expect(document.body.style.overflow).toBe("auto");
  for (const el of [page, container]) {
    expect(el).not.toHaveAttribute("inert");
    expect(el).not.toHaveAttribute("aria-hidden");
  }
  expect(document.querySelector(".sheet-backdrop")).toBeNull();
  page.remove();
  document.body.style.overflow = "";
});

test("sheets that open together put the nested one on top", () => {
  const page = withPage({});
  const { unmount, container } = render(<Nested />); // the inner sheet's effects run before the outer's
  expect(rootOf("Inner")).not.toHaveAttribute("inert");
  expect(rootOf("Outer")).toHaveAttribute("inert");
  expect(page).toHaveAttribute("inert");
  unmount();
  expect(page).not.toHaveAttribute("inert");
  expect(container).not.toHaveAttribute("inert");
  page.remove();
});

test("closing the top sheet makes the lower sheet live while the page stays inert", async () => {
  const page = withPage({});
  const { unmount } = render(<Nested inner={false} />);
  await userEvent.click(screen.getByRole("button", { name: "More" }));
  expect(rootOf("Outer")).toHaveAttribute("inert");
  expect(rootOf("Outer")).toHaveAttribute("aria-hidden", "true");
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog", { name: "Inner", hidden: true })).toBeNull();
  expect(rootOf("Outer")).not.toHaveAttribute("inert");
  expect(rootOf("Outer")).not.toHaveAttribute("aria-hidden");
  expect(screen.getByRole("button", { name: "More" })).toHaveFocus(); // focus returns into the lower sheet
  expect(page).toHaveAttribute("inert");
  expect(document.body.style.overflow).toBe("hidden");
  unmount();
  expect(page).not.toHaveAttribute("inert");
  page.remove();
});

test("a page element hidden before any sheet opened stays hidden after all close", async () => {
  const page = withPage({ "aria-hidden": "true", inert: "" });
  const { unmount } = render(<Nested inner={false} />);
  await userEvent.click(screen.getByRole("button", { name: "More" }));
  await userEvent.keyboard("{Escape}");
  unmount();
  expect(page).toHaveAttribute("aria-hidden", "true");
  expect(page).toHaveAttribute("inert");
  page.remove();
});

test("Segmented marks the chosen option, shows counts and reports changes", async () => {
  function Host() {
    const [v, setV] = useState("new");
    return (
      <Segmented
        label="Queue"
        value={v}
        onChange={setV}
        options={[{ value: "new", label: "New", count: 4 }, { value: "skipped", label: "Skipped" }]}
      />
    );
  }
  render(<Host />);
  const group = screen.getByRole("group", { name: "Queue" });
  expect(group).toBeInTheDocument();
  const nw = screen.getByRole("button", { name: "New 4" });
  const sk = screen.getByRole("button", { name: "Skipped" });
  expect(nw).toHaveAttribute("aria-pressed", "true");
  await userEvent.click(sk);
  expect(sk).toHaveAttribute("aria-pressed", "true");
  expect(nw).toHaveAttribute("aria-pressed", "false");
});

test("StickyBar wraps its buttons", () => {
  render(<StickyBar><button type="button">Apply</button></StickyBar>);
  expect(screen.getByRole("button", { name: "Apply" }).closest(".sticky-bar")).not.toBeNull();
});
