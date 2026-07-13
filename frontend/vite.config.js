import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { readFileSync } from "node:fs";

// Version + build stamp shown in the footer so a redeployed container is
// visibly identifiable. Version tracks releases (bump in package.json);
// build time distinguishes rebuilds of the same version.
const { version } = JSON.parse(readFileSync("./package.json", "utf-8"));
const buildTime = new Date().toISOString().slice(0, 16).replace("T", " ");

export default defineConfig({
  define: {
    __APP_VERSION__: JSON.stringify(version),
    __BUILD_TIME__: JSON.stringify(buildTime),
  },
  plugins: [react(), tailwindcss()],
  server: {
    proxy: {
      // Dev convenience: the app calls same-origin /api/*, proxied to FastAPI.
      "/api": {
        target: "http://localhost:8000",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
});
