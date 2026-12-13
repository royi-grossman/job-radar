import { useSyncExternalStore } from "react";
import { Toaster as Sonner } from "sonner";

/** The theme is the `dark` class of `<html>`, so the toasts watch it. */
function subscribe(listener: () => void): () => void {
  const observer = new MutationObserver(listener);
  observer.observe(document.documentElement, { attributeFilter: ["class"] });
  return () => observer.disconnect();
}

const current = () => (document.documentElement.classList.contains("dark") ? "dark" : "light");

export function Toaster() {
  return <Sonner theme={useSyncExternalStore(subscribe, current)} />;
}
