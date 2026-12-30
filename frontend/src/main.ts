import { mount } from "svelte";
// First, so that every message reads the interface language.
import "./lib/i18n.svelte";
import "@fontsource-variable/dm-sans";
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/controls.css";
import App from "./App.svelte";

const app = mount(App, { target: document.getElementById("app")! });

export default app;
