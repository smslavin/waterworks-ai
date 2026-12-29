<script setup lang="ts">
import { computed } from 'vue'
import { useUIStore } from '@/stores/ui'

// The trust mode in force (spec Part III). topology.yaml sets it, so this only
// shows it, and says so when the plant asks for a mode chat-ui doesn't support.
const ui = useUIStore()

const name = (mode: string) => mode.charAt(0) + mode.slice(1).toLowerCase()
const unsupported = computed(() => ui.configuredTrustMode !== ui.trustMode)
const title = computed(() => {
  const rule = ui.trustMode === 'ADVISORY'
    ? 'Agents only recommend. They can\'t change the plant.'
    : 'Agents change the plant only after an operator approves.'
  return unsupported.value
    ? `topology.yaml asks for ${name(ui.configuredTrustMode)}, which isn't supported. ${rule}`
    : rule
})
</script>

<template>
  <span v-if="ui.trustMode" class="trust-chip" :class="{ unsupported }" :title="title">
    {{ name(ui.trustMode) }}<template v-if="unsupported"> · {{ name(ui.configuredTrustMode) }} not supported</template>
  </span>
</template>

<style scoped>
.trust-chip {
  padding: 4px 10px;
  border-radius: 6px;
  border: 1px solid var(--color-border);
  color: var(--color-text2);
  font-size: 11px;
  font-weight: 500;
  white-space: nowrap;
  cursor: default;
}

.trust-chip.unsupported {
  border-color: rgba(251, 191, 36, 0.4);
  color: var(--color-warn);
}
</style>
