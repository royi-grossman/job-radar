import { Toaster as Sonner } from "sonner";
import { loadTheme } from "@/lib/theme";

export function Toaster() {
  return <Sonner theme={loadTheme()} />;
}
