import { computed, getCurrentScope, onScopeDispose, ref, toValue, type MaybeRefOrGetter } from 'vue'
import { useChatStore } from '@/stores/chat'
import { useSSE, type SSEOptions } from '@/composables/useSSE'
import { useVerdict } from '@/composables/useVerdict'
import { agoLabel } from '@/utils/agoLabel'
import { renderText } from '@/utils/renderText'

/** Matches the backend's CONTEXT_WINDOW_TOKENS default (claude_loop.py). */
const CONTEXT_WINDOW_TOKENS = 200_000

const CLOCK_MS = 30_000

/** The conversation behind one diagnostic panel: its stream, follow-ups and
 *  verdict. NodePanel, AreaPanel and PlantPanel each carried a copy of this
 *  (gh-29); they now differ only in their prompt, layout and card gating.
 *
 *  `key` names the panel and its current target (`node:UV_01`). Everything
 *  returned follows it, and each target's conversation stays in the chat
 *  store, so coming back to a target shows it again (gh-110).
 *
 *  `options` is read each time a request goes out, so a panel can depend on
 *  live UI state (multi-agent toggle, breadcrumb level). `lastAlarmAt` says
 *  when the current target last got a new or more severe alarm. */
export function usePanelStream(
  key: MaybeRefOrGetter<string>,
  options: () => SSEOptions,
  lastAlarmAt: () => number = () => 0,
) {
  const chat = useChatStore()
  const { stream, stopStream } = useSSE()

  const streamKey = computed(() => toValue(key))
  const conversation = computed(() => chat.conversations[streamKey.value] ?? null)
  const isStreaming = computed(() => chat.streaming[streamKey.value] ?? false)
  const streamDone = computed(() => chat.streamDone[streamKey.value] ?? false)
  const content = computed(() => chat.content[streamKey.value] ?? '')
  const renderedContent = computed(() => renderText(content.value))
  const followUpText = ref('')
  const analysisExpanded = ref(false)
  const history = computed(() => conversation.value?.history ?? [])
  const currentQuestion = computed(() => conversation.value?.currentQuestion ?? null)

  const contextPct = computed(() => {
    const tokens = chat.inputTokens[streamKey.value] ?? 0
    return tokens ? Math.round((tokens / CONTEXT_WINDOW_TOKENS) * 100) : null
  })

  // Moves the answer's age along while the panel sits open.
  const now = ref(Date.now())
  const answerAge = computed(() => {
    const at = conversation.value?.finishedAt
    return at ? agoLabel(Math.max(now.value, at) - at) : null
  })

  /** "Analyzing…" while streaming, else `doneLabel`, context use and age. */
  function statusLine(doneLabel: string): string {
    if (isStreaming.value) return 'Analyzing…'
    const parts = [doneLabel]
    if (contextPct.value !== null) parts.push(`ctx ${contextPct.value}%`)
    if (answerAge.value) parts.push(answerAge.value)
    return parts.join(' · ')
  }

  /** Leave the current target: drop the follow-up draft and stop a stream in
   *  flight. Finished turns stay in the store. Call before `key` changes. */
  function reset() {
    followUpText.value = ''
    analysisExpanded.value = false
    const k = streamKey.value
    const unfinished = isStreaming.value
    stopStream(k)
    if (unfinished) chat.dropCurrentTurn(k)
  }

  /** Start a fresh conversation with `prompt`. */
  function begin(prompt: string) {
    followUpText.value = ''
    analysisExpanded.value = false
    const k = streamKey.value
    chat.startConversation(k, prompt)
    void stream(k, chat.conversations[k]!.messages, options())
  }

  /** Show the target's kept conversation, or begin one with `prompt` if there
   *  is none, its first turn failed, or an alarm came in after its last turn
   *  went out. */
  function open(prompt: string) {
    now.value = Date.now()
    const conv = conversation.value
    const neverAnswered = conv?.history.length === 0 && chat.failed[streamKey.value]
    if (!conv || neverAnswered || lastAlarmAt() > conv.startedAt) {
      begin(prompt)
      return
    }
    if (conv.interrupted) {
      followUpText.value = conv.interrupted
      conv.interrupted = null
    }
  }

  function sendFollowUp() {
    const text = followUpText.value.trim()
    if (!text || isStreaming.value || !conversation.value) return
    followUpText.value = ''
    analysisExpanded.value = false
    const k = streamKey.value
    chat.addQuestion(k, text)
    void stream(k, chat.conversations[k]!.messages, options())
  }

  if (getCurrentScope()) {
    const clock = setInterval(() => { now.value = Date.now() }, CLOCK_MS)
    onScopeDispose(() => {
      clearInterval(clock)
      reset()
    })
  }

  return {
    streamKey, isStreaming, streamDone, content, renderedContent,
    followUpText, analysisExpanded, history, currentQuestion, contextPct,
    statusLine, reset, begin, open, sendFollowUp,
    ...useVerdict(streamKey),
  }
}
