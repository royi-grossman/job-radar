import { fireEvent, screen } from "@testing-library/react";

/** Scrolls the virtual list on screen to `top` pixels. */
export function scrollList(top: number, element = screen.getByTestId("virtual-scroll")): void {
  Object.defineProperty(element, "scrollTop", { configurable: true, value: top });
  fireEvent.scroll(element);
}
