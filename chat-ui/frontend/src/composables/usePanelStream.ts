import { computed, ref } from 'vue'
import { useChatStore, type Verdict } from '@/stores/chat'
import { useSSE, type SSEMessage, type SSEOptions } from '@/composables/useSSE'
import { useVerdict } from '@/composables/useVerdict'
import { renderText } from '@/utils/renderText'

/** A finished turn, kept so the panel can show the whole conversation
 *  (gh-107). `question` is null for the panel's automatic first prompt. */
export interface PanelTurn {
  question: string | null
  content: string
  verdict: Verdict | null
}

/** Matches the backend's CONTEXT_WINDOW_TOKENS default (claude_loop.py). */
const CONTEXT_WINDOW_TOKENS = 200_000

/** The conversation behind one diagnostic panel: its stream, follow-ups and
 *  verdict. NodePanel, AreaPanel and PlantPanel each carried a copy of this
 *  (gh-29); they now differ only in their prompt, layout and card gating.
 *
 *  `options` is read each time a request goes out, so a panel can depend on
 *  live UI state (multi-agent toggle, breadcrumb level). */
export function usePanelStream(key: string, options: () => SSEOptions) {
  const chat = useChatStore()
  const { stream, stopStream } = useSSE()

  const isStreaming = computed(() => chat.streaming[key] ?? false)
  const streamDone = computed(() => chat.streamDone[key] ?? false)
  const content = computed(() => chat.content[key] ?? '')
  const renderedContent = computed(() => renderText(content.value))
  const followUpText = ref('')
  const analysisExpanded = ref(false)
  const conversationLog = ref<SSEMessage[]>([])
  // Display only: what goes to /api/chat is conversationLog. Lasts for the
  // panel's current conversation; begin() and reset() clear it (gh-107).
  const history = ref<PanelTurn[]>([])
  const currentQuestion = ref<string | null>(null)

  const contextPct = computed(() => {
    const tokens = chat.inputTokens[key] ?? 0
    return tokens ? Math.round((tokens / CONTEXT_WINDOW_TOKENS) * 100) : null
  })

  /** "Analyzing…" while streaming, else `doneLabel` plus context usage. */
  function statusLine(doneLabel: string): string {
    if (isStreaming.value) return 'Analyzing…'
    return contextPct.value === null ? doneLabel : `${doneLabel} · ctx ${contextPct.value}%`
  }

  /** Drop the follow-up draft and any stream in flight. */
  function reset() {
    followUpText.value = ''
    analysisExpanded.value = false
    history.value = []
    currentQuestion.value = null
    stopStream(key)
  }

  /** Start a fresh conversation with `prompt`. */
  function begin(prompt: string) {
    const initial: SSEMessage = { role: 'user', content: prompt }
    conversationLog.value = [initial]
    history.value = []
    currentQuestion.value = null
    stream(key, [initial], options())
  }

  function sendFollowUp() {
    const text = followUpText.value.trim()
    if (!text || isStreaming.value) return
    followUpText.value = ''
    analysisExpanded.value = false
    // Not streaming (checked above), so the current turn is complete and
    // chat.verdict[key] is still its verdict: the next stream clears it.
    history.value = [
      ...history.value,
      { question: currentQuestion.value, content: content.value, verdict: chat.verdict[key] ?? null },
    ]
    currentQuestion.value = text
    const messages: SSEMessage[] = [
      ...conversationLog.value,
      { role: 'assistant', content: content.value },
      { role: 'user', content: text },
    ]
    conversationLog.value = messages
    stream(key, messages, options())
  }

  return {
    isStreaming, streamDone, content, renderedContent,
    followUpText, analysisExpanded, conversationLog, history, currentQuestion, contextPct,
    statusLine, reset, begin, sendFollowUp,
    ...useVerdict(key),
  }
}
