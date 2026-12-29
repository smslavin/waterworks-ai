<script setup lang="ts">
import { onMounted } from 'vue'
import { useUIStore } from '@/stores/ui'
import { useTopologyStore } from '@/stores/topology'
import { useAlarmStore } from '@/stores/alarm'
import { usePanelDismiss } from '@/composables/usePanelDismiss'
import AppHeader from '@/components/header/AppHeader.vue'
import AlarmStrip from '@/components/alarm/AlarmStrip.vue'
import TokenPrompt from '@/components/TokenPrompt.vue'
import IconStrip from '@/components/strip/IconStrip.vue'
import StripFlyout from '@/components/strip/StripFlyout.vue'
import TopoColumns from '@/components/topo/TopoColumns.vue'
import TopoEdges from '@/components/topo/TopoEdges.vue'
import NodePanel from '@/components/panels/NodePanel.vue'
import AreaPanel from '@/components/panels/AreaPanel.vue'
import PlantPanel from '@/components/panels/PlantPanel.vue'
import StatusBar from '@/components/statusbar/StatusBar.vue'
import ApprovalPanel from '@/components/approval/ApprovalPanel.vue'
import { authFetch } from '@/lib/api'

const ui = useUIStore()
const topo = useTopologyStore()
const alarm = useAlarmStore()
usePanelDismiss()

// Carry UI-preference toggles across a cross-plant SiteNav navigation (see
// SiteNav.vue's selectSite) — read synchronously, during setup rather than
// onMounted, so child components (StatusBar -> useReactive) see the correct
// ui.multiAgent from their own mount, not one tick later.
const _carryParams = new URLSearchParams(window.location.search)
if (_carryParams.get('multiAgent') === '1' || _carryParams.get('reactive') === '1') {
  ui.multiAgent = true // reactive requires multi-agent
}

onMounted(async () => {
  try {
    const resp = await fetch('/api/site')
    if (resp.ok) {
      const site = await resp.json() as {
        site_id: string
        site_name: string
        region_name: string
        grafana_port: number
        trust_mode?: string
        configured_trust_mode?: string
      }
      ui.setActiveSite(site.site_name, site.region_name)
      ui.grafanaPort = site.grafana_port
      ui.trustMode = site.trust_mode ?? ''
      ui.configuredTrustMode = site.configured_trust_mode ?? ui.trustMode
    }
  } catch { /* backend not running — keep ui.ts defaults */ }

  // Real equipment/area shape for this plant, replacing the topology
  // store's INITIAL_NODES/AREA_ORDER empty-state fallback — see
  // stores/topology.ts's loadTopology(). Awaited (unlike the fault-status
  // fetch below, which is fire-and-forget) and run before it, so that
  // fault-status's per-node setAlarmState() calls land on this plant's real
  // node list rather than racing ahead of it.
  await topo.loadTopology()
  // After loadTopology(), which resets every badge to 0 (gh-100).
  topo.loadNodeStates()

  if (_carryParams.get('reactive') === '1') {
    try {
      const resp = await authFetch('/api/reactive/toggle', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enable: true }),
      })
      const data = await resp.json() as { enabled: boolean }
      ui.reactiveOn = data.enabled
    } catch { /* backend unreachable — leave default */ }
  }

  if (_carryParams.has('multiAgent') || _carryParams.has('reactive')) {
    // Drop the carry-over params so a manual refresh doesn't re-force these
    // toggles after the operator has since changed them.
    window.history.replaceState({}, '', window.location.pathname)
  }

  try {
    const resp = await fetch('/api/fault/status')
    if (resp.ok) {
      const status = await resp.json() as Record<string, string>
      Object.entries(status).forEach(([nodeId, mode]) => {
        topo.setAlarmState(nodeId, mode === 'normal' ? 'normal' : 'critical')
        if (mode !== 'normal') {
          alarm.addAlarm({
            id: nodeId,
            nodeId,
            severity: 'critical',
            message: mode.replace(/_/g, ' '),
            timestamp: new Date().toISOString(),
          })
        }
      })
    }
  } catch { /* backend not running */ }
  topo.loadInsightCategories()
})
</script>

<template>
  <div id="app">
    <TokenPrompt />
    <AppHeader />
    <AlarmStrip />
    <div class="app-main">
      <IconStrip />
      <div class="app-canvas-wrapper">
        <StripFlyout />
        <div
          id="topo-canvas"
          class="topo-canvas"
          @click="ui.canvasClicked()"
        >
          <TopoColumns />
          <TopoEdges />
          <NodePanel />
          <AreaPanel />
          <PlantPanel />
        </div>
        <!-- Pinned panels teleport in here (gh-101). Always in the DOM, so the
             teleport target never disappears under a mounted panel. -->
        <aside
          id="panel-drawer"
          class="panel-drawer"
          :class="{ open: ui.panelPinned && ui.activePanel !== null }"
        />
        <ApprovalPanel />
      </div>
    </div>
    <StatusBar />
  </div>
</template>

<style scoped>
#app {
  display: flex;
  flex-direction: column;
  height: 100dvh;
  overflow: hidden;
}

.app-main {
  flex: 1;
  display: flex;
  overflow: hidden;
}

.app-canvas-wrapper {
  flex: 1;
  position: relative;
  overflow: hidden;
  display: flex;
}

.topo-canvas {
  flex: 1;
  min-width: 0;
  position: relative;
  overflow: hidden;
  display: flex;
}

/* Compresses the canvas rather than covering it; TopoEdges' ResizeObserver
   redraws the edges. No width transition: edges would redraw every frame. */
.panel-drawer {
  display: none;
  flex: 0 1 380px;
  min-width: 300px;
  border-left: 1px solid var(--color-border);
  background: var(--color-bg2);
  overflow: hidden;
}

.panel-drawer.open {
  display: flex;
  flex-direction: column;
}
</style>
