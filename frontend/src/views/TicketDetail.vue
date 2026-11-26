<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { call, upload, ApiError, newKey } from '../api'
import ErrorBox from '../components/ErrorBox.vue'
import StatusBadge from '../components/StatusBadge.vue'

const props = defineProps<{ ticket: string }>()
const d = ref<any>(null)
const error = ref<ApiError | null>(null)
const loading = ref(true)
const busy = ref(false)
const reason = ref('')
const evidence = ref('')
const comment = ref('')
const commentVis = ref('Internal')
const pickOwner = ref('')
const candidates = ref<any[]>([])
const pending = ref<any>(null) // action awaiting reason/evidence/owner
const fileVis = ref('Internal')
const fileInput = ref<HTMLInputElement | null>(null)

async function load() {
  loading.value = true
  error.value = null
  try { d.value = await call('tickets.get', { ticket: props.ticket }) } catch (e) { error.value = e as ApiError } finally { loading.value = false }
}
onMounted(load)

async function run(fn: () => Promise<any>) {
  busy.value = true
  error.value = null
  try { await fn(); pending.value = null; reason.value = evidence.value = pickOwner.value = ''; await load() }
  catch (e) { error.value = e as ApiError } finally { busy.value = false }
}
async function choose(a: any) {
  if (a.requires_reason || a.requires_evidence || a.needs_owner) {
    pending.value = a
    if (a.needs_owner) {
      try { candidates.value = await call('tickets.candidates', { ticket: props.ticket }) } catch (e) { error.value = e as ApiError }
    }
    return
  }
  await execute(a)
}
function execute(a: any) {
  const common = { ticket: d.value.name, expected_version: d.value.version, reason: reason.value, request_key: newKey() }
  if (a.needs_owner) return run(() => call('tickets.assign', { ...common, owner: pickOwner.value }, true))
  return run(() => call('tickets.transition', { ...common, action: a.action_key, evidence: evidence.value }, true))
}
const sendComment = () => run(async () => { await call('tickets.add_comment', { ticket: d.value.name, body: comment.value, visibility: commentVis.value, request_key: newKey() }, true); comment.value = '' })
const sendFile = () => run(async () => {
  const f = fileInput.value?.files?.[0]
  if (!f) throw new ApiError('validation', 'Choose a file first.')
  await upload('tickets.upload_attachment', f, { ticket: d.value.name, visibility: fileVis.value })
  if (fileInput.value) fileInput.value.value = ''
})
const mins = (m: number | null) => (m === null || m === undefined ? '—' : m < 60 ? m + ' min' : (m / 60).toFixed(1) + ' h')
const secs = (s: number | null) => (s === null || s === undefined ? 'not measured' : s < 3600 ? Math.round(s / 60) + ' min' : (s / 3600).toFixed(1) + ' h')
const fmt = (x?: string) => (x ? x.slice(0, 16).replace('T', ' ') : '—')
</script>

<template>
  <p v-if="loading && !d" role="status">Loading…</p>
  <ErrorBox v-if="error" :error="error" @retry="load" />
  <div v-if="d">
    <h2>{{ d.name }} — {{ d.subject }}</h2>
    <div class="row">
      <StatusBadge :group="d.state_group" :label="d.state_label" /><span>Priority {{ d.priority }}</span>
      <span class="muted">Requester {{ d.requester_name }} · Owner {{ d.owner_name || 'Unassigned' }} · Due {{ fmt(d.current_due_at) }}</span>
      <span v-if="d.original_due_at && d.original_due_at !== d.current_due_at" class="muted">(originally {{ fmt(d.original_due_at) }})</span>
    </div>

    <section class="card" aria-label="Actions">
      <div class="row">
        <button v-for="a in d.actions" :key="a.action_key + a.to_state" :disabled="busy" @click="choose(a)">{{ a.label }}</button>
        <span v-if="!d.actions.length" class="muted">No actions available to you in this state.</span>
      </div>
      <form v-if="pending" style="margin-top:8px" @submit.prevent="execute(pending)">
        <strong>{{ pending.label }}</strong>
        <div v-if="pending.needs_owner"><label for="own">Assign to</label>
          <select id="own" v-model="pickOwner" required><option value="" disabled>Select…</option><option v-for="c in candidates" :key="c.name" :value="c.name">{{ c.full_name }}</option></select></div>
        <div v-if="pending.requires_evidence"><label for="ev">Evidence / resolution note</label><textarea id="ev" v-model="evidence" rows="3" required style="width:100%" /></div>
        <div><label for="rs">Reason <span v-if="pending.requires_reason">(required)</span></label><input id="rs" v-model="reason" :required="pending.requires_reason" style="width:60%" /></div>
        <div class="row" style="margin-top:8px"><button class="primary" :disabled="busy">Confirm</button><button type="button" @click="pending = null">Cancel</button></div>
      </form>
    </section>

    <section class="card"><h3>Description</h3><div v-html="d.description" /><p v-if="d.acceptance_criteria"><strong>Acceptance criteria:</strong> {{ d.acceptance_criteria }}</p>
      <p v-if="d.resolution_note"><strong>Resolution note:</strong> {{ d.resolution_note }}</p>
      <dl v-if="Object.keys(d.custom_fields).length"><template v-for="f in d.schema" :key="f.field_key"><dt class="muted">{{ f.field_label }}</dt><dd>{{ d.custom_fields[f.field_key] ?? '—' }}</dd></template></dl></section>

    <section class="card"><h3>People &amp; approvals</h3>
      <ul><li v-for="a in d.assignments.filter((x: any) => ['Pending Acceptance', 'Accepted'].includes(x.state))" :key="a.name">{{ a.assignment_role }}: {{ a.person_name }} ({{ a.state }})</li>
        <li v-for="p in d.participants" :key="p.name">{{ p.participant_role }}: {{ p.person_name }}</li></ul>
      <p v-if="d.approvals.length" class="muted">Approvals: <span v-for="a in d.approvals" :key="a.name">{{ a.approver_name }} — {{ a.state }}; </span></p></section>

    <section class="card"><h3>Related tickets</h3>
      <p v-if="!d.relationships.length" class="empty">No related tickets you can see.</p>
      <ul v-else><li v-for="r in d.relationships" :key="r.name"><span>{{ r.direction === 'outgoing' ? r.relation_type : 'is ' + r.relation_type + ' by' }}</span>
        <a :href="'#/tickets/' + r.other.name"> {{ r.other.name }}</a> — {{ r.other.subject }} <span class="muted">({{ r.other.state_group }}<span v-if="r.is_waived">, waived</span>)</span></li></ul></section>

    <section class="card"><h3>Files</h3>
      <p v-if="!d.attachments.length" class="empty">No files attached.</p>
      <table v-else><thead><tr><th>File</th><th>Version</th><th>Visibility</th><th>Uploaded by</th><th>When</th></tr></thead>
        <tbody><tr v-for="a in d.attachments" :key="a.name">
          <td><a :href="'/api/method/tesseract_central.api.tickets.download_attachment?attachment=' + a.name">{{ a.file_name }}</a></td>
          <td>v{{ a.version_no }}<span v-if="!a.is_current" class="muted"> (superseded)</span></td><td><span class="chip">{{ a.visibility }}</span></td>
          <td>{{ a.uploaded_by_name }}</td><td>{{ fmt(a.creation) }}</td></tr></tbody></table>
      <form v-if="d.viewer.can_comment" class="row" style="margin-top:8px" @submit.prevent="sendFile">
        <label class="sr" for="up">File</label><input id="up" ref="fileInput" type="file" required />
        <select v-model="fileVis" aria-label="File visibility"><option>Internal</option><option v-if="d.client_visible">External</option></select>
        <button class="primary" :disabled="busy">Attach</button></form></section>

    <section v-if="d.sla.length" class="card"><h3>SLA</h3>
      <table><thead><tr><th>Clock</th><th>Segment</th><th>State</th><th>Target</th><th>Due</th></tr></thead>
        <tbody><tr v-for="s in d.sla" :key="s.metric + s.lifecycle_segment"><td>{{ s.metric }}</td><td>{{ s.lifecycle_segment }}</td>
          <td><span class="chip" :class="s.state === 'Breached' ? 'tone-alert' : s.state === 'Met' ? 'tone-done' : s.state === 'Running' ? 'tone-active' : ''"><span class="dot" aria-hidden="true" />{{ s.state }}</span>
            <span v-if="s.pause_reason" class="muted"> — {{ s.pause_reason }}</span></td>
          <td>{{ mins(s.target_minutes) }} (business time)</td><td>{{ s.state === 'Paused' ? 'paused' : fmt(s.due_at) }}</td></tr></tbody></table></section>

    <section class="card"><h3>Service measures</h3>
      <p class="muted">{{ d.metrics.definition }}</p>
      <table><thead><tr><th>Segment</th><th>Acceptance</th><th>First response</th><th>Cycle</th><th>Blocked</th><th>Rework</th></tr></thead>
        <tbody><tr v-for="m in d.metrics.segments" :key="m.segment"><td>{{ m.segment }}</td><td>{{ secs(m.acceptance_latency_s) }}</td><td>{{ secs(m.first_response_s) }}</td><td>{{ secs(m.cycle_time_s) }}</td><td>{{ secs(m.blocked_s) }}</td><td>{{ m.rework_count }}</td></tr></tbody></table></section>

    <section class="card"><h3>Comments</h3>
      <p v-if="!d.comments.length" class="empty">No comments yet.</p>
      <div v-for="c in d.comments" :key="c.name" style="margin-bottom:8px"><strong>{{ c.author_name }}</strong> <span class="chip">{{ c.visibility }}</span> <span class="muted">{{ fmt(c.creation) }}</span><div v-html="c.body" /></div>
      <form v-if="d.viewer.can_comment" @submit.prevent="sendComment">
        <label for="cm">Add a comment</label><textarea id="cm" v-model="comment" rows="3" required style="width:100%" />
        <div class="row"><select v-model="commentVis" aria-label="Comment visibility"><option>Internal</option><option v-if="d.client_visible">External</option></select><button class="primary" :disabled="busy">Post</button></div>
      </form>
      <p v-else class="muted">You can view this ticket but are not a participant, so you cannot comment.</p></section>

    <section class="card"><h3>Activity (audit timeline)</h3>
      <ol><li v-for="e in d.events" :key="e.sequence">#{{ e.sequence }} {{ fmt(e.occurred_at) }} — <strong>{{ e.event_type.replace(/_/g, ' ') }}</strong>
        <span v-if="e.to_status && e.to_status !== e.from_status"> {{ e.from_status || '' }} → {{ e.to_status }}</span> by {{ e.actor_name || 'system' }}
        <span v-if="e.reason" class="muted"> — “{{ e.reason }}”</span></li></ol></section>
  </div>
</template>
