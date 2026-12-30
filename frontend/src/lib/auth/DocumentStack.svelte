<!-- Decoration only. The empty script makes svelte-check type this file as a component. -->
<script lang="ts"></script>

<div class="stack" aria-hidden="true">
  <div class="sheet back">
    <span class="line"></span>
    <span class="line short"></span>
  </div>
  <div class="sheet front">
    <div class="photo">
      <svg viewBox="0 0 150 80" preserveAspectRatio="xMidYMid slice">
        <circle class="sun" cx="112" cy="24" r="11" />
        <path class="hill-back" d="M0 80 46 34l30 26 22-18 52 38Z" />
        <path class="hill-front" d="M0 80 34 52l26 16 30-22 60 34Z" />
      </svg>
    </div>
    <span class="line"></span>
    <span class="line"></span>
    <span class="line short"></span>
    <div class="meta"><span>PL / 001</span><span>2026</span></div>
  </div>
</div>

<style>
  .stack { position: relative; width: 270px; height: 240px; }
  .sheet {
    position: absolute;
    width: 190px;
    height: 215px;
    display: flex;
    flex-direction: column;
    gap: .55rem;
    padding: 1.1rem;
    border-radius: var(--radius-md);
    box-shadow: var(--shadow-md);
  }
  .back {
    top: 4px;
    left: 0;
    background: var(--color-accent-soft);
    transform: rotate(-9deg);
  }
  .front { top: 14px; left: 56px; background: var(--color-surface); transform: rotate(5deg); }
  .photo {
    height: 84px;
    flex: none;
    margin-bottom: .45rem;
    overflow: hidden;
    border-radius: var(--radius-sm);
    background: var(--color-accent-soft);
  }
  .photo svg { width: 100%; height: 100%; display: block; }
  .sun { fill: var(--color-accent-bright); }
  .hill-back { fill: var(--color-accent-light); }
  .hill-front { fill: var(--color-accent); }
  .line { height: 3px; flex: none; border-radius: var(--radius-full); background: var(--color-line); }
  .line.short { width: 55%; }
  .back .line { background: var(--color-accent-muted); }
  .meta {
    display: flex;
    justify-content: space-between;
    margin-top: auto;
    color: var(--color-muted);
    font-size: var(--type-caption);
    font-weight: var(--weight-bold);
    letter-spacing: .04em;
  }
</style>
