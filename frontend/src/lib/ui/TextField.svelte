<script lang="ts">
  import { Input, Label } from "bits-ui";

  type Props = Omit<Input.RootProps, "value" | "id" | "child" | "children"> & {
    label: string;
    value?: string;
    hint?: string;
    /** Shown below the field; marks it invalid for assistive technology. */
    error?: string;
  };

  let { label, value = $bindable(""), hint, error, ...rest }: Props = $props();
  const id = $props.id();
  const describedBy = $derived(
    [hint && `${id}-hint`, error && `${id}-error`].filter(Boolean).join(" ") || undefined,
  );
</script>

<div class="field">
  <Label.Root for={id}>
    {#snippet child({ props })}<label {...props} class="label">{label}</label>{/snippet}
  </Label.Root>
  <Input.Root {id} bind:value aria-invalid={error ? "true" : undefined} aria-describedby={describedBy} {...rest}>
    {#snippet child({ props })}<input {...props} class="input" />{/snippet}
  </Input.Root>
  {#if hint}<small id={`${id}-hint`} class="hint">{hint}</small>{/if}
  {#if error}
    <p id={`${id}-error`} class="error">
      <svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="8" /><path d="M8 4.5v4.2M8 11.2v.3" /></svg>
      {error}
    </p>
  {/if}
</div>

<style>
  .field { display: grid; gap: .5rem; }
  .label { font-size: var(--type-small); font-weight: 650; }
  .input {
    width: 100%;
    min-height: var(--control-height);
    padding: .8rem .95rem;
    border: none;
    border-radius: var(--radius-sm);
    background: var(--color-surface);
    box-shadow: var(--shadow-sm);
    transition: box-shadow .15s ease;
    color: var(--color-ink);
    font-family: var(--font-body);
    font-size: var(--type-body);
  }
  .input::placeholder { color: var(--color-placeholder); }
  .input:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  /* High-contrast modes drop shadows, so focus falls back to an outline there. */
  @media (forced-colors: active) { .input:focus-visible { outline: 2px solid; } }
  .input[data-disabled] { opacity: .7; }
  .input[readonly] { background: var(--color-background); box-shadow: none; color: var(--color-muted); }
  .input[readonly]:focus-visible { box-shadow: var(--shadow-focus); }
  .input[aria-invalid="true"] { background: var(--color-error-soft); }
  .hint { color: var(--color-muted); font-size: var(--type-small); }
  .error {
    display: flex;
    align-items: flex-start;
    gap: .45rem;
    margin: 0;
    color: var(--color-error);
    font-size: var(--type-small);
    line-height: 1.4;
  }
  .error svg { width: 1rem; flex: none; margin-top: .1rem; }
  .error circle { fill: var(--color-error); }
  .error path { stroke: var(--color-error-soft); stroke-width: 1.8; stroke-linecap: round; }
</style>
