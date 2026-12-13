import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./index.css";
import { createAppRouter } from "./routes/router";
import { createServices } from "./services";

const root = document.getElementById("root");
if (root !== null) {
  createRoot(root).render(
    <StrictMode>
      <App services={createServices()} router={createAppRouter()} />
    </StrictMode>,
  );
}
