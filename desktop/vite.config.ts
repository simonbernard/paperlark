import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig, type Plugin } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";
import { paraglideVitePlugin } from "@inlang/paraglide-js";

const frontend = fileURLToPath(new URL("../frontend", import.meta.url));
const frontendMessages = path.join(frontend, "src", "paraglide");
const desktopMessages = fileURLToPath(new URL("./src/paraglide", import.meta.url));

/**
 * The shared components import their messages relatively, e.g. "../../paraglide/messages".
 * The app compiles the same messages into its own folder and sends those imports there:
 * the web interface's checks and builds rewrite frontend/src/paraglide, and a running app
 * would otherwise end up with two message runtimes, one of them stuck on English.
 */
function ownMessages(): Plugin {
  return {
    name: "paperlark-desktop-messages",
    enforce: "pre",
    resolveId(source, importer, options) {
      if (!importer || !source.startsWith(".")) return null;
      const target = path.resolve(path.dirname(importer.split("?")[0]), source);
      if (target !== frontendMessages && !target.startsWith(frontendMessages + path.sep)) return null;
      const own = path.join(desktopMessages, path.relative(frontendMessages, target));
      return this.resolve(own, importer, { ...options, skipSelf: true });
    },
  };
}

// The app shares components, styles, and messages with the web interface in frontend/.
export default defineConfig({
  plugins: [
    ownMessages(),
    paraglideVitePlugin({
      project: `${frontend}/project.inlang`, outdir: desktopMessages, emitTsDeclarations: true,
      // Plain modules in development and builds alike, so a build never breaks a running dev server.
      outputStructure: "locale-modules",
    }),
    svelte(),
  ],
  resolve: {
    alias: [
      { find: /^\$frontend\/paraglide\//, replacement: `${desktopMessages}/` },
      { find: "$frontend", replacement: `${frontend}/src` },
    ],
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
