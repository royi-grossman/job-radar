import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { CompanyLogo } from "@/components/company-logo";

test("the initial shows and the image stays hidden until it has loaded", () => {
  const { container } = render(<CompanyLogo id={9001} name="Acme" hasLogo />);
  const tile = container.firstElementChild as HTMLElement;
  const image = container.querySelector("img") as HTMLImageElement;
  expect(tile).toHaveTextContent("A");
  expect(image).not.toHaveAttribute("loading");
  expect(image.className).toContain("opacity-0");
  fireEvent.load(image);
  expect(image.className).toContain("opacity-100");
});

test("a failed image leaves the initial alone", () => {
  const { container } = render(<CompanyLogo id={9002} name="Globex" hasLogo />);
  fireEvent.error(container.querySelector("img") as HTMLImageElement);
  expect(container.querySelector("img")).toBeNull();
  expect(screen.queryByRole("img")).toBeNull();
  expect(container).toHaveTextContent("G");
});
