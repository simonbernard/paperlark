<script lang="ts">
  import type { Snippet } from "svelte";
  import { m } from "../../paraglide/messages";
  import Alert from "../ui/Alert.svelte";
  import Logo from "../ui/Logo.svelte";
  import DocumentStack from "./DocumentStack.svelte";

  type Props = {
    eyebrow: string;
    title: string;
    lead: string;
    error?: string;
    /** The form. */
    children: Snippet;
    /** A closing note below the form. */
    help?: Snippet;
  };

  let { eyebrow, title, lead, error, children, help }: Props = $props();
</script>

<div class="layout">
  <header class="header"><Logo /></header>

  <main class="content">
    <section class="intro" aria-labelledby="welcome-title">
      <p class="eyebrow"><span class="rule"></span> {m.auth_intro_eyebrow()}</p>
      <h1 id="welcome-title">{m.auth_intro_title_start()}<br />{m.auth_intro_title_end()}<span class="dot">.</span></h1>
      <p class="description">{m.auth_intro_description()}</p>
      <div class="art"><DocumentStack /></div>
    </section>

    <section class="card" aria-labelledby="card-title">
      <p class="eyebrow">{eyebrow}</p>
      <h2 id="card-title">{title}</h2>
      <p class="lead">{lead}</p>
      {#if error}<div class="error"><Alert>{error}</Alert></div>{/if}
      <div class="body">{@render children()}</div>
      {#if help}<div class="help">{@render help()}</div>{/if}
    </section>
  </main>
</div>

<style>
  .layout { min-height: 100vh; display: flex; flex-direction: column; }
  .header { min-height: 6rem; display: flex; align-items: center; margin: 0 clamp(1.5rem, 5vw, 5rem); }
  .content {
    width: min(100% - 3rem, 1080px);
    flex: 1;
    display: grid;
    grid-template-columns: 1fr 440px;
    gap: clamp(4rem, 9vw, 9rem);
    align-items: center;
    margin: 0 auto;
    padding: 5.2rem 0;
  }
  .intro { min-width: 0; }
  .eyebrow { margin: 0; color: var(--color-accent); font-size: var(--type-caption); font-weight: var(--weight-bold); letter-spacing: var(--tracking-caps); }
  .intro .eyebrow { display: flex; align-items: center; gap: .6rem; }
  .rule { width: 1.4rem; height: 2px; border-radius: var(--radius-full); background: var(--color-accent-bright); }
  h1, h2 { font-family: var(--font-heading); font-weight: var(--weight-regular); }
  h1 { margin: 1.3rem 0 1.2rem; font-size: var(--type-display); line-height: 1.07; letter-spacing: var(--tracking-display); }
  h2 { margin: .8rem 0 .55rem; font-size: var(--type-heading); line-height: 1.2; letter-spacing: var(--tracking-heading); }
  .dot { color: var(--color-accent-bright); }
  .description { max-width: 25rem; margin: 0; color: var(--color-muted); line-height: 1.8; }
  .art { margin: 3.4rem 0 0 2.4rem; }
  .card {
    padding: 2.8rem;
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    box-shadow: var(--shadow-lg);
  }
  .lead { margin: 0; color: var(--color-muted); font-size: var(--type-small); line-height: 1.6; }
  .error { margin-top: 1.5rem; }
  .body { margin-top: 2.2rem; }
  .help { margin-top: 1.8rem; color: var(--color-muted); font-size: var(--type-small); line-height: 1.65; }
  @media (max-width: 900px) {
    .content { max-width: 480px; grid-template-columns: 1fr; gap: 2.5rem; padding: 3.5rem 0; }
    .art { display: none; }
  }
  @media (max-width: 640px) {
    .header { min-height: 5rem; margin: 0 1rem; }
    .content { width: calc(100% - 2rem); padding: 2.5rem 0 3rem; }
    .card { padding: 1.75rem; }
  }
</style>
