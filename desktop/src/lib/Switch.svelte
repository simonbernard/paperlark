<script lang="ts">
  import { Label, Switch } from "bits-ui";

  type Props = {
    label: string;
    hint?: string;
    checked: boolean;
    disabled?: boolean;
    onchange: (checked: boolean) => void;
  };

  let { label, hint, checked, disabled = false, onchange }: Props = $props();
  const id = $props.id();
</script>

<div class="row">
  <div class="text">
    <Label.Root for={id}>
      {#snippet child({ props })}<label {...props} class="pl-field-label">{label}</label>{/snippet}
    </Label.Root>
    {#if hint}<small id={`${id}-hint`} class="pl-field-hint">{hint}</small>{/if}
  </div>
  <Switch.Root {id} {checked} {disabled} onCheckedChange={onchange} aria-describedby={hint ? `${id}-hint` : undefined}>
    {#snippet child({ props })}
      <button {...props} class="switch"><span class="thumb"></span></button>
    {/snippet}
  </Switch.Root>
</div>

<style>
  .row { display: flex; align-items: center; justify-content: space-between; gap: 1.5rem; }
  .text { display: grid; gap: .3rem; }
  .switch {
    position: relative;
    width: 2.6rem;
    height: 1.5rem;
    flex: none;
    padding: 0;
    border: none;
    border-radius: var(--radius-full);
    background: var(--color-line-strong);
    cursor: pointer;
    transition: background var(--duration-fast) var(--ease);
  }
  .switch[data-state="checked"] { background: var(--color-accent); }
  .switch:disabled { opacity: .5; cursor: default; }
  .switch:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .thumb {
    position: absolute;
    top: .2rem;
    left: .2rem;
    width: 1.1rem;
    height: 1.1rem;
    border-radius: var(--radius-full);
    background: var(--color-surface);
    box-shadow: var(--shadow-sm);
    transition: transform var(--duration-fast) var(--ease);
  }
  .switch[data-state="checked"] .thumb { transform: translateX(1.1rem); }
</style>
