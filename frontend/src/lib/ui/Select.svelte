<script lang="ts">
  import { Label, Select } from "bits-ui";
  import Check from "@lucide/svelte/icons/check";
  import ChevronDown from "@lucide/svelte/icons/chevron-down";

  type Option = { value: string; label: string };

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
    {#snippet child({ props })}<label {...props} class={hideLabel ? "sr-only" : "label"}>{label}</label>{/snippet}
  </Label.Root>
  <Select.Root type="single" bind:value items={options} {disabled}>
    <Select.Trigger {id}>
      {#snippet child({ props })}
        <button {...props} class="trigger">
          <span class={["value", { placeholder: !selected }]}>{selected || placeholder}</span>
          <ChevronDown size={18} aria-hidden="true" />
        </button>
      {/snippet}
    </Select.Trigger>
    <Select.Portal>
      <Select.Content sideOffset={6}>
        {#snippet child({ wrapperProps, props })}
          <div {...wrapperProps} class="wrapper">
            <div {...props} class="content">
              {#each options as option (option.value)}
                <Select.Item value={option.value} label={option.label}>
                  {#snippet child({ props, selected })}
                    <div {...props} class="option">
                      <span class="option-label">{option.label}</span>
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
  {#if hint}<p class="hint">{hint}</p>{/if}
</div>

<style>
  .field { display: grid; gap: .5rem; }
  .label { font-size: var(--type-small); font-weight: 650; }
  .trigger {
    width: 100%;
    min-height: var(--control-height);
    display: flex;
    align-items: center;
    gap: .75rem;
    padding: 0 .95rem;
    border: none;
    border-radius: var(--radius-sm);
    background: var(--color-surface);
    box-shadow: var(--shadow-sm);
    color: var(--color-ink);
    font-family: var(--font-body);
    font-size: var(--type-body);
    text-align: left;
    cursor: pointer;
    transition: box-shadow .15s ease;
  }
  .trigger:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .trigger:disabled { background: var(--color-surface-muted); box-shadow: none; color: var(--color-muted); cursor: default; }
  .hint { margin: 0; color: var(--color-muted); font-size: var(--type-small); }
  .value { min-width: 0; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .placeholder { color: var(--color-placeholder); }
  .wrapper { z-index: 70; }
  .content {
    width: var(--bits-select-anchor-width);
    max-height: min(18rem, var(--bits-select-content-available-height));
    overflow-y: auto;
    padding: .4rem;
    border-radius: var(--radius-md);
    background: var(--color-surface);
    box-shadow: var(--shadow-lg);
    font-family: var(--font-body);
  }
  .option {
    display: flex;
    align-items: center;
    gap: .6rem;
    padding: .6rem .75rem;
    border-radius: var(--radius-sm);
    color: var(--color-ink);
    font-size: var(--type-small);
    cursor: pointer;
    outline: none;
  }
  .option-label { min-width: 0; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .option[data-highlighted] { background: var(--color-accent-soft); color: var(--color-accent-hover); }
  @media (forced-colors: active) {
    .trigger:focus-visible, .option[data-highlighted] { outline: 2px solid; }
  }
</style>
