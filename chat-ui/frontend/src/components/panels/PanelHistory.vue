<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import type { PanelTurn } from '@/stores/chat'
import { analysisOf, statusKeyOf } from '@/composables/useVerdict'
import { renderInline, renderText } from '@/utils/renderText'
import { hiddenPointCount, visiblePoints } from '@/utils/points'

// Earlier turns of a panel's conversation, above the current answer (gh-107).
// Renders snapshots only: status and topology colors follow the live turn.
const props = defineProps<{
  turns: PanelTurn[]
  currentQuestion: string | null
}>()

// Earlier turns stay fully shown, as they were when answered; the operator
// can collapse one to its card (gh-112).
const collapsed = ref<Set<number>>(new Set())

function toggle(i: number) {
  const next = new Set(collapsed.value)
  if (next.has(i)) next.delete(i)
  else next.add(i)
  collapsed.value = next
}

// Turns whose long verdict list is shown in full (gh-112).
const allPoints = ref<Set<number>>(new Set())

function showAllPoints(i: number) {
  allPoints.value = new Set(allPoints.value).add(i)
}

// Keyed by position, so neither may carry over to the next conversation. (A
// new target remounts this component; this covers a fresh diagnosis of the
// same one.)
watch(() => props.turns.length, (n, prev) => {
  if (n < prev) {
    collapsed.value = new Set()
    allPoints.value = new Set()
  }
})

// When a follow-up goes out, or a kept conversation opens, move only the panel's own scroll area, never
// scrollIntoView: that also scrolls ancestors (the topology canvas, the
// page). The question lands 40% down, with the previous turn's end above it
// and room below for the answer as it streams.
const QUESTION_AT = 0.4
const currentEl = ref<HTMLElement | null>(null)
watch(() => props.currentQuestion, async (q) => {
  if (!q) return
  await nextTick()
  const el = currentEl.value
  const scroller = el?.closest<HTMLElement>('.panel-scroll')
  if (!el || !scroller) return
  const offset = el.getBoundingClientRect().top - scroller.getBoundingClientRect().top
  scroller.scrollTop = Math.max(0, scroller.scrollTop + offset - scroller.clientHeight * QUESTION_AT)
}, { immediate: true })
</script>

<template>
  <div v-if="turns.length" class="panel-history">
    <div v-for="(turn, i) in turns" :key="i" class="history-turn">
      <p class="turn-question" :class="{ initial: turn.question === null }">
        {{ turn.question ?? 'Initial diagnosis' }}
      </p>

      <div v-if="turn.verdict" class="history-card" :class="`verdict-${statusKeyOf(turn.verdict.status)}`">
        <div class="history-card-header">
          <span class="history-status">{{ turn.verdict.status }}</span>
          <span v-if="turn.verdict.confidence !== null" class="history-conf">
            {{ Math.round(turn.verdict.confidence * 100) }}%
          </span>
        </div>
        <p v-if="turn.verdict.status_note" class="status-note">{{ turn.verdict.status_note }}</p>
        <p v-if="turn.verdict.overview" class="history-overview">{{ turn.verdict.overview }}</p>
        <ul v-if="turn.verdict.points.length" class="history-points">
          <li
            v-for="point in visiblePoints(turn.verdict.points, allPoints.has(i))"
            :key="point"
            v-html="renderInline(point)"
          />
        </ul>
        <button
          v-if="hiddenPointCount(turn.verdict.points, allPoints.has(i))"
          class="points-more"
          @click.stop="showAllPoints(i)"
        >Show all {{ turn.verdict.points.length }} ↓</button>
      </div>

      <div
        v-if="!turn.verdict || !collapsed.has(i)"
        class="history-body"
        :class="{ preview: collapsed.has(i) }"
        v-html="renderText(analysisOf(turn.content, turn.verdict))"
      />
      <button class="history-expand" @click.stop="toggle(i)">
        {{ collapsed.has(i) ? 'Show analysis ↓' : 'Collapse ↑' }}
      </button>
    </div>
  </div>
  <p v-if="currentQuestion" ref="currentEl" class="turn-question current">
    {{ currentQuestion }}
  </p>
</template>

<style scoped>
.panel-history {
  border-bottom: 1px solid var(--color-border);
}

.history-turn {
  padding: 10px 16px 8px;
  border-bottom: 1px dashed var(--color-border);
}

.history-turn:last-child { border-bottom: none; }

.turn-question {
  margin: 0 0 6px;
  font-size: 12px;
  font-weight: 600;
  color: var(--color-text1);
}

.turn-question.initial {
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  font-size: 10px;
  color: var(--color-text2);
}

.turn-question.current {
  margin: 0;
  padding: 10px 16px 0;
}

.history-card {
  padding: 6px 10px;
  border-left: 3px solid var(--color-border);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.verdict-normal  { border-left-color: var(--color-ok); }
.verdict-anomaly { border-left-color: var(--color-warn); }
.verdict-fault   { border-left-color: var(--color-error); }

.history-card-header {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
}

.history-status {
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--color-text2);
}

.verdict-normal  .history-status { color: var(--color-ok); }
.verdict-anomaly .history-status { color: var(--color-warn); }
.verdict-fault   .history-status { color: var(--color-error); }

.history-conf {
  font-size: 11px;
  color: var(--color-text2);
}

.history-overview,
.history-points {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--color-text1);
}

.history-points {
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.history-points li {
  padding-left: 12px;
  position: relative;
}

.history-points li::before {
  content: '·';
  position: absolute;
  left: 0;
  color: var(--color-text2);
}

.history-body {
  margin-top: 6px;
  font-size: 12px;
  line-height: 1.55;
  color: var(--color-text1);
}

.history-body.preview {
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.history-expand {
  margin-top: 4px;
  padding: 0;
  border: none;
  background: none;
  font-size: 11px;
  color: var(--color-text2);
  cursor: pointer;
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
