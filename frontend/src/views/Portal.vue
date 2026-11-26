<script setup lang="ts">
// Client portal: only client-facing data ever reaches this view (server-side projection).
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { call, ApiError, newKey } from '../api'
import ErrorBox from '../components/ErrorBox.vue'
import StatusBadge from '../components/StatusBadge.vue'

const props = defineProps<{ parts: string[] }>()
const mode = computed(() => (props.parts[1] === 'new' ? 'new' : props.parts[1] ? 'detail' : 'list'))
const error = ref<ApiError | null>(null)
const loading = ref(false)
const list = ref<any>({ rows: [], total: 0 })
const d = ref<any>(null)
const meta = ref<any>(null)
const comment = ref('')
const reason = ref('')
const busy = ref(false)
const createKey = newKey()
const form = reactive<any>({ project: '', ticket_type: '', subject: '', description: '', custom: {} })
const type = computed(() => meta.value?.types.find((t: any) => t.name === form.ticket_type))
const fmt = (x?: string) => (x ? x.slice(0, 16).replace('T', ' ') : '—')

async function load() {
  loading.value = true
  error.value = null
  try {
    if (mode.value === 'list') list.value = await call('portal.list_tickets')
    else if (mode.value === 'detail') d.value = await call('portal.get', { ticket: props.parts[1] })
    else meta.value = await call('portal.meta')
  } catch (e) { error.value = e as ApiError } finally { loading.value = false }
}
onMounted(load)
watch(() => props.parts.join('/'), load)

async function run(fn: () => Promise<any>) {
  busy.value = true
  error.value = null
  try { await fn() } catch (e) { error.value = e as ApiError } finally { busy.value = false }
}
const create = () => run(async () => {
  const r = await call('portal.create', { data: { project: form.project, ticket_type: form.ticket_type, subject: form.subject, description: form.description, custom_fields: form.custom }, request_key: createKey }, true)
  location.hash = '#/portal/' + r.ticket
})
const send = () => run(async () => { await call('portal.add_comment', { ticket: d.value.name, body: comment.value, request_key: newKey() }, true); comment.value = ''; await load() })
const decide = (action: string) => run(async () => { await call('portal.decide', { ticket: d.value.name, action, expected_version: d.value.version, reason: reason.value }, true); reason.value = ''; await load() })
</script>

<template>
  <ErrorBox v-if="error" :error="error" @retry="load" />
  <p v-if="loading" role="status">Loading…</p>

  <template v-if="mode === 'list'">
    <div class="row" style="justify-content:space-between"><h2>Your requests</h2><a class="btn primary" href="#/portal/new">New request</a></div>
    <div class="card">
      <p v-if="!loading && !list.rows.length" class="empty">No requests yet.</p>
      <table v-else>
        <thead><tr><th>Request</th><th>Subject</th><th>Status</th><th>Created</th></tr></thead>
        <tbody><tr v-for="r in list.rows" :key="r.name">
          <td><a :href="'#/portal/' + r.name">{{ r.name }}</a></td><td>{{ r.subject }}</td>
          <td><StatusBadge :group="r.state_group" :label="r.state_label" /></td><td>{{ fmt(r.creation) }}</td>
        </tr></tbody>
      </table>
    </div>
  </template>

  <template v-else-if="mode === 'new' && meta">
    <h2>New request</h2>
    <form class="card" @submit.prevent="create">
      <label for="pp">Project</label>
      <select id="pp" v-model="form.project" required><option value="" disabled>Select…</option><option v-for="p in meta.projects" :key="p.name" :value="p.name">{{ p.project_name }}</option></select>
      <label for="pt">Request type</label>
      <select id="pt" v-model="form.ticket_type" required @change="form.custom = {}"><option value="" disabled>Select…</option><option v-for="t in meta.types" :key="t.name" :value="t.name">{{ t.type_label }}</option></select>
      <label for="ps">Subject</label><input id="ps" v-model="form.subject" required maxlength="240" style="width:100%" />
      <label for="pd">Details</label><textarea id="pd" v-model="form.description" rows="5" style="width:100%" />
      <div v-for="f in type?.fields || []" :key="f.field_key" class="field">
        <label :for="'pf_' + f.field_key">{{ f.field_label }}<span v-if="f.is_required"> (required)</span></label>
        <select v-if="f.field_type === 'Choice'" :id="'pf_' + f.field_key" v-model="form.custom[f.field_key]" :required="!!f.is_required"><option value="">—</option><option v-for="c in (f.choices || '').split('\n')" :key="c">{{ c }}</option></select>
        <input v-else :id="'pf_' + f.field_key" v-model="form.custom[f.field_key]" :required="!!f.is_required" :type="f.field_type === 'Date' ? 'date' : f.field_type === 'Number' ? 'number' : 'text'" />
      </div>
      <div class="row" style="margin-top:12px"><button class="primary" :disabled="busy">{{ busy ? 'Sending…' : 'Send request' }}</button><a href="#/portal">Cancel</a></div>
    </form>
  </template>

  <template v-else-if="mode === 'detail' && d">
    <h2>{{ d.name }} — {{ d.subject }}</h2>
    <div class="row"><StatusBadge :group="d.state_group" :label="d.state_label" /><span class="muted">Created {{ fmt(d.created) }}<span v-if="d.due"> · Due {{ fmt(d.due) }}</span></span></div>
    <section v-if="d.pending_decision" class="card" aria-label="Your decision">
      <h3>Waiting for your review</h3>
      <label for="pr">Comment (required to request changes)</label><input id="pr" v-model="reason" style="width:60%" />
      <div class="row" style="margin-top:8px"><button class="primary" :disabled="busy" @click="decide('approve')">Approve</button><button :disabled="busy" @click="decide('request_rework')">Request changes</button></div>
    </section>
    <section class="card"><h3>Details</h3><div v-html="d.description" /></section>
    <section class="card"><h3>Files</h3>
      <p v-if="!d.attachments.length" class="empty">No files shared yet.</p>
      <ul v-else><li v-for="a in d.attachments" :key="a.name"><a :href="'/api/method/tesseract_central.api.portal.download_attachment?attachment=' + a.name">{{ a.file_name }}</a> <span class="muted">v{{ a.version_no }}</span></li></ul></section>
    <section class="card"><h3>Conversation</h3>
      <p v-if="!d.comments.length" class="empty">No messages yet.</p>
      <div v-for="c in d.comments" :key="c.name" style="margin-bottom:8px"><strong>{{ c.author_label }}</strong> <span class="muted">{{ fmt(c.creation) }}</span><div v-html="c.body" /></div>
      <form @submit.prevent="send"><label for="pc">Add a message</label><textarea id="pc" v-model="comment" rows="3" required style="width:100%" /><button class="primary" :disabled="busy">Send</button></form>
    </section>
  </template>
</template>
