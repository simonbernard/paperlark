import { defineConfig } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";
import { paraglideVitePlugin } from "@inlang/paraglide-js";

export default defineConfig({
  plugins: [
    // Compiles messages/ into typed message functions under src/paraglide/.
    paraglideVitePlugin({ project: "./project.inlang", outdir: "./src/paraglide", emitTsDeclarations: true }),
    svelte(),
  ],
  server: {
    proxy: {
      "/api": "http://localhost:8000",
    },
  },
});
