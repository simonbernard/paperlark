<script lang="ts">
  import Picker from "./Picker.svelte";
  import type { Option } from "./types";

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
  <span class="pl-field-label" id={`${id}-label`}>{label}</span>
  <Picker {label} {options} variant="field" labelledby={`${id}-label ${id}-value`} onPick={(picked) => (value = picked)}>
    {#snippet trigger()}
      <span class={["pl-field-value", { "pl-field-placeholder": !selected }]} id={`${id}-value`}>{selected || placeholder}</span>
    {/snippet}
  </Picker>
</div>

<style>
  .field { display: grid; gap: .5rem; }
</style>
