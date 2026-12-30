<script lang="ts">
  import { Label, Select } from "bits-ui";
  import Check from "@lucide/svelte/icons/check";
  import ChevronDown from "@lucide/svelte/icons/chevron-down";
  import type { Option } from "./types";

  type Props = {
    label: string;
    value: string;
    options: Option[];
    /** Shown while nothing is chosen. */
    placeholder?: string;
    /** Hides the label visually, e.g. when the placeholder says what to do; it stays readable. */
    hideLabel?: boolean;
    disabled?: boolean;
    /** A note below the field, e.g. why it cannot be changed. */
    hint?: string;
  };

  let {
    label, value = $bindable(), options, placeholder = "", hideLabel = false, disabled = false, hint = "",
  }: Props = $props();
  const id = $props.id();
  const selected = $derived(options.find((option) => option.value === value)?.label ?? "");
</script>

<div class="field">
  <Label.Root for={id}>
    {#snippet child({ props })}<label {...props} class={hideLabel ? "sr-only" : "pl-field-label"}>{label}</label>{/snippet}
  </Label.Root>
  <Select.Root type="single" bind:value items={options} {disabled}>
    <Select.Trigger {id} aria-describedby={hint ? `${id}-hint` : undefined}>
      {#snippet child({ props })}
        <button {...props} class="pl-field pl-field-trigger">
          <span class={["pl-field-value", { "pl-field-placeholder": !selected }]}>{selected || placeholder}</span>
          <ChevronDown size={18} aria-hidden="true" />
        </button>
      {/snippet}
    </Select.Trigger>
    <Select.Portal>
      <Select.Content sideOffset={6}>
        {#snippet child({ wrapperProps, props })}
          <div {...wrapperProps} class="pl-popover-layer">
            <div {...props} class="pl-popover content">
              {#each options as option (option.value)}
                <Select.Item value={option.value} label={option.label}>
                  {#snippet child({ props, selected })}
                    <div {...props} class="pl-option">
                      <span class="pl-field-value">{option.label}</span>
                      {#if selected}<Check size={16} aria-hidden="true" />{/if}
                    </div>
                  {/snippet}
                </Select.Item>
              {/each}
            </div>
          </div>
        {/snippet}
      </Select.Content>
    </Select.Portal>
  </Select.Root>
  {#if hint}<p id={`${id}-hint`} class="pl-field-hint">{hint}</p>{/if}
</div>

<style>
  .field { display: grid; gap: .5rem; }
  .content {
    width: var(--bits-select-anchor-width);
    max-height: min(18rem, var(--bits-select-content-available-height));
    overflow-y: auto;
  }
</style>
