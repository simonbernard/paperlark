<script lang="ts">
  import { Command, Popover } from "bits-ui";
  import Search from "@lucide/svelte/icons/search";
  import type { Snippet } from "svelte";

  type Option = { value: string; label: string };

  type Props = {
    /** Names the list and its search field for assistive technology. */
    label: string;
    /** Shown in the trigger. */
    trigger: Snippet;
    options: Option[];
    onPick: (value: string) => void;
    /** "button" looks like a secondary Button; "field" like a form input. */
    variant?: "button" | "field";
    placeholder?: string;
    disabled?: boolean;
    /** Labels the trigger, e.g. by the visible label of a form field. */
    labelledby?: string;
  };

  let { label, trigger, options, onPick, variant = "button", placeholder = "Search…", disabled = false, labelledby }: Props = $props();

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
    {#snippet child({ props })}<button {...props} type="button" class={variant === "button" ? "pl-button pl-button-secondary" : "trigger field"}>{@render trigger()}</button>{/snippet}
  </Popover.Trigger>
  <Popover.Portal>
    <Popover.Content side="bottom" align="start" sideOffset={8}>
      {#snippet child({ wrapperProps, props })}
        <div {...wrapperProps} class="wrapper">
          <div {...props} class="content">
            <Command.Root label={label}>
              <div class="search">
                <Search size={16} aria-hidden="true" />
                <Command.Input bind:value={search} {placeholder} aria-label={`Search ${label.toLowerCase()}`}>
                  {#snippet child({ props })}<input {...props} bind:value={search} class="input" />{/snippet}
                </Command.Input>
              </div>
              <Command.List>
                {#snippet child({ props })}
                  <div {...props} class="list">
                    <Command.Viewport>
                      <Command.Empty>
                        {#snippet child({ props })}<p {...props} class="empty">Nothing found</p>{/snippet}
                      </Command.Empty>
                      {#each options as option (option.value)}
                        <Command.Item value={option.label} onSelect={() => pick(option.value)}>
                          {#snippet child({ props })}<div {...props} class="item">{option.label}</div>{/snippet}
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
  .trigger {
    display: inline-flex;
    align-items: center;
    border: none;
    color: var(--color-ink);
    font-family: var(--font-body);
    cursor: pointer;
    transition: box-shadow .15s ease;
  }
  .trigger:disabled { opacity: .7; cursor: default; }
  .trigger:focus-visible { outline: none; box-shadow: var(--shadow-focus); }
  .field {
    width: 100%;
    min-height: var(--control-height);
    gap: .75rem;
    padding: 0 .95rem;
    border-radius: var(--radius-sm);
    background: var(--color-surface);
    box-shadow: var(--shadow-sm);
    font-size: var(--type-body);
    text-align: left;
  }
  .wrapper { z-index: 70; }
  .content {
    width: max(20rem, var(--bits-popover-anchor-width));
    max-width: calc(100vw - 2rem);
    padding: .4rem;
    border-radius: var(--radius-md);
    background: var(--color-surface);
    box-shadow: var(--shadow-lg);
    font-family: var(--font-body);
  }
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
  .input {
    min-width: 0;
    flex: 1;
    height: 2.5rem;
    border: none;
    background: transparent;
    color: var(--color-ink);
    font: inherit;
    font-size: var(--type-small);
    outline: none;
  }
  .input::placeholder { color: var(--color-placeholder); }
  .search:focus-within { box-shadow: var(--shadow-focus); }
  .list { max-height: min(18rem, calc(var(--bits-popover-content-available-height, 22rem) - 4rem)); overflow-y: auto; }
  .empty { margin: 0; padding: .75rem; color: var(--color-muted); font-size: var(--type-small); }
  .item {
    padding: .6rem .75rem;
    border-radius: var(--radius-sm);
    color: var(--color-ink);
    font-size: var(--type-small);
    cursor: pointer;
    outline: none;
  }
  .item[data-selected] { background: var(--color-accent-soft); color: var(--color-accent-hover); }
  @media (forced-colors: active) {
    .trigger:focus-visible, .search:focus-within, .item[data-selected] { outline: 2px solid; }
  }
</style>
