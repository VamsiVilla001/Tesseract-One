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
  try { data.value = await call('tickets.my_work') } catch (e) { error.value = e as ApiError } finally { loading.value = false }
}
onMounted(load)
const sections: [string, string][] = [
  ['assigned', 'Assigned to me'], ['to_review', 'Waiting for my review'], ['overdue', 'Overdue'],
  ['blocked', 'Blocked'], ['created', 'Created by me'], ['watching', 'Watching'],
]
</script>
<template>
  <h2>My Work</h2>
  <p v-if="loading" role="status">Loading…</p>
  <ErrorBox v-else-if="error" :error="error" @retry="load" />
  <template v-else>
    <div class="statrow" aria-label="Summary">
      <div v-for="[k, label] in sections.slice(0, 4)" :key="k" class="stat" :class="{ alert: (k === 'overdue' || k === 'blocked') && data[k].length }">
        <div class="value">{{ data[k].length }}</div><div class="label">{{ label }}</div>
      </div>
    </div>
    <section v-for="[k, label] in sections" :key="k" class="card" :aria-label="label">
      <h3>{{ label }} <span class="muted">({{ data[k].length }})</span></h3>
      <TicketTable :rows="data[k]" empty="Nothing here." />
    </section>
  </template>
</template>
