import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// ADR-001: SPA /v2 altinda yasar (Caddy /v2/* -> statik, /api/* -> FastAPI).
// Fetch yollari KOK-mutlaktir ("/api/...") — uretimde ayni origin. Dev'de
// proxy loopback API'ye gider (once `python -m odds_sim.panel_api` calisir;
// yerel http oturumu icin PANEL_COOKIE_SECURE=0 gerekir).
export default defineConfig({
  base: "/v2/",
  plugins: [react()],
  server: {
    // Yalniz "/api": v2'nin OIDC uclari da /api/auth/* altindadir. "/auth"
    // BILEREK yonlendirilmez — o ad alani Streamlit'in (giris/cikis uclari
    // /auth/login ve /auth/logout), bkz. odds_sim/panel_auth.py docstring'i.
    proxy: {
      "/api": "http://127.0.0.1:8502",
    },
  },
});
