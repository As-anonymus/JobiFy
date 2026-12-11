import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { Carousel } from "./Carousel";

test("each card is rendered once, in order, inside the looping track", () => {
  const { container } = render(
    <Carousel className="sources">
      <div key="a">Naukri</div>
      <div key="b">Workday</div>
      <div key="c">LinkedIn</div>
    </Carousel>,
  );
  expect(screen.getAllByText("Workday")).toHaveLength(1);
  const track = container.querySelector(".carousel > .sources")!;
  expect([...track.children].map((c) => c.textContent)).toEqual(["Naukri", "Workday", "LinkedIn"]);
});
