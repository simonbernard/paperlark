import { mount } from "svelte";
// First, so that every message reads the interface language.
import "$frontend/lib/i18n.svelte";
import "@fontsource-variable/dm-sans";
import "$frontend/styles/tokens.css";
import "$frontend/styles/base.css";
import "$frontend/styles/controls.css";
import App from "./App.svelte";

const app = mount(App, { target: document.getElementById("app")! });

export default app;
