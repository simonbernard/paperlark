<script lang="ts">
  import { Label } from "bits-ui";
  import type { HTMLTextareaAttributes } from "svelte/elements";

  // Bits UI has no textarea primitive; the label still comes from Bits UI.
  type Props = Omit<HTMLTextareaAttributes, "value" | "id"> & {
    label: string;
    value?: string;
    hint?: string;
  };

  let { label, value = $bindable(""), hint, ...rest }: Props = $props();
  const id = $props.id();
</script>

<div class="field">
  <Label.Root for={id}>
    {#snippet child({ props })}<label {...props} class="label">{label}</label>{/snippet}
  </Label.Root>
  <textarea {id} bind:value aria-describedby={hint ? `${id}-hint` : undefined} class="input" {...rest}></textarea>
  {#if hint}<small id={`${id}-hint`} class="hint">{hint}</small>{/if}
</div>

<style>
  .field { display: grid; gap: .5rem; }
  .label { font-size: var(--type-small); font-weight: 650; }
  .input {
    width: 100%;
    min-height: 5.5rem;
    padding: .8rem .95rem;
    border: none;
    border-radius: var(--radius-sm);
    background: var(--color-surface);
    box-shadow: var(--shadow-sm);
    color: var(--color-ink);
    font-family: var(--font-body);
    font-size: var(--type-body);
    line-height: 1.5;
    resize: vertical;
    transition: box-shadow .15s ease;
  }
  .input::placeholder { color: var(--color-placeholder); }
  .input:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .hint { color: var(--color-muted); font-size: var(--type-small); line-height: 1.5; }
  @media (forced-colors: active) { .input:focus-visible { outline: 2px solid; } }
</style>
