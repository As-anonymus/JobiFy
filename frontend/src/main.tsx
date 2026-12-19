import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { initTheme } from "./theme";
import "./theme.css";
import "./styles/home.css";
import "./styles/tracker.css";
import "./styles/profile.css";
import "./styles/obsidian.css";

initTheme(); // before first render, so the saved theme is on <html> when the app first paints

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
