import { defineConfig } from "vite";

// The API runs separately and allows no other origin, so the page calls it through this server.
const api = "http://127.0.0.1:8000";

export default defineConfig({
  server: { proxy: { "/ask": api, "/dataset": api, "/reports": api } },
});
