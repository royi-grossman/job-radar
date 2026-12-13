import { RouterProvider } from "@tanstack/react-router";
import type { AppRouter } from "./routes/router";
import { type Services, ServicesProvider } from "./services";

export function App({ services, router }: { services: Services; router: AppRouter }) {
  return (
    <ServicesProvider services={services}>
      <RouterProvider router={router} />
    </ServicesProvider>
  );
}
