import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
// Fontlar npm'den paketlenir ve ayni origin'den servis edilir — CDN'e cikis
// yok (ADR-001 guvenlik bolumu; Artifact/panel ilkesiyle ayni: her sey yerel).
import "@fontsource/inter/400.css";
import "@fontsource/inter/600.css";
import "@fontsource/inter/700.css";
import "@fontsource/jetbrains-mono/400.css";
import "@fontsource/jetbrains-mono/600.css";
import "./styles.css";
import App from "./App";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
