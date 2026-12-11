import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { AutomationOverview } from "./AutomationOverview";

test("the looping strip shows each figure once in the text and keeps its copy hidden", () => {
  const { container } = render(
    <AutomationOverview status="Running" scanned={120} matched={8} applied={3} cap={35} mailsSent={2}
      nextScan="in 12 min" lastSynced={null} />,
  );
  expect(screen.getAllByText("Scanned today")).toHaveLength(1);
  expect(screen.getByText("Scanned today").parentElement).toHaveTextContent("120");
  const copies = container.querySelectorAll(".ov-copy");
  expect(copies).toHaveLength(7);
  copies.forEach((c) => expect(c).toHaveAttribute("aria-hidden", "true"));
  expect(container.querySelector(".ov")).toHaveStyle({ "--n": "7" });
});
