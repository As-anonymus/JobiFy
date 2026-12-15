import { fireEvent, render } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import { SourceLogo, sourceIcon } from "./SourceLogo";

describe("SourceLogo", () => {
  test("each site shows its own icon, bundled with the app", () => {
    expect(sourceIcon("naukri")).toBe("/sources/naukri.png");
    expect(sourceIcon("linkedin_posts")).toBe("/sources/linkedin.png");
    expect(sourceIcon("instahyre")).toBe("/sources/instahyre.png");
    expect(sourceIcon("careers")).toBeNull();
    const { container } = render(<SourceLogo portal="indeed" name="Indeed" />);
    expect(container.querySelector("img")).toHaveAttribute("src", "/sources/indeed.png");
  });

  test("a source with no icon, or an icon that fails to load, keeps the letter badge", () => {
    const careers = render(<SourceLogo portal="careers" name="Company careers" />);
    expect(careers.container.querySelector("img")).toBeNull();
    expect(careers.container.textContent).toBe("C");
    const broken = render(<SourceLogo portal="naukri" name="Naukri" />);
    fireEvent.error(broken.container.querySelector("img")!);
    expect(broken.container.querySelector("img")).toBeNull();
    expect(broken.container.textContent).toBe("N");
  });
});
