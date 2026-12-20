<script lang="ts">
  import { onMount } from "svelte";

  let status = $state("prüfe …");

  onMount(async () => {
    try {
      const r = await fetch("/api/health");
      const d: { status: string } = await r.json();
      status = d.status;
    } catch {
      status = "nicht erreichbar";
    }
  });
</script>

<main>
  <h1>Paperlark</h1>
  <p>Backend: {status}</p>
</main>

<style>
  main {
    font-family: system-ui, sans-serif;
    padding: 2rem;
  }
</style>
