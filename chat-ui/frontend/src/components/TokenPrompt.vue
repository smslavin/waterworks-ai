<script setup lang="ts">
// Shown when a gated call comes back 401 (gh-109): the page has no token
// (opened at the bare URL in a fresh browser) or holds one the server
// refuses (rotated, or mistyped). Saving reloads the page, so every store
// loads again with the new token instead of each retrying on its own.
import { ref } from 'vue'
import { saveToken, tokenProblem } from '@/lib/api'

const value = ref('')

function save() {
  const token = value.value.trim()
  if (!token) return
  saveToken(token)
  location.reload()
}
</script>

<template>
  <form v-if="tokenProblem" class="token-prompt" @submit.prevent="save">
    <span class="token-message">
      {{ tokenProblem === 'refused' ? 'That token was refused.' : 'Needs the API token.' }}
    </span>
    <label for="token-prompt-input">API token</label>
    <input
      id="token-prompt-input"
      v-model="value"
      type="password"
      autocomplete="off"
      spellcheck="false"
      required
    >
    <button type="submit">Save</button>
  </form>
</template>

<style scoped>
.token-prompt {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 16px;
  background: var(--color-bg2);
  border-bottom: 1px solid var(--color-error);
  font-size: 13px;
  color: var(--color-text1);
}

.token-message {
  color: var(--color-error);
  font-weight: 600;
}

label {
  color: var(--color-text2);
}

input {
  width: 260px;
  padding: 4px 8px;
  background: var(--color-bg);
  border: 1px solid var(--color-border);
  border-radius: 4px;
  color: var(--color-text1);
  font-family: var(--font-mono);
}

button {
  padding: 4px 12px;
  background: var(--color-accent);
  border: none;
  border-radius: 4px;
  color: var(--color-bg);
  font-weight: 600;
  cursor: pointer;
}
</style>
