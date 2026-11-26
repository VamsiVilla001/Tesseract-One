<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { call, ApiError } from '../api'
import TicketTable from '../components/TicketTable.vue'
import ErrorBox from '../components/ErrorBox.vue'

const f = reactive({ search: '', scope: 'all', state_group: '', priority: '', order_by: 'modified desc', page: 1 })
const data = ref<any>({ rows: [], total: 0 })
const error = ref<ApiError | null>(null)
const loading = ref(true)
const priorities = ref<string[]>([])
const groups = ['Open', 'Assigned', 'In Progress', 'Blocked', 'On Hold', 'Review', 'Resolved', 'Closed', 'Cancelled']

async function load() {
  loading.value = true
  error.value = null
  try {
    data.value = await call('tickets.list_tickets', {
      filters: { state_group: f.state_group || undefined, priority: f.priority || undefined },
      scope: f.scope, search: f.search, order_by: f.order_by, page: f.page,
    })
  } catch (e) { error.value = e as ApiError } finally { loading.value = false }
}
const apply = () => { f.page = 1; load() }
onMounted(async () => {
  load()
  try { priorities.value = (await call('tickets.meta')).priorities } catch { /* the filter simply stays empty */ }
})
</script>
<template>
  <h2>Tickets</h2>
  <form class="row card" role="search" @submit.prevent="apply">
    <label class="sr" for="q">Search</label><input id="q" v-model="f.search" placeholder="Search subject or ticket ID" />
    <label class="sr" for="sc">Scope</label>
    <select id="sc" v-model="f.scope" @change="apply">
      <option value="all">All visible</option><option value="mine">Assigned to me</option><option value="created">Created by me</option>
      <option value="review">To review</option><option value="watching">Watching</option><option value="unassigned">Unassigned</option>
    </select>
    <label class="sr" for="st">Status</label>
    <select id="st" v-model="f.state_group" @change="apply"><option value="">Any status</option><option v-for="g in groups" :key="g">{{ g }}</option></select>
    <label class="sr" for="pr">Priority</label>
    <select id="pr" v-model="f.priority" @change="apply"><option value="">Any priority</option><option v-for="p in priorities" :key="p">{{ p }}</option></select>
    <label class="sr" for="or">Sort</label>
    <select id="or" v-model="f.order_by" @change="apply">
      <option value="modified desc">Recently updated</option><option value="due asc">Due soonest</option>
      <option value="priority desc">Priority</option><option value="creation desc">Newest</option>
    </select>
    <button class="primary">Search</button>
  </form>
  <p v-if="loading" role="status">Loading…</p>
  <ErrorBox v-else-if="error" :error="error" @retry="load" />
  <div v-else class="card">
    <TicketTable :rows="data.rows" />
    <div class="row" style="margin-top:8px">
      <span class="muted">{{ data.total }}{{ data.total_capped ? '+' : '' }} tickets</span><span style="flex:1" />
      <button :disabled="f.page <= 1" @click="f.page--; load()">Previous</button>
      <button :disabled="data.rows.length < (data.limit || 1)" @click="f.page++; load()">Next</button>
    </div>
  </div>
</template>
