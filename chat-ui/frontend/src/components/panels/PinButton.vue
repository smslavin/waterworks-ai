<script setup lang="ts">
import { useUIStore } from '@/stores/ui'

// Pins the open panel into the right-side drawer, or floats it again (gh-101).
const ui = useUIStore()
</script>

<template>
  <button
    type="button"
    class="pin-button"
    :class="{ pinned: ui.panelPinned }"
    :aria-pressed="ui.panelPinned"
    :title="ui.panelPinned ? 'Float beside the node' : 'Pin to the side'"
    :aria-label="ui.panelPinned ? 'Unpin panel' : 'Pin panel to the side'"
    @click.stop="ui.togglePanelPin()"
  >
    <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
      <path
        d="M9.5 1.5l5 5-2 .5-2.5 2.5.5 3-1 1-3-3-3.5 3.5h-1v-1L5.5 9.5l-3-3 1-1 3 .5L9 3.5z"
        fill="currentColor"
      />
    </svg>
  </button>
</template>

<style scoped>
.pin-button {
  position: absolute;
  top: 8px;
  right: 8px;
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

.pin-button:hover { background: var(--color-bg3, rgba(255, 255, 255, 0.06)); }
.pin-button.pinned { color: var(--color-verified); }
</style>
