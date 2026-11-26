<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { call, ApiError, newKey } from '../api'
import ErrorBox from '../components/ErrorBox.vue'

const rows = ref<any[]>([])
const error = ref<ApiError | null>(null)
const loading = ref(true)
const reason = ref<Record<string, string>>({})
async function load() {
  loading.value = true
  error.value = null
  try { rows.value = await call('tickets.approvals_inbox') } catch (e) { error.value = e as ApiError } finally { loading.value = false }
}
onMounted(load)
async function decide(r: any, action: 'approve' | 'request_rework') {
  try {
    await call('tickets.transition', { ticket: r.ticket, action, expected_version: r.version, reason: reason.value[r.approval], request_key: newKey() }, true)
    await load()
  } catch (e) { error.value = e as ApiError }
}
</script>
<template>
  <h2>Approval inbox</h2>
  <ErrorBox v-if="error" :error="error" @retry="load" />
  <p v-if="loading" role="status">Loading…</p>
  <p v-else-if="!rows.length" class="empty">Nothing is waiting for your decision.</p>
  <div v-for="r in rows" :key="r.approval" class="card">
    <h3><a :href="'#/tickets/' + r.ticket">{{ r.ticket }}</a> — {{ r.subject }}</h3>
    <p class="muted">Owner: {{ r.owner_name }} · Requested by {{ r.requester_name }}</p>
    <p><strong>Acceptance criteria</strong><br />{{ r.acceptance_criteria || '—' }}</p>
    <p><strong>Resolution note</strong><br />{{ r.resolution_note || '—' }}</p>
    <label :for="'rs' + r.approval">Reason (required for rework)</label>
    <input :id="'rs' + r.approval" v-model="reason[r.approval]" style="width:60%" />
    <div class="row" style="margin-top:8px">
      <button class="primary" @click="decide(r, 'approve')">Approve</button>
      <button @click="decide(r, 'request_rework')">Request rework</button>
    </div>
  </div>
</template>
