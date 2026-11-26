<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { call, ApiError, newKey } from '../api'
import ErrorBox from '../components/ErrorBox.vue'

const meta = ref<any>(null)
const error = ref<ApiError | null>(null)
const saving = ref(false)
const requestKey = newKey() // same key on retry => exactly one ticket
const form = reactive<any>({
  ticket_type: '', subject: '', description: '', responsible_org: '', responsible_unit_scope: '', project: '',
  priority: '', visibility: '', current_due_at: '', acceptance_criteria: '', custom: {} as Record<string, string>,
})

onMounted(async () => {
  try { meta.value = await call('tickets.meta') } catch (e) { error.value = e as ApiError }
})
const type = computed(() => meta.value?.types.find((t: any) => t.name === form.ticket_type))
const queues = computed(() => (meta.value?.queues || []).filter((q: any) => !form.responsible_org || q.organisation === form.responsible_org))
const visibilityChoices = computed(() => {
  const order: string[] = meta.value?.visibilities || []
  const min = order.indexOf(type.value?.default_visibility || 'Unit')
  return order.slice(Math.max(0, min)) // may narrow, never widen
})
function pickType() {
  form.priority = type.value?.default_priority || 'Medium'
  form.visibility = type.value?.default_visibility || 'Unit'
  form.custom = {}
}

async function submit() {
  saving.value = true
  error.value = null
  try {
    const r = await call('tickets.create', {
      data: {
        ticket_type: form.ticket_type, subject: form.subject, description: form.description,
        responsible_org: form.responsible_org || undefined, responsible_unit_scope: form.responsible_unit_scope || undefined,
        project: form.project || undefined, priority: form.priority, visibility: form.visibility,
        current_due_at: form.current_due_at ? form.current_due_at.replace('T', ' ') + ':00' : undefined,
        acceptance_criteria: form.acceptance_criteria || undefined, custom_fields: form.custom,
      },
      request_key: requestKey,
    }, true)
    location.hash = '#/tickets/' + r.ticket
  } catch (e) { error.value = e as ApiError } finally { saving.value = false }
}
</script>
<template>
  <h2>New ticket</h2>
  <ErrorBox v-if="error" :error="error" @retry="submit" />
  <p v-if="!meta && !error" role="status">Loading…</p>
  <form v-else-if="meta" class="card" @submit.prevent="submit">
    <label for="t">Type</label>
    <select id="t" v-model="form.ticket_type" required @change="pickType">
      <option value="" disabled>Select a type…</option><option v-for="t in meta.types" :key="t.name" :value="t.name">{{ t.type_label }}</option>
    </select>
    <template v-if="type">
      <label for="s">Subject</label><input id="s" v-model="form.subject" required maxlength="240" style="width:100%" />
      <label for="d">Description</label><textarea id="d" v-model="form.description" rows="5" style="width:100%" />
      <div class="row">
        <div class="field"><label for="o">Responsible organisation</label>
          <select id="o" v-model="form.responsible_org" required @change="form.responsible_unit_scope = ''">
            <option value="" disabled>Select…</option><option v-for="o in meta.organisations" :key="o.name" :value="o.name">{{ o.org_name }}</option>
          </select></div>
        <div class="field"><label for="q">Department / team queue</label>
          <select id="q" v-model="form.responsible_unit_scope"><option value="">Unrouted (triage)</option><option v-for="q in queues" :key="q.name" :value="q.name">{{ q.unit_label }}</option></select></div>
        <div class="field"><label for="p">Project</label>
          <select id="p" v-model="form.project"><option value="">None</option><option v-for="p in meta.projects" :key="p.name" :value="p.name">{{ p.project_name }}</option></select></div>
      </div>
      <div class="row">
        <div class="field"><label for="pr">Priority</label><select id="pr" v-model="form.priority"><option v-for="p in meta.priorities" :key="p">{{ p }}</option></select></div>
        <div class="field"><label for="v">Visibility</label><select id="v" v-model="form.visibility"><option v-for="v in visibilityChoices" :key="v">{{ v }}</option></select></div>
        <div class="field"><label for="due">Deadline</label><input id="due" v-model="form.current_due_at" type="datetime-local" /></div>
      </div>
      <label for="ac">Acceptance criteria <span v-if="type.requires_acceptance_criteria">(required)</span></label>
      <textarea id="ac" v-model="form.acceptance_criteria" rows="3" style="width:100%" :required="!!type.requires_acceptance_criteria" />
      <fieldset v-if="type.fields.length" style="margin-top:8px"><legend>{{ type.type_label }} details</legend>
        <div v-for="f in type.fields" :key="f.field_key" class="field">
          <label :for="'f_' + f.field_key">{{ f.field_label }}<span v-if="f.is_required"> (required)</span></label>
          <select v-if="f.field_type === 'Choice'" :id="'f_' + f.field_key" v-model="form.custom[f.field_key]" :required="!!f.is_required">
            <option value="">—</option><option v-for="c in (f.choices || '').split('\n')" :key="c">{{ c }}</option></select>
          <input v-else :id="'f_' + f.field_key" v-model="form.custom[f.field_key]" :required="!!f.is_required"
            :type="f.field_type === 'Number' ? 'number' : f.field_type === 'Date' ? 'date' : 'text'" />
        </div>
      </fieldset>
      <div class="row" style="margin-top:12px"><button class="primary" :disabled="saving">{{ saving ? 'Submitting…' : 'Submit ticket' }}</button><a href="#/tickets">Cancel</a></div>
    </template>
  </form>
</template>
