import { defineStore } from 'pinia'
import { ref } from 'vue'

export interface SpecialistInfo {
  status: string   // 'running' | 'Normal' | 'Anomaly Detected' | 'Fault Detected' | 'Unknown'
  confidence: number | null
  done: boolean
}

/** A FINDINGS or SUMMARY block, parsed once by the backend (chat-ui/verdict.py)
 *  and sent as a "verdict" SSE event. `block` is the exact text it came from. */
export interface Verdict {
  kind: 'summary' | 'findings'
  status: string
  /** A qualifier written after the status (fieldworks-core 1.8.0), or null.
   *  Absent from a plant still on an older core, whose verdicts the
   *  enterprise region proxy forwards as they are. */
  status_note?: string | null
  confidence: number | null
  overview: string | null
  points: string[]
  block: string
}

/** One chat message, as /api/chat takes it. */
export interface ChatMessage {
  role: 'user' | 'assistant'
  content: string
}

/** A finished turn, kept so the panel can show the whole conversation
 *  (gh-107). `question` is null for the panel's automatic first prompt.
 *  The optional fields bring the turn back as the current one when the
 *  follow-up after it is interrupted (gh-110). */
export interface PanelTurn {
  question: string | null
  content: string
  verdict: Verdict | null
  startedAt?: number
  finishedAt?: number | null
  inputTokens?: number
  specialists?: Record<string, SpecialistInfo>
}

/** What a panel said about one target (a node, an area, a plant level). The
 *  current turn's text and verdict are the stream's own, under the same key. */
export interface Conversation {
  /** Everything sent to /api/chat, up to the current question. */
  messages: ChatMessage[]
  /** Display only: the turns before the current one. */
  history: PanelTurn[]
  currentQuestion: string | null
  /** When the current turn went out, and when its answer was complete. */
  startedAt: number
  finishedAt: number | null
  /** A follow-up stopped mid-answer, to offer again on return. */
  interrupted: string | null
}

/** Every key is a panel and its target: `node:UV_01`, `area:Intake`,
 *  `plant:region`. Kept until the page reloads (gh-110). */
export const useChatStore = defineStore('chat', () => {
  const content    = ref<Record<string, string>>({})
  const streaming  = ref<Record<string, boolean>>({})
  const streamDone = ref<Record<string, boolean>>({})
  const specialists = ref<Record<string, Record<string, SpecialistInfo>>>({})
  const inputTokens = ref<Record<string, number>>({})
  const verdict = ref<Record<string, Verdict | null>>({})
  const failed = ref<Record<string, boolean>>({})
  const conversations = ref<Record<string, Conversation>>({})

  function appendToken(key: string, token: string) {
    content.value[key] = (content.value[key] ?? '') + token
  }

  function startStream(key: string) {
    content.value[key] = ''
    streaming.value[key] = true
    streamDone.value[key] = false
    specialists.value[key] = {}
    inputTokens.value[key] = 0
    verdict.value[key] = null
    failed.value[key] = false
  }

  function finishStream(key: string) {
    streaming.value[key] = false
    streamDone.value[key] = true
    const conv = conversations.value[key]
    if (conv) conv.finishedAt = Date.now()
  }

  /** End a stream that broke, with what to tell the operator. */
  function failStream(key: string, message: string) {
    appendToken(key, message)
    failed.value[key] = true
    finishStream(key)
  }

  function clearContent(key: string) {
    content.value[key] = ''
    streaming.value[key] = false
    streamDone.value[key] = false
    specialists.value[key] = {}
    inputTokens.value[key] = 0
    verdict.value[key] = null
    failed.value[key] = false
  }

  function startConversation(key: string, prompt: string) {
    conversations.value[key] = {
      messages: [{ role: 'user', content: prompt }],
      history: [],
      currentQuestion: null,
      startedAt: Date.now(),
      finishedAt: null,
      interrupted: null,
    }
  }

  /** Move the finished turn into history and make `question` the current one.
   *  Call before the next stream starts: that clears the finished turn. */
  function addQuestion(key: string, question: string) {
    const conv = conversations.value[key]
    if (!conv) return
    const answer = content.value[key] ?? ''
    conv.history = [...conv.history, {
      question: conv.currentQuestion,
      content: answer,
      verdict: verdict.value[key] ?? null,
      startedAt: conv.startedAt,
      finishedAt: conv.finishedAt,
      inputTokens: inputTokens.value[key] ?? 0,
      specialists: specialists.value[key] ?? {},
    }]
    conv.messages = [
      ...conv.messages,
      { role: 'assistant', content: answer },
      { role: 'user', content: question },
    ]
    conv.currentQuestion = question
    conv.startedAt = Date.now()
    conv.finishedAt = null
    conv.interrupted = null
  }

  /** The current turn's stream was stopped before its answer was complete.
   *  A first turn leaves nothing worth keeping; a follow-up goes back to
   *  being a draft, and the turn before it is current again. */
  function dropCurrentTurn(key: string) {
    const conv = conversations.value[key]
    const last = conv?.history[conv.history.length - 1]
    clearContent(key)
    if (!conv || !last) {
      delete conversations.value[key]
      return
    }
    conv.interrupted = conv.currentQuestion
    conv.history = conv.history.slice(0, -1)
    conv.messages = conv.messages.slice(0, -2)
    conv.currentQuestion = last.question
    conv.startedAt = last.startedAt ?? 0
    conv.finishedAt = last.finishedAt ?? null
    content.value[key] = last.content
    verdict.value[key] = last.verdict
    inputTokens.value[key] = last.inputTokens ?? 0
    specialists.value[key] = last.specialists ?? {}
    streamDone.value[key] = true
  }

  function setVerdict(key: string, v: Verdict) {
    verdict.value[key] = v
  }

  function updateSpecialist(key: string, name: string, info: SpecialistInfo) {
    if (!specialists.value[key]) specialists.value[key] = {}
    specialists.value[key]![name] = info
  }

  function setInputTokens(key: string, tokens: number) {
    inputTokens.value[key] = tokens
  }

  return {
    content, streaming, streamDone, specialists, inputTokens, verdict, failed, conversations,
    appendToken, startStream, finishStream, failStream, clearContent,
    startConversation, addQuestion, dropCurrentTurn,
    updateSpecialist, setInputTokens, setVerdict,
  }
})
