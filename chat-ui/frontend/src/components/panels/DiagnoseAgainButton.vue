<script setup lang="ts">
// Replaces a kept conversation with a fresh diagnosis (gh-110).
defineProps<{ disabled: boolean }>()
defineEmits<{ again: [] }>()
</script>

<template>
  <button
    type="button"
    class="again-button"
    title="Diagnose again"
    aria-label="Diagnose again"
    :disabled="disabled"
    @click.stop="$emit('again')"
  >
    <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
      <path
        d="M13 8a5 5 0 1 1-1.5-3.5M13 2v3h-3"
        fill="none"
        stroke="currentColor"
        stroke-width="1.5"
        stroke-linecap="round"
        stroke-linejoin="round"
      />
    </svg>
  </button>
</template>

<style scoped>
/* Left of PinButton, in the header's padding. */
.again-button {
  position: absolute;
  top: 8px;
  right: 34px;
  width: 24px;
  height: 24px;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--color-text2);
  cursor: pointer;
}

.again-button:hover:not(:disabled) { background: var(--color-bg3, rgba(255, 255, 255, 0.06)); }
.again-button:disabled { opacity: 0.35; cursor: default; }
</style>
