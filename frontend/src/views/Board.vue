<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { call, ApiError, newKey } from '../api'
import ErrorBox from '../components/ErrorBox.vue'

const cols = ref<Record<string, any>>({})
const error = ref<ApiError | null>(null)
const loading = ref(true)
const over = ref('')
let dragged: any = null

async function load() {
  loading.value = true
  error.value = null
  try { cols.value = await call('tickets.board') } catch (e) { error.value = e as ApiError } finally { loading.value = false }
}
onMounted(load)

// A drop only *requests* the transition that leads to the target column; the server decides.
async function drop(group: string) {
  over.value = ''
  if (!dragged || dragged.state_group === group) return
  try {
    const d = await call('tickets.get', { ticket: dragged.name })
    const act = d.actions.find((a: any) => !a.needs_owner && !a.requires_reason && !a.requires_evidence && a.to_label === group)
    if (!act) throw new ApiError('invalid_transition', `No direct move from ${dragged.state_group} to ${group} is available to you. Open the ticket to choose an action.`)
    await call('tickets.transition', { ticket: d.name, action: act.action_key, expected_version: d.version, request_key: newKey() }, true)
    await load()
  } catch (e) { error.value = e as ApiError }
}
</script>
<template>
  <h2>Board</h2>
  <p v-if="loading" role="status">Loading…</p>
  <ErrorBox v-if="error" :error="error" @retry="load" />
  <p class="muted">Drag a card to another column to request that transition. Keyboard users: open the ticket and use its action buttons.</p>
  <div v-if="!loading" class="board">
    <section v-for="(c, g) in cols" :key="g" class="col" :class="{ over: over === g }" :aria-label="g + ' column'"
      @dragover.prevent="over = String(g)" @dragleave="over = ''" @drop.prevent="drop(String(g))">
      <h3>{{ g }} <span class="muted">({{ c.total }})</span></h3>
      <p v-if="!c.rows.length" class="muted">Empty</p>
      <div v-for="r in c.rows" :key="r.name" class="tile" draggable="true" @dragstart="dragged = r">
        <a :href="'#/tickets/' + r.name">{{ r.name }}</a>
        <div>{{ r.subject }}</div>
        <div class="muted">{{ r.owner_name || 'Unassigned' }} · {{ r.priority }}</div>
      </div>
    </section>
  </div>
</template>
