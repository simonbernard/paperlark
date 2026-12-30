import { getCurrentWindow } from "@tauri-apps/api/window";
import { mount } from "svelte";
// First, so that every message reads the interface language.
import { setLanguage } from "$frontend/lib/i18n.svelte";
import "@fontsource-variable/dm-sans";
import "$frontend/styles/tokens.css";
import "$frontend/styles/base.css";
import "$frontend/styles/controls.css";
import App from "./App.svelte";
import { savedLanguage } from "./lib/core";
import Palette from "./lib/Palette.svelte";

// The library's language before anything shows, so nothing flashes in the system's language.
const language = await savedLanguage().catch(() => null);
if (language) setLanguage(language);

// Both windows load this page; the quick search palette is the window labelled "search".
const Root = getCurrentWindow().label === "search" ? Palette : App;
const app = mount(Root, { target: document.getElementById("app")! });

export default app;
