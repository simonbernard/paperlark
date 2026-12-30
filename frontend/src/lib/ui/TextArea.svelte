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
    {#snippet child({ props })}<label {...props} class="pl-field-label">{label}</label>{/snippet}
  </Label.Root>
  <textarea {id} bind:value aria-describedby={hint ? `${id}-hint` : undefined} class="pl-field textarea" {...rest}></textarea>
  {#if hint}<small id={`${id}-hint`} class="pl-field-hint">{hint}</small>{/if}
</div>

<style>
  .field { display: grid; gap: .5rem; }
  .textarea { min-height: 5.5rem; line-height: 1.5; resize: vertical; }
</style>
