<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { call, ApiError } from '../api'
import TicketTable from '../components/TicketTable.vue'
import ErrorBox from '../components/ErrorBox.vue'

const data = ref<any>(null)
const error = ref<ApiError | null>(null)
const loading = ref(true)
async function load() {
  loading.value = true
  error.value = null
  try { data.value = await call('tickets.department_queue') } catch (e) { error.value = e as ApiError } finally { loading.value = false }
}
onMounted(load)
</script>
<template>
  <h2>Department queue</h2>
  <p v-if="loading" role="status">Loading…</p>
  <ErrorBox v-else-if="error" :error="error" @retry="load" />
  <template v-else>
    <section class="card"><h3>Unassigned ({{ data.unassigned.length }})</h3><TicketTable :rows="data.unassigned" empty="No unassigned tickets." /></section>
    <section class="card"><h3>Waiting for acceptance ({{ data.pending_acceptance.length }})</h3><TicketTable :rows="data.pending_acceptance" empty="None." /></section>
    <section class="card"><h3>Overdue / escalate ({{ data.overdue.length }})</h3><TicketTable :rows="data.overdue" empty="Nothing overdue." /></section>
    <section class="card">
      <h3>Workload</h3>
      <p v-if="!data.workload.length" class="empty">No assigned work.</p>
      <table v-else>
        <thead><tr><th>Person</th><th>Open</th><th>Overdue</th></tr></thead>
        <tbody><tr v-for="w in data.workload" :key="w.person"><td>{{ w.person_name }}</td><td>{{ w.open_tickets }}</td><td>{{ w.overdue || 0 }}</td></tr></tbody>
      </table>
    </section>
  </template>
</template>
