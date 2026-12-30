<script lang="ts">
  // Paperlark's mark: a lark folded from paper, flying towards the sun. public/favicon.svg is the same drawing.
  let { size = "2.25rem" }: { size?: string } = $props();
  const id = $props.id();
</script>

<svg class="mark" viewBox="0 0 64 64" width={size} height={size} aria-hidden="true">
  <defs>
    <linearGradient id={`${id}-sky`} x1="8" y1="4" x2="56" y2="60" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="var(--color-accent-bright)" />
      <stop offset="1" stop-color="var(--color-accent)" />
    </linearGradient>
  </defs>
  <rect width="64" height="64" rx="15" fill={`url(#${id}-sky)`} />
  <circle cx="51" cy="13" r="3.5" fill="var(--color-accent-light)" />
  <!-- The far wing, the tail, the body's two folds, the near wing, and the head. -->
  <path d="M25 35 22 9 38 27Z" fill="var(--color-accent-light)" />
  <path d="M17 46 4 50 9 41Z" fill="var(--color-accent-muted)" />
  <path d="M12 49 47 30 37 43Z" fill="var(--color-accent-muted)" />
  <path d="M12 49 44 24 47 30Z" fill="var(--color-surface)" />
  <path d="M19 40 39 11 41 32Z" fill="#fff7ed" />
  <path d="M43 23 55 22 47 30Z" fill="var(--color-surface)" />
</svg>

<style>
  .mark { flex: none; display: block; }
</style>
