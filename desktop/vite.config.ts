import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";
import { paraglideVitePlugin } from "@inlang/paraglide-js";

const frontend = fileURLToPath(new URL("../frontend", import.meta.url));

// The app shares components, styles, and messages with the web interface in frontend/.
export default defineConfig({
  plugins: [
    paraglideVitePlugin({
      project: `${frontend}/project.inlang`, outdir: `${frontend}/src/paraglide`, emitTsDeclarations: true,
    }),
    svelte(),
  ],
  resolve: {
    alias: { $frontend: `${frontend}/src` },
  },
  // Tauri expects a fixed port and shows its own errors on top of Vite's.
  clearScreen: false,
  server: { port: 1420, strictPort: true },
  envPrefix: ["VITE_", "TAURI_ENV_"],
  build: {
    // WebKit on macOS and Linux, Chromium-based WebView2 on Windows.
    target: process.env.TAURI_ENV_PLATFORM === "windows" ? "chrome105" : "safari15",
    minify: process.env.TAURI_ENV_DEBUG ? false : "esbuild",
    sourcemap: Boolean(process.env.TAURI_ENV_DEBUG),
  },
});
