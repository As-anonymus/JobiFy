import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { ToastHost, TOAST_MS, UNDO_MS, useToast } from "./ToastHost";

function Trigger({ text, undo }: { text: string; undo?: () => Promise<void> }) {
  const { show } = useToast();
  return <button type="button" onClick={() => show({ text, undo })}>go</button>;
}

const renderHost = (text: string, undo?: () => Promise<void>) =>
  render(<ToastHost><Trigger text={text} undo={undo} /></ToastHost>);

afterEach(() => vi.useRealTimers());

test('toast shows Undo and calls it; failure shows "Can\'t undo"', async () => {
  const undo = vi.fn(async () => {});
  const { unmount } = renderHost("Skipped", undo);
  await userEvent.click(screen.getByRole("button", { name: "go" }));
  expect(screen.getByRole("status")).toHaveTextContent("Skipped");
  await userEvent.click(screen.getByRole("button", { name: "Undo" }));
  expect(undo).toHaveBeenCalledTimes(1);
  await waitFor(() => expect(screen.queryByText("Skipped")).toBeNull());
  expect(screen.queryByText("Can't undo")).toBeNull();
  unmount();

  const failing = vi.fn(async () => { throw new Error("409"); });
  renderHost("Moved to Interviewing", failing);
  await userEvent.click(screen.getByRole("button", { name: "go" }));
  await userEvent.click(screen.getByRole("button", { name: "Undo" }));
  expect(failing).toHaveBeenCalledTimes(1);
  expect(await screen.findByText("Can't undo")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
});

test("a plain toast has no Undo and clears after its time", () => {
  vi.useFakeTimers();
  renderHost("Saved");
  fireEvent.click(screen.getByRole("button", { name: "go" }));
  expect(screen.getByRole("status")).toHaveTextContent("Saved");
  expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
  act(() => vi.advanceTimersByTime(TOAST_MS));
  expect(screen.queryByText("Saved")).toBeNull();
});

test("an Undo toast stays for the undo window", () => {
  vi.useFakeTimers();
  renderHost("Skipped", async () => {});
  fireEvent.click(screen.getByRole("button", { name: "go" }));
  act(() => vi.advanceTimersByTime(UNDO_MS - 1));
  expect(screen.getByRole("button", { name: "Undo" })).toBeInTheDocument();
  act(() => vi.advanceTimersByTime(1));
  expect(screen.queryByText("Skipped")).toBeNull();
});

test("useToast outside the host throws", () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  expect(() => render(<Trigger text="x" />)).toThrow(/ToastHost/);
});
