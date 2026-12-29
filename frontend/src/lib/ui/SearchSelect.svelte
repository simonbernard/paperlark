<script lang="ts">
  import ChevronDown from "@lucide/svelte/icons/chevron-down";
  import Picker from "./Picker.svelte";

  type Option = { value: string; label: string };

  type Props = {
    label: string;
    value: string;
    options: Option[];
    placeholder?: string;
  };

  // A form field like Select, for long lists: choosing opens a searchable list.
  let { label, value = $bindable(), options, placeholder = "" }: Props = $props();
  const id = $props.id();
  const selected = $derived(options.find((option) => option.value === value)?.label ?? "");
</script>

<div class="field">
  <span class="label" id={`${id}-label`}>{label}</span>
  <Picker {label} {options} variant="field" labelledby={`${id}-label ${id}-value`} onPick={(picked) => (value = picked)}>
    {#snippet trigger()}
      <span class={["value", { placeholder: !selected }]} id={`${id}-value`}>{selected || placeholder}</span>
      <ChevronDown size={18} aria-hidden="true" />
    {/snippet}
  </Picker>
</div>

<style>
  .field { display: grid; gap: .5rem; }
  .label { font-size: var(--type-small); font-weight: 650; }
  .value { min-width: 0; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .placeholder { color: var(--color-placeholder); }
</style>
