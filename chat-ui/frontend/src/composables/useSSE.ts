import { onUnmounted } from 'vue'
import { useChatStore, type ChatMessage, type Verdict } from '@/stores/chat'
import { useUIStore } from '@/stores/ui'
import { useApprovalStore, type BackendActionProposal } from '@/stores/approval'
import { useTopologyStore } from '@/stores/topology'
import { authFetch } from '@/lib/api'

export type SSEMessage = ChatMessage

export interface SSEOptions {
  mode?: 'single' | 'multi' | 'enterprise'
  scope?: string
}

export function useSSE() {
  const chat = useChatStore()
  const ui = useUIStore()
  const approval = useApprovalStore()
  const topo = useTopologyStore()
  const controllers: Record<string, AbortController> = {}

  async function stream(key: string, messages: SSEMessage[], opts: SSEOptions = {}) {
    stopStream(key)
    chat.startStream(key)

    const controller = new AbortController()
    controllers[key] = controller

    try {
      const resp = await authFetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          messages,
          mode: opts.mode ?? 'single',
          ...(opts.scope ? { scope: opts.scope } : {}),
          ...(ui.selectedModel ? { model: ui.selectedModel } : {}),
          ...((ui.deepReasoning && (opts.mode ?? 'single') === 'single') ? { thinking: true } : {}),
        }),
        signal: controller.signal,
      })

      if (!resp.ok || !resp.body) {
        chat.failStream(key, `*Error ${resp.status}: could not connect to backend.*`)
        return
      }

      const reader = resp.body.getReader()
      const decoder = new TextDecoder()
      let buf = ''
      let finished = false
      let afterToolCall = false

      while (true) {
        const { done, value } = await reader.read()
        // Stopped: this key may already belong to a newer stream.
        if (controller.signal.aborted) return
        if (done) break
        buf += decoder.decode(value, { stream: true })
        const lines = buf.split('\n')
        buf = lines.pop() ?? ''
        for (const line of lines) {
          if (!line.startsWith('data: ')) continue
          const raw = line.slice(6).trim()
          if (!raw) continue
          try {
            const evt = JSON.parse(raw) as { type: string; [k: string]: unknown }
            if (evt.type === 'text') {
              const prefix = afterToolCall ? '\n\n' : ''
              afterToolCall = false
              chat.appendToken(key, prefix + (evt.text as string))
            } else if (evt.type === 'verdict') {
              chat.setVerdict(key, evt as unknown as Verdict)
            } else if (evt.type === 'tool_call') {
              afterToolCall = true
            } else if (evt.type === 'specialist_start') {
              chat.updateSpecialist(key, evt.specialist as string, { status: 'running', confidence: null, done: false })
            } else if (evt.type === 'specialist_done') {
              chat.updateSpecialist(key, evt.specialist as string, { status: evt.status as string, confidence: evt.confidence as number, done: true })
              if ((opts.mode ?? 'single') === 'multi') {
                topo.applySpecialistFindings(evt.specialist as string, evt.status as string, evt.units as string[] | undefined)
              }
            } else if (evt.type === 'done') {
              if (evt.input_tokens !== undefined) {
                chat.setInputTokens(key, evt.input_tokens as number)
              }
              chat.finishStream(key)
              finished = true
            } else if (evt.type === 'error') {
              chat.failStream(key, `\n\n*Error: ${evt.error as string}*`)
              finished = true
            } else if (evt.type === 'action_proposed' || evt.type === 'action_recommended') {
              approval.pushFromBackend(evt as unknown as BackendActionProposal)
            }
          } catch { /* ignore malformed lines */ }
        }
      }

      if (!finished) chat.finishStream(key)
    } catch (err) {
      if ((err as Error).name !== 'AbortError') {
        chat.failStream(key, '\n\n*Connection error — is the backend running?*')
      }
    } finally {
      if (controllers[key] === controller) delete controllers[key]
    }
  }

  function stopStream(key: string) {
    controllers[key]?.abort()
    delete controllers[key]
  }

  onUnmounted(() => {
    Object.values(controllers).forEach(c => c.abort())
  })

  return { stream, stopStream }
}
