import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, searchForWorkspaceRoot } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    fs: {
      allow: [
        searchForWorkspaceRoot(process.cwd()),
        fileURLToPath(new URL("../docs/frontend-standard", import.meta.url)),
      ],
    },
    proxy: {
      "/api": {
        target: process.env.CORANTO_DEV_API_TARGET ?? "http://localhost:8000",
      },
    },
  },
});
