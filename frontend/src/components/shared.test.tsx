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
