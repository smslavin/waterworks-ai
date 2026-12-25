import { computed, toValue, type MaybeRefOrGetter } from 'vue'
import { useChatStore, type Verdict } from '@/stores/chat'

const STATUS_KEYS: Record<string, string> = {
  'Normal': 'normal',
  'Anomaly Detected': 'anomaly',
  'Fault Detected': 'fault',
}

/** 'normal' | 'anomaly' | 'fault' | 'unknown', for CSS class suffixes. */
export function statusKeyOf(status: string | undefined | null): string {
  return STATUS_KEYS[status ?? ''] ?? 'unknown'
}

/** A response's text with its verdict block taken out, wherever in the
 *  response it landed. Matches the exact block the backend parsed; nothing
 *  here parses text (gh-25). Used for the live turn and for past turns
 *  (gh-107). */
export function analysisOf(content: string, verdict: Verdict | null): string {
  const block = verdict?.block
  if (!block) return content
  const i = content.lastIndexOf(block)
  if (i < 0) return content
  return (content.slice(0, i) + content.slice(i + block.length)).trim()
}

/** The verdict for a panel's stream, and its text with the block taken out.
 *
 *  The backend parses the FINDINGS/SUMMARY block once and sends it as a
 *  "verdict" event (chat-ui/verdict.py). Each panel used to run its own regex
 *  over the text, and they had drifted apart (gh-25). */
export function useVerdict(key: MaybeRefOrGetter<string>) {
  const chat = useChatStore()

  const verdict = computed(() => chat.verdict[toValue(key)] ?? null)

  /** Everything but the block. */
  const analysisText = computed(() => analysisOf(chat.content[toValue(key)] ?? '', verdict.value))

  /** 'normal' | 'anomaly' | 'fault' | 'unknown', for CSS class suffixes. */
  const statusKey = computed(() => statusKeyOf(verdict.value?.status))

  return { verdict, analysisText, statusKey }
}
