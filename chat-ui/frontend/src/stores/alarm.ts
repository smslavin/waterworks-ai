import { defineStore } from 'pinia'
import { ref } from 'vue'

export type AlarmSeverity = 'critical' | 'warning'

export interface Alarm {
  id: string
  nodeId: string
  severity: AlarmSeverity
  message: string
  timestamp: string
  content?: string
}

const INITIAL_ALARMS: Alarm[] = []

export const useAlarmStore = defineStore('alarm', () => {
  const alarms = ref<Alarm[]>(INITIAL_ALARMS.map(a => ({ ...a })))

  // When each node last got a new or more severe alarm. Alarm ids are
  // `<node>_<attribute>`, so one that is acknowledged and fires again has the
  // same id; only the time tells them apart (gh-110).
  const raisedAt = ref<Record<string, number>>({})

  function acknowledge(id: string) {
    const idx = alarms.value.findIndex(a => a.id === id)
    if (idx !== -1) alarms.value.splice(idx, 1)
  }

  function addAlarm(alarm: Alarm) {
    const existing = alarms.value.find(a => a.id === alarm.id)
    if (!existing) {
      alarms.value.push(alarm)
    } else if (existing.severity === 'warning' && alarm.severity === 'critical') {
      existing.severity = alarm.severity
      existing.message = alarm.message
    } else {
      return
    }
    raisedAt.value[alarm.nodeId] = Date.now()
  }

  /** When any of these nodes last got a new or more severe alarm; 0 if never. */
  function lastRaised(nodeIds: string[]): number {
    return Math.max(0, ...nodeIds.map(id => raisedAt.value[id] ?? 0))
  }

  function setAlarmContent(id: string, content: string) {
    const a = alarms.value.find(a => a.id === id)
    if (a) a.content = content
  }

  return { alarms, acknowledge, addAlarm, setAlarmContent, lastRaised }
})
