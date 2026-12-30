<script lang="ts">
  import { Command, Popover } from "bits-ui";
  import ChevronDown from "@lucide/svelte/icons/chevron-down";
  import Search from "@lucide/svelte/icons/search";
  import type { Snippet } from "svelte";
  import { m } from "../../paraglide/messages";
  import { locale } from "../i18n.svelte";
  import Button from "./Button.svelte";
  import type { IconComponent, Option } from "./types";

  type Props = {
    /** Names the list and its search field for assistive technology. */
    label: string;
    options: Option[];
    onPick: (value: string) => void;
    /** "button": a secondary Button showing `text` and `icon`; "field": a form field showing `trigger`. */
    variant?: "button" | "field";
    /** The button's text. */
    text?: string;
    icon?: IconComponent;
    /** The field's content, e.g. the chosen value. */
    trigger?: Snippet;
    placeholder?: string;
    disabled?: boolean;
    /** Labels the trigger, e.g. by the visible label of a form field. */
    labelledby?: string;
  };

  let {
    label, options, onPick, variant = "button", text = label, icon, trigger, placeholder, disabled = false, labelledby,
  }: Props = $props();

  // German capitalizes nouns, so only English lowercases the label within a sentence.
  const inSentence = $derived(locale() === "de" ? label : label.toLowerCase());

  let open = $state(false);
  let search = $state("");

  function pick(value: string) {
    open = false;
    search = "";
    onPick(value);
  }
</script>

<!-- A searchable list in a popover: long lists like folders stay quick to choose from.
     Unlike a menu, typing goes to the search field. -->
<Popover.Root bind:open onOpenChange={(next) => { if (next) search = ""; }}>
  <Popover.Trigger {disabled} aria-labelledby={labelledby}>
    {#snippet child({ props })}
      {#if variant === "button"}
        <Button {...props} variant="secondary" {icon}>{text}<ChevronDown size={14} aria-hidden="true" /></Button>
      {:else}
        <button {...props} type="button" class="pl-field pl-field-trigger">{@render trigger?.()}<ChevronDown size={18} aria-hidden="true" /></button>
      {/if}
    {/snippet}
  </Popover.Trigger>
  <Popover.Portal>
    <Popover.Content side="bottom" align="start" sideOffset={8}>
      {#snippet child({ wrapperProps, props })}
        <div {...wrapperProps} class="pl-popover-layer">
          <div {...props} class="pl-popover content">
            <Command.Root label={label}>
              <div class="search">
                <Search size={16} aria-hidden="true" />
                <Command.Input bind:value={search} placeholder={placeholder ?? m.ui_picker_placeholder()} aria-label={m.ui_picker_search({ label: inSentence })}>
                  {#snippet child({ props })}<input {...props} bind:value={search} class="input" />{/snippet}
                </Command.Input>
              </div>
              <Command.List>
                {#snippet child({ props })}
                  <div {...props} class="list">
                    <Command.Viewport>
                      <Command.Empty>
                        {#snippet child({ props })}<p {...props} class="empty">{m.ui_picker_empty()}</p>{/snippet}
                      </Command.Empty>
                      {#each options as option (option.value)}
                        <Command.Item value={option.label} onSelect={() => pick(option.value)}>
                          {#snippet child({ props })}<div {...props} class="pl-option">{option.label}</div>{/snippet}
                        </Command.Item>
                      {/each}
                    </Command.Viewport>
                  </div>
                {/snippet}
              </Command.List>
            </Command.Root>
          </div>
        </div>
      {/snippet}
    </Popover.Content>
  </Popover.Portal>
</Popover.Root>

<style>
  .content { width: max(20rem, var(--bits-popover-anchor-width)); max-width: calc(100vw - 2rem); }
  .search {
    display: flex;
    align-items: center;
    gap: .5rem;
    margin-bottom: .3rem;
    padding: 0 .75rem;
    border-radius: var(--radius-sm);
    background: var(--color-background);
    color: var(--color-muted);
  }
  .search:focus-within { box-shadow: var(--shadow-focus); }
  .input {
    min-width: 0;
    height: var(--control-lg);
    flex: 1;
    border: none;
    background: transparent;
    color: var(--color-ink);
    font: inherit;
    font-size: var(--type-small);
  }
  .input:focus-visible { outline: none; box-shadow: none; }
  .input::placeholder { color: var(--color-placeholder); }
  .list { max-height: min(18rem, calc(var(--bits-popover-content-available-height, 22rem) - 4rem)); overflow-y: auto; }
  .empty { margin: 0; padding: .75rem; color: var(--color-muted); font-size: var(--type-small); }
  @media (forced-colors: active) { .search:focus-within { outline: 2px solid; } }
</style>
