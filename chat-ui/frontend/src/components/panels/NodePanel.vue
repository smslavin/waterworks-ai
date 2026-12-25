<script setup lang="ts">
import { computed, ref, watch, nextTick } from 'vue'
import { useUIStore } from '@/stores/ui'
import { useTopologyStore } from '@/stores/topology'
import { useNodePanel } from '@/composables/useNodePanel'
import { useAlarmStore } from '@/stores/alarm'
import { usePanelStream } from '@/composables/usePanelStream'
import { renderText } from '@/utils/renderText'
import SaveInsight from './SaveInsight.vue'
import PinButton from './PinButton.vue'
import DiagnoseAgainButton from './DiagnoseAgainButton.vue'
import PanelHistory from './PanelHistory.vue'
import { renderInline } from '@/utils/renderText'
import { visiblePoints, hiddenPointCount } from '@/utils/points'

const ui = useUIStore()
const topo = useTopologyStore()
const alarms = useAlarmStore()
const { panelTop, panelLeft, arrowSide, panelMaxHeight, positionPanel } = useNodePanel()

const activeNode = computed(() => ui.activeNodeId ? topo.nodeById(ui.activeNodeId) : null)
// Whose conversation this is. Outlives a closed panel, unlike activeNodeId.
const target = ref('')
const {
  streamKey, isStreaming, streamDone, renderedContent, followUpText, analysisExpanded,
  statusLine, reset, begin, open, sendFollowUp, history, currentQuestion,
  verdict: parsedVerdict, analysisText, statusKey,
} = usePanelStream(() => `node:${target.value}`, () => ({
  mode: ui.multiAgent ? 'multi' : 'single',
  scope: ui.multiAgent ? activeNode.value?.id : undefined,
}), () => alarms.lastRaised([target.value]))

function prompt(): string {
  const node = topo.nodeById(target.value)
  return `Please diagnose ${target.value} (${node?.equipmentType}) in the ${node?.area} area. Use available tools to check current readings and identify any issues.`
}

const visible = computed(() => ui.activePanel === 'node')
const isCritical = computed(() => activeNode.value?.alarmState === 'critical')
const isWarning = computed(() => activeNode.value?.alarmState === 'warning')
const isPendingApproval = computed(() => activeNode.value?.alarmState === 'pending-approval')

const badgeText = computed(() => {
  if (isPendingApproval.value) return 'Pending Approval'
  if (isCritical.value) return 'Critical'
  if (isWarning.value) return 'Warning'
  return activeNode.value?.specialist ?? ''
})

const hasSaved = computed(() => (activeNode.value?.saveCount ?? 0) > 0)
const classifyOpen = ref(false)

// The card replaces the text once the response is complete.
// A long list shows its first points until asked (gh-112); each new
// verdict starts collapsed again.
const showAllPoints = ref(false)
const verdict = computed(() => (streamDone.value ? parsedVerdict.value : null))
const verdictClass = computed(() => `verdict-${statusKey.value}`)
const statusText = computed(() => statusLine(`${activeNode.value?.specialist ?? ''} · complete`))

async function reposition() {
  if (ui.panelPinned) return
  await nextTick()
  const nodeEl = document.querySelector<HTMLElement>(`[data-id="${ui.activeNodeId}"]`)
  if (nodeEl) positionPanel(nodeEl)
}

watch(analysisExpanded, reposition)
watch(streamDone, (done) => { if (done && ui.activeNodeId) reposition() })
// Unpinned while open: float it beside its node again.
watch(() => ui.panelPinned, (pinned) => { if (!pinned && ui.activeNodeId) reposition() })

watch(() => ui.activeNodeId, async (newId) => {
  if (!newId) return

  classifyOpen.value = false
  if (newId !== target.value) reset()
  target.value = newId

  await reposition()

  // Another click may have moved on while this one was placing the panel.
  if (target.value !== newId || !topo.nodeById(newId)) return
  open(prompt())
})
watch(verdict, () => { showAllPoints.value = false })
</script>

<template>
  <Teleport defer to="#panel-drawer" :disabled="!ui.panelPinned">
  <div
    id="node-panel"
    class="float-panel"
    :class="{
      visible,
      docked: ui.panelPinned,
      'is-critical': isCritical,
      'is-warning': isWarning,
      'is-pending': isPendingApproval,
    }"
    :style="ui.panelPinned ? undefined : { top: `${panelTop}px`, left: `${panelLeft}px`, maxHeight: panelMaxHeight ? `${panelMaxHeight}px` : undefined }"
    @click.stop
  >
    <div v-if="!ui.panelPinned" class="panel-arrow" :class="{ right: arrowSide === 'right' }" />

    <div class="panel-header">
      <DiagnoseAgainButton :disabled="isStreaming" @again="begin(prompt())" />
      <PinButton />
      <span
        class="panel-badge"
        :class="{
          critical: isCritical,
          warning: isWarning,
          approval: isPendingApproval,
        }"
      >{{ badgeText }}</span>
      <span class="panel-title">{{ activeNode?.id }}</span>
      <div class="panel-status" :class="{ streaming: isStreaming, done: streamDone }">
        <span class="panel-status-dot" />
        <span class="panel-status-text">{{ statusText }}</span>
      </div>
    </div>

    <!-- Keyed: another target starts with its own scroll position and collapsed turns. -->
    <div :key="streamKey" class="panel-scroll">
      <PanelHistory :turns="history" :current-question="currentQuestion" />
      <!-- Analyzing skeleton while streaming -->
      <div v-if="isStreaming" class="panel-analyzing">
        <div class="skeleton-line" style="width: 82%" />
        <div class="skeleton-line" style="width: 67%" />
        <div class="skeleton-line" style="width: 91%" />
        <div class="skeleton-line" style="width: 55%" />
      </div>

      <!-- Verdict card: shown when stream done and a verdict arrived -->
      <template v-else-if="verdict">
        <div class="verdict-card" :class="verdictClass">
          <div class="verdict-header">
            <span class="verdict-status">{{ verdict.status }}</span>
            <span v-if="verdict.confidence !== null" class="verdict-conf">{{ Math.round(verdict.confidence * 100) }}%</span>
          </div>
          <p v-if="verdict.status_note" class="status-note">{{ verdict.status_note }}</p>
          <p v-if="verdict.overview" class="verdict-overview">{{ verdict.overview }}</p>
          <ul class="verdict-obs">
            <li v-for="point in visiblePoints(verdict.points, showAllPoints)" :key="point" v-html="renderInline(point)" />
          </ul>
          <button
            v-if="hiddenPointCount(verdict.points, showAllPoints)"
            class="points-more"
            @click.stop="showAllPoints = true"
          >Show all {{ verdict.points.length }} ↓</button>
          <button class="verdict-expand-btn" @click.stop="analysisExpanded = !analysisExpanded">
            {{ analysisExpanded ? 'Hide analysis ↑' : 'Full analysis ↓' }}
          </button>
        </div>
        <div v-if="analysisExpanded" class="panel-body" v-html="renderText(analysisText)" />
      </template>

      <!-- Full text for general conversation / no FINDINGS -->
      <template v-else>
        <div
          class="panel-body"
          :class="{ 'body-preview': streamDone && !analysisExpanded }"
          v-html="renderedContent"
        />
        <button v-if="streamDone" class="verdict-expand-btn preview-expand-btn" @click.stop="analysisExpanded = !analysisExpanded">
          {{ analysisExpanded ? 'Hide analysis ↑' : 'Full analysis ↓' }}
        </button>
      </template>

      <SaveInsight
        v-if="activeNode"
        :node-id="activeNode.id"
        :stream-done="streamDone"
        v-model:open="classifyOpen"
      />
    </div>

    <div class="panel-footer">
      <input
        v-model="followUpText"
        class="panel-input"
        placeholder="Ask a follow-up…"
        :disabled="isStreaming"
        @click.stop
        @keydown.enter.prevent="sendFollowUp"
      />
      <button
        class="panel-send"
        :disabled="isStreaming || !followUpText.trim()"
        @click.stop="sendFollowUp"
      >Ask</button>
      <button
        v-if="activeNode"
        class="save-bookmark-btn"
        :class="{
          active: streamDone && !hasSaved,
          classifying: classifyOpen,
          saved: hasSaved,
        }"
        :disabled="!streamDone && !hasSaved"
        :title="hasSaved
          ? `${activeNode?.saveCount ?? 0} saved insight${(activeNode?.saveCount ?? 0) > 1 ? 's' : ''}`
          : 'Save insight'"
        @click.stop="classifyOpen = !classifyOpen"
      >
        <span>🔖</span>
        <span v-if="hasSaved" class="save-badge">{{ activeNode?.saveCount }}</span>
      </button>
    </div>
  </div>
  </Teleport>
</template>

<style scoped>
.float-panel {
  position: absolute;
  width: 340px;
  max-height: calc(100vh - 80px);
  background: var(--color-bg2);
  border: 1px solid var(--color-border);
  border-radius: 12px;
  display: flex;
  flex-direction: column;
  z-index: 50;
  overflow: hidden;
  opacity: 0;
  pointer-events: none;
  visibility: hidden;
  transition: opacity 0.18s, visibility 0s 0.18s;
  box-shadow: 0 8px 32px rgba(0, 0, 0, 0.5);
}

.float-panel.visible {
  opacity: 1;
  pointer-events: all;
  visibility: visible;
  transition: opacity 0.18s, visibility 0s;
}


/* Pinned into the drawer (gh-101): fills it, no floating chrome. */
.float-panel.docked {
  position: static;
  width: 100%;
  height: 100%;
  max-height: none;
  border: none;
  border-radius: 0;
  box-shadow: none;
}

.float-panel.docked:not(.visible) { display: none; }

.float-panel.is-critical { border-color: var(--color-error); }
.float-panel.is-warning  { border-color: var(--color-warn); }
.float-panel.is-pending  { border-color: #a855f7; }

.panel-arrow {
  position: absolute;
  top: 50%;
  left: -7px;
  transform: translateY(-50%);
  width: 0;
  height: 0;
  border-top: 7px solid transparent;
  border-bottom: 7px solid transparent;
  border-right: 7px solid var(--color-border);
  pointer-events: none;
}

.panel-arrow.right {
  left: auto;
  right: -7px;
  border-right: none;
  border-left: 7px solid var(--color-border);
}

.panel-header {
  position: relative;
  padding: 12px 66px 10px 16px;
  border-bottom: 1px solid var(--color-border);
  display: flex;
  flex-direction: column;
  gap: 4px;
  flex-shrink: 0;
}

.panel-badge {
  font-size: 10px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--color-text2);
}

.panel-badge.critical { color: var(--color-error); }
.panel-badge.warning  { color: var(--color-warn); }
.panel-badge.approval { color: #a855f7; }

.panel-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--color-text1);
  font-family: var(--font-mono);
}

.panel-status {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: var(--color-text2);
}

.panel-status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--color-border);
}

.panel-status.streaming .panel-status-dot {
  background: var(--color-accent);
  animation: blink 1s step-end infinite;
}

.panel-status.done .panel-status-dot {
  background: var(--color-ok);
}

.panel-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}

.panel-body {
  padding: 14px 16px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--color-text1);
}

.panel-body :deep(p) {
  margin-bottom: 0.55em;
}
.panel-body :deep(p:last-child) {
  margin-bottom: 0;
}
.panel-body :deep(strong) {
  color: var(--color-text1);
  font-weight: 600;
}
.panel-body :deep(em) {
  font-style: italic;
}
.panel-body :deep(h1),
.panel-body :deep(h2),
.panel-body :deep(h3),
.panel-body :deep(h4) {
  font-weight: 600;
  color: var(--color-text1);
  line-height: 1.3;
  margin: 0.6em 0 0.25em;
}
.panel-body :deep(h1) { font-size: 1.05em; }
.panel-body :deep(h2) { font-size: 0.97em; }
.panel-body :deep(h3) { font-size: 0.9em; letter-spacing: 0.01em; }
.panel-body :deep(h4) { font-size: 0.87em; color: var(--color-text2); }
.panel-body :deep(code) {
  font-family: var(--font-mono);
  font-size: 11px;
  background: var(--color-bg3);
  padding: 1px 5px;
  border-radius: 4px;
}
.panel-body :deep(pre) {
  background: var(--color-bg);
  border: 1px solid var(--color-border);
  border-radius: 6px;
  padding: 10px 12px;
  overflow-x: auto;
  margin: 6px 0;
}
.panel-body :deep(pre code) {
  background: none;
  padding: 0;
  font-size: 11px;
}
.panel-body :deep(ul),
.panel-body :deep(ol) {
  padding-left: 1.3em;
  margin: 0.3em 0;
}
.panel-body :deep(li) {
  margin-bottom: 0.2em;
}
.panel-body :deep(table) {
  border-collapse: collapse;
  width: 100%;
  margin: 6px 0;
  font-size: 12px;
}
.panel-body :deep(th),
.panel-body :deep(td) {
  border: 1px solid var(--color-border);
  padding: 4px 8px;
  text-align: left;
}
.panel-body :deep(th) {
  background: var(--color-bg3);
  font-weight: 600;
  font-size: 11px;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--color-text2);
}
.panel-body :deep(blockquote) {
  border-left: 3px solid var(--color-border);
  margin: 6px 0;
  padding: 4px 10px;
  color: var(--color-text2);
  font-size: 12px;
}
.panel-body :deep(hr) {
  border: none;
  border-top: 1px solid var(--color-border);
  margin: 8px 0;
}

.panel-analyzing {
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.skeleton-line {
  height: 10px;
  border-radius: 4px;
  background: var(--color-bg3);
  animation: skeleton-pulse 1.4s ease-in-out infinite;
}

.skeleton-line:nth-child(2) { animation-delay: 0.15s; }
.skeleton-line:nth-child(3) { animation-delay: 0.3s; }
.skeleton-line:nth-child(4) { animation-delay: 0.45s; }

@keyframes skeleton-pulse {
  0%, 100% { opacity: 0.35; }
  50%       { opacity: 0.7; }
}

.verdict-card {
  padding: 12px 16px;
  border-bottom: 1px solid var(--color-border);
  display: flex;
  flex-direction: column;
  gap: 8px;
  border-left: 3px solid transparent;
}

.verdict-normal  { border-left-color: var(--color-ok); }
.verdict-anomaly { border-left-color: var(--color-warn); }
.verdict-fault   { border-left-color: var(--color-error); }
.verdict-unknown { border-left-color: var(--color-border); }

.verdict-header {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
}

.verdict-status {
  font-size: 12px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.06em;
}

.verdict-normal  .verdict-status { color: var(--color-ok); }
.verdict-anomaly .verdict-status { color: var(--color-warn); }
.verdict-fault   .verdict-status { color: var(--color-error); }
.verdict-unknown .verdict-status { color: var(--color-text2); }

.verdict-conf {
  font-size: 11px;
  font-weight: 600;
  color: var(--color-text2);
}

.verdict-overview {
  font-size: 13px;
  line-height: 1.5;
  color: var(--color-text1);
  margin: 0 0 6px;
}

.verdict-obs {
  list-style: none;
  padding: 0;
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.verdict-obs li {
  font-size: 12px;
  line-height: 1.5;
  color: var(--color-text1);
  padding-left: 12px;
  position: relative;
}

.verdict-obs li::before {
  content: '·';
  position: absolute;
  left: 0;
  color: var(--color-text2);
}

.verdict-expand-btn {
  background: transparent;
  border: none;
  padding: 0;
  font-size: 11px;
  font-weight: 600;
  color: var(--color-accent);
  cursor: pointer;
  text-align: left;
  transition: opacity 0.12s;
}

.verdict-expand-btn:hover {
  opacity: 0.75;
}

.body-preview {
  max-height: 180px;
  overflow: hidden;
  mask-image: linear-gradient(to bottom, black 50%, transparent 100%);
  -webkit-mask-image: linear-gradient(to bottom, black 50%, transparent 100%);
}

.preview-expand-btn {
  padding: 0 16px 10px;
}

.panel-footer {
  padding: 10px 12px;
  border-top: 1px solid var(--color-border);
  display: flex;
  align-items: flex-end;
  gap: 8px;
  flex-shrink: 0;
}

.panel-input {
  flex: 1;
  background: var(--color-bg3);
  border: 1px solid var(--color-border);
  border-radius: 6px;
  padding: 6px 10px;
  font-size: 12px;
  color: var(--color-text1);
  outline: none;
}

.panel-input:focus {
  border-color: var(--color-accent);
}

.panel-send {
  padding: 6px 12px;
  background: var(--color-accent);
  border: none;
  border-radius: 6px;
  color: #fff;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: opacity 0.15s;
}

.panel-send:hover:not(:disabled) {
  opacity: 0.85;
}

.panel-send:disabled {
  opacity: 0.35;
  cursor: default;
}

.save-bookmark-btn {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 4px 6px;
  background: transparent;
  border: none;
  font-size: 14px;
  cursor: pointer;
  opacity: 0.35;
  transition: opacity 0.15s;
  flex-shrink: 0;
}

.save-bookmark-btn.active,
.save-bookmark-btn.saved {
  opacity: 1;
}

.save-bookmark-btn.classifying {
  opacity: 1;
}

.save-bookmark-btn:disabled {
  cursor: default;
}

.save-badge {
  font-size: 10px;
  font-weight: 700;
  background: var(--color-verified);
  color: #000;
  border-radius: 999px;
  padding: 1px 5px;
  line-height: 1.4;
}

/* "Show all N" under a long verdict list (gh-112). */
.points-more {
  align-self: flex-start;
  padding: 0;
  border: none;
  background: none;
  font-size: 11px;
  color: var(--color-text2);
  cursor: pointer;
}
/* gh-117: a qualifier the model wrote after the status (fieldworks-core 1.8.0). */
.status-note {
  margin: -4px 0 6px;
  font-size: 11px;
  line-height: 1.4;
  color: var(--color-text2);
}
</style>
