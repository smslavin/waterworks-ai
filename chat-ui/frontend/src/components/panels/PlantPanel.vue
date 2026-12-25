<script setup lang="ts">
import { computed, watch, nextTick, ref } from 'vue'
import { useUIStore } from '@/stores/ui'
import { useTopologyStore } from '@/stores/topology'
import { useAlarmStore } from '@/stores/alarm'
import { usePanelStream } from '@/composables/usePanelStream'
import { renderText } from '@/utils/renderText'
import SpecialistBadges from './SpecialistBadges.vue'
import PinButton from './PinButton.vue'
import DiagnoseAgainButton from './DiagnoseAgainButton.vue'
import PanelHistory from './PanelHistory.vue'
import { renderInline } from '@/utils/renderText'
import { visiblePoints, hiddenPointCount } from '@/utils/points'

export type CrumbLevel = 'plant' | 'region' | 'enterprise'

const ui = useUIStore()
const topo = useTopologyStore()
const alarms = useAlarmStore()

// ui.activeSite/activeRegion come from GET /api/site (seeded in App.vue's
// onMounted; default to 'Waterworks'/'Metro Region' until that resolves —
// see stores/ui.ts). topo.areas comes from GET /api/topology (loadTopology(),
// same place). Both previously hardcoded here as literal prompt/title
// strings, which meant a genuinely different second plant's PlantPanel
// still talked about "the Waterworks treatment plant" and process areas
// "(Intake, Treatment, Distribution)" regardless of what that plant's own
// topology.yaml actually contained.
const PROMPTS = computed<Record<string, string>>(() => {
  const areaList = topo.areas.length ? topo.areas.join(', ') : 'each process area'
  return {
    plant:      `Provide a high-level status summary of the ${ui.activeSite} treatment plant. Use available tools to check all process areas (${areaList}) and report current status, any alarms, and recommended actions.`,
    region:     `Provide a status summary for every plant in the ${ui.activeRegion}. Check each site individually and report current operational status, any alarms, and recommended actions per site.`,
    enterprise: 'Provide an enterprise-wide status overview across every registered plant. Check each site individually and report current operational status, any alarms, and recommended actions per site.',
  }
})

// Whose conversation this is: one per breadcrumb level.
const target = ref<CrumbLevel>('plant')
const panelTop = ref(0)
const panelLeft = ref(0)
const panelMaxHeight = ref(600)

const visible = computed(() => ui.activePanel === 'plant')
const crumbLevel = computed(() => ui.crumbLevel)

const badgeText = computed(() => {
  const map: Record<string, string> = { plant: 'Plant', region: 'Region', enterprise: 'Enterprise' }
  return map[crumbLevel.value ?? 'plant'] ?? 'Plant'
})

const titleText = computed(() => {
  const map: Record<string, string> = {
    plant: ui.activeSite,
    region: ui.activeRegion,
    enterprise: 'Enterprise',
  }
  return map[crumbLevel.value ?? 'plant'] ?? ui.activeSite
})

// Region/Enterprise breadcrumb levels are cross-plant questions — answered by
// the enterprise orchestrator (diagnose_plant fan-out), never this plant's
// own single/multi-agent loop, regardless of the Multi-Agent toggle.
const chatMode = computed<'single' | 'multi' | 'enterprise'>(() => {
  if (crumbLevel.value === 'region' || crumbLevel.value === 'enterprise') return 'enterprise'
  return ui.multiAgent ? 'multi' : 'single'
})

// Not gated on streamDone, unlike the other panels: the model leads with
// SUMMARY, and the backend sends the verdict as soon as that block is
// complete, usually seconds into a Region/Enterprise turn that can run for
// minutes. The panel goes straight from skeleton to card.
const {
  streamKey, isStreaming, streamDone, renderedContent, followUpText, analysisExpanded,
  statusLine, reset, begin, open, sendFollowUp, history, currentQuestion,
  verdict: summary, analysisText, statusKey,
} = usePanelStream(
  () => `plant:${target.value}`,
  () => ({ mode: chatMode.value }),
  // Region and enterprise cover plants whose alarms this page never sees.
  () => (target.value === 'plant' ? alarms.lastRaised(topo.nodes.map(n => n.id)) : 0),
)

function prompt(): string {
  return PROMPTS.value[target.value] ?? `Provide a status summary of the ${ui.activeSite} treatment plant.`
}

const statusText = computed(() => statusLine(`${titleText.value} · complete`))

// A long list shows its first points until asked (gh-112); each new
// verdict starts collapsed again.
const showAllPoints = ref(false)
watch(summary, () => { showAllPoints.value = false })
const summaryClass = computed(() => `summary-${statusKey.value}`)

function positionPanel() {
  if (ui.panelPinned) return
  const canvas = document.getElementById('topo-canvas')
  if (!canvas) return
  const panelW = 380
  const panelH = 360
  panelLeft.value = canvas.offsetWidth / 2 - panelW / 2
  panelTop.value = canvas.offsetHeight / 2 - panelH / 2
  // maxHeight is canvas-relative: panel must not extend past canvas bottom
  panelMaxHeight.value = canvas.offsetHeight - panelTop.value - 20
}

// Unpinned while open: float it over the canvas again.
watch(() => ui.panelPinned, async (pinned) => {
  if (pinned || !visible.value) return
  await nextTick()
  positionPanel()
})

// The level too: Plant to Region changes it while the panel stays open.
watch([() => ui.activePanel, crumbLevel], async ([panel, level]) => {
  if (panel !== 'plant') return
  if (level !== target.value) reset()
  target.value = level
  await nextTick()
  positionPanel()
  if (target.value === level) open(prompt())
})
</script>

<template>
  <Teleport defer to="#panel-drawer" :disabled="!ui.panelPinned">
  <div
    id="plant-panel"
    class="plant-panel"
    :class="{ visible, docked: ui.panelPinned }"
    :style="ui.panelPinned ? undefined : { top: `${panelTop}px`, left: `${panelLeft}px`, maxHeight: `${panelMaxHeight}px` }"
    @click.stop
  >
    <div class="plant-panel-header">
      <DiagnoseAgainButton :disabled="isStreaming" @again="begin(prompt())" />
      <PinButton />
      <span class="plant-panel-badge">{{ badgeText }}</span>
      <span class="plant-panel-title">{{ titleText }}</span>
      <div class="plant-panel-status" :class="{ streaming: isStreaming, done: streamDone }">
        <span class="plant-status-dot" />
        <span>{{ statusText }}</span>
      </div>
    </div>
    <SpecialistBadges :stream-key="streamKey" />
    <!-- Keyed: another target starts with its own scroll position and collapsed turns. -->
    <div :key="streamKey" class="panel-scroll">
      <PanelHistory :turns="history" :current-question="currentQuestion" />
      <!-- Analyzing skeleton — shown until a SUMMARY block is parseable, not
           until the whole response finishes. Region/Enterprise turns fan
           out across multiple plants and can take minutes, but the model
           leads with SUMMARY before the detailed breakdown, so this
           usually resolves within seconds of the model starting to write
           (right after any tool calls resolve) — the panel goes straight
           to the card, same as every other panel, never showing the raw
           in-progress response. -->
      <div v-if="isStreaming && !summary" class="panel-analyzing">
        <div class="skeleton-line" style="width: 82%" />
        <div class="skeleton-line" style="width: 67%" />
        <div class="skeleton-line" style="width: 91%" />
        <div class="skeleton-line" style="width: 55%" />
      </div>

      <!-- Summary card: shown as soon as SUMMARY is parseable, streaming or not -->
      <template v-else-if="summary">
        <div class="summary-card" :class="summaryClass">
          <div class="summary-header">
            <span class="summary-status">{{ summary.status }}</span>
          </div>
          <p v-if="summary.status_note" class="status-note">{{ summary.status_note }}</p>
          <p v-if="summary.overview" class="summary-overview">{{ summary.overview }}</p>
          <ul v-if="summary.points.length" class="summary-points">
            <li v-for="point in visiblePoints(summary.points, showAllPoints)" :key="point" v-html="renderInline(point)" />
          </ul>
          <button
            v-if="hiddenPointCount(summary.points, showAllPoints)"
            class="points-more"
            @click.stop="showAllPoints = true"
          >Show all {{ summary.points.length }} ↓</button>
          <button class="expand-btn" @click.stop="analysisExpanded = !analysisExpanded">
            {{ analysisExpanded ? 'Hide analysis ↑' : 'Full analysis ↓' }}
          </button>
        </div>
        <div v-if="analysisExpanded" class="plant-panel-body" v-html="renderText(analysisText)" />
      </template>

      <!-- Full text for general conversation / no SUMMARY -->
      <template v-else>
        <div
          class="plant-panel-body"
          :class="{ 'body-preview': streamDone && !analysisExpanded }"
          v-html="renderedContent"
        />
        <button v-if="streamDone" class="expand-btn" @click.stop="analysisExpanded = !analysisExpanded">
          {{ analysisExpanded ? 'Hide analysis ↑' : 'Full analysis ↓' }}
        </button>
      </template>
    </div>
    <div class="plant-panel-footer">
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
    </div>
  </div>
  </Teleport>
</template>

<style scoped>
.plant-panel {
  position: absolute;
  width: 380px;
  background: var(--color-bg2);
  border: 1px solid var(--color-border);
  border-radius: 12px;
  display: flex;
  flex-direction: column;
  z-index: 50;
  overflow: hidden;
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.18s;
  box-shadow: 0 12px 48px rgba(0, 0, 0, 0.6);
}

.panel-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}

/* Pinned into the drawer (gh-101): fills it, no floating chrome. */
.plant-panel.docked {
  position: static;
  width: 100%;
  height: 100%;
  max-height: none;
  border: none;
  border-radius: 0;
  box-shadow: none;
}

.plant-panel.docked:not(.visible) { display: none; }

.plant-panel.visible {
  opacity: 1;
  pointer-events: all;
}

.plant-panel-header {
  position: relative;
  padding: 14px 66px 12px 18px;
  border-bottom: 1px solid var(--color-border);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.plant-panel-badge {
  font-size: 10px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.1em;
  color: var(--color-verified);
}

.plant-panel-title {
  font-size: 16px;
  font-weight: 700;
  color: var(--color-text1);
}

.plant-panel-status {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: var(--color-text2);
}

.plant-status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--color-border);
}

.plant-panel-status.streaming .plant-status-dot {
  background: var(--color-accent);
  animation: blink 1s step-end infinite;
}

.plant-panel-status.done .plant-status-dot {
  background: var(--color-ok);
}

.plant-panel-body {
  padding: 16px 18px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--color-text1);
}

.panel-analyzing {
  padding: 16px 18px;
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

.summary-card {
  padding: 14px 18px;
  border-bottom: 1px solid var(--color-border);
  display: flex;
  flex-direction: column;
  gap: 8px;
  border-left: 3px solid transparent;
}

.summary-normal  { border-left-color: var(--color-ok); }
.summary-anomaly { border-left-color: var(--color-warn); }
.summary-fault   { border-left-color: var(--color-error); }
.summary-unknown { border-left-color: var(--color-border); }

.summary-header {
  display: flex;
  align-items: baseline;
}

.summary-status {
  font-size: 12px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.06em;
}

.summary-normal  .summary-status { color: var(--color-ok); }
.summary-anomaly .summary-status { color: var(--color-warn); }
.summary-fault   .summary-status { color: var(--color-error); }
.summary-unknown .summary-status { color: var(--color-text2); }

.summary-overview {
  font-size: 13px;
  line-height: 1.6;
  color: var(--color-text1);
  margin: 0;
}

.summary-points {
  list-style: none;
  padding: 0;
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.summary-points li {
  font-size: 12px;
  line-height: 1.5;
  color: var(--color-text1);
  padding-left: 12px;
  position: relative;
}

.summary-points li::before {
  content: '·';
  position: absolute;
  left: 0;
  color: var(--color-text2);
}

.body-preview {
  max-height: 200px;
  overflow: hidden;
  mask-image: linear-gradient(to bottom, black 50%, transparent 100%);
  -webkit-mask-image: linear-gradient(to bottom, black 50%, transparent 100%);
}

.expand-btn {
  background: transparent;
  border: none;
  padding: 0 18px 12px;
  font-size: 11px;
  font-weight: 600;
  color: var(--color-accent);
  cursor: pointer;
  text-align: left;
  transition: opacity 0.12s;
}

.expand-btn:hover {
  opacity: 0.75;
}

.plant-panel-body :deep(strong) {
  font-weight: 600;
}

.plant-panel-footer {
  padding: 10px 12px;
  border-top: 1px solid var(--color-border);
  display: flex;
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
