<script lang="ts">
  import { Input, Label } from "bits-ui";
  import FieldError from "./FieldError.svelte";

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
    {#snippet child({ props })}<label {...props} class="pl-field-label">{label}</label>{/snippet}
  </Label.Root>
  <Input.Root {id} bind:value aria-invalid={error ? "true" : undefined} aria-describedby={describedBy} {...rest}>
    {#snippet child({ props })}<input {...props} class="pl-field" />{/snippet}
  </Input.Root>
  {#if hint}<small id={`${id}-hint`} class="pl-field-hint">{hint}</small>{/if}
  {#if error}<FieldError id={`${id}-error`} text={error} />{/if}
</div>

<style>
  .field { display: grid; gap: .5rem; }
</style>
