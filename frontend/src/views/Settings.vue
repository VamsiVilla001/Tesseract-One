<script setup lang="ts">
// Operational configuration (TC Settings / TC Priority). Every save is a real, audited server call.
import { computed, onMounted, reactive, ref } from 'vue'
import { call, ApiError } from '../api'
import ErrorBox from '../components/ErrorBox.vue'

const data = ref<any>(null)
const form = reactive<Record<string, any>>({})
const rateLimits = ref<any[]>([])
const profile = ref('')
const error = ref<ApiError | null>(null)
const notice = ref('')
const loading = ref(true)
const busy = ref(false)
const tab = ref('files')
const newPriority = reactive({ priority_name: '', rank: 50 })

const sections: Record<string, { title: string; fields: string[] }> = {
  files: { title: 'Attachments', fields: ['allowed_extensions', 'max_attachment_mb'] },
  lists: { title: 'Lists and exports', fields: ['count_cap', 'default_page_size', 'max_page_size', 'export_max_rows'] },
  inputs: { title: 'Input limits', fields: ['max_description_chars', 'max_body_chars', 'max_reason_chars', 'max_field_text_chars', 'max_custom_json_kb'] },
  retention: { title: 'Retention', fields: ['idempotency_retention_days', 'outbox_delivered_days', 'outbox_dead_days', 'retention_batch'] },
  jobs: { title: 'Background jobs', fields: ['outbox_max_attempts', 'outbox_batch', 'sweep_batch'] },
  rates: { title: 'Rate limits', fields: ['default_rate_limit', 'default_rate_window_seconds'] },
  imports: { title: 'Workbook import', fields: ['import_max_rows', 'import_max_mb'] },
  priorities: { title: 'Priorities', fields: [] },
}
const label = (k: string) => data.value?.labels[k] || k
const help = (k: string) => data.value?.help[k] || ''
const isDefault = (k: string) => String(form[k] ?? '') === String(data.value?.baseline[k] ?? '')
const dirty = computed(() => {
  if (!data.value) return []
  const s = data.value.settings
  const out: string[] = []
  for (const k of Object.keys(form)) if (String(form[k] ?? '') !== String(s[k] ?? '')) out.push(k)
  if (JSON.stringify(rateLimits.value) !== JSON.stringify(s.rate_limits)) out.push('rate_limits')
  if (profile.value !== (s.import_profile_json || '')) out.push('import_profile_json')
  return out
})

function hydrate(d: any) {
  data.value = d
  for (const sec of Object.values(sections)) for (const f of sec.fields) form[f] = d.settings[f]
  rateLimits.value = JSON.parse(JSON.stringify(d.settings.rate_limits))
  profile.value = d.settings.import_profile_json || ''
}
async function load() {
  loading.value = true
  error.value = null
  try { hydrate(await call('settings.get')) } catch (e) { error.value = e as ApiError } finally { loading.value = false }
}
onMounted(load)

async function run(fn: () => Promise<any>, ok: string) {
  busy.value = true
  error.value = null
  notice.value = ''
  try { await fn(); await load(); notice.value = ok } catch (e) { error.value = e as ApiError } finally { busy.value = false }
}
const save = () => {
  const values: Record<string, any> = {}
  for (const k of dirty.value) values[k] = k === 'rate_limits' ? rateLimits.value : k === 'import_profile_json' ? profile.value : form[k]
  return run(() => call('settings.update', { values, expected_modified: data.value.modified }, true), 'Saved. The change is audited and already in effect.')
}
const resetKeys = (keys: string[]) => run(() => call('settings.reset', { keys, expected_modified: data.value.modified }, true), 'Restored to the shipped default.')
const savePriority = (p: any) => run(() => call('settings.save_priority', { priority_name: p.priority_name, rank: p.rank, is_active: p.is_active ? 1 : 0, is_default: p.is_default ? 1 : 0, name: p.name }, true), 'Priority saved.')
const addPriority = () => run(async () => { await call('settings.save_priority', { priority_name: newPriority.priority_name, rank: newPriority.rank }, true); newPriority.priority_name = '' }, 'Priority added.')
const addBucket = () => rateLimits.value.push({ bucket: '', max_requests: 60, window_seconds: 60 })
</script>

<template>
  <h2>Settings</h2>
  <p class="muted">Operational limits and lists. Changes take effect immediately and are written to the audit trail. Executable, HTML and SVG uploads can never be allowed.</p>
  <ErrorBox v-if="error" :error="error" @retry="load" />
  <p v-if="notice" role="status" class="chip tone-done"><span class="dot" aria-hidden="true" />{{ notice }}</p>
  <p v-if="loading && !data" role="status">Loading…</p>

  <div v-if="data" class="settings">
    <div class="tabs" role="tablist" aria-label="Settings sections">
      <button v-for="(s, k) in sections" :key="k" role="tab" :aria-selected="tab === k" :class="{ on: tab === k }" @click="tab = String(k)">{{ s.title }}</button>
    </div>

    <form v-if="tab !== 'priorities'" class="card" @submit.prevent="save">
      <h3>{{ sections[tab].title }}</h3>
      <div v-for="f in sections[tab].fields" :key="f" class="field">
        <label :for="'s_' + f">{{ label(f) }}</label>
        <textarea v-if="f === 'allowed_extensions'" :id="'s_' + f" v-model="form[f]" rows="2" style="width:100%" />
        <input v-else :id="'s_' + f" v-model="form[f]" type="number" min="0" />
        <div class="muted">{{ help(f) }}<span v-if="!isDefault(f)"> · default: {{ data.baseline[f] }}</span>
          <button v-if="!isDefault(f)" type="button" class="link" @click="resetKeys([f])">Reset</button></div>
      </div>

      <template v-if="tab === 'rates'">
        <h3 style="margin-top:16px">Per-area limits</h3>
        <table><thead><tr><th>Area (bucket)</th><th>Requests</th><th>Window (s)</th><th /></tr></thead>
          <tbody><tr v-for="(r, i) in rateLimits" :key="i">
            <td><input :aria-label="'Bucket ' + (i + 1)" v-model="r.bucket" /></td>
            <td><input :aria-label="'Requests for ' + r.bucket" v-model.number="r.max_requests" type="number" min="1" /></td>
            <td><input :aria-label="'Window for ' + r.bucket" v-model.number="r.window_seconds" type="number" min="1" /></td>
            <td><button type="button" @click="rateLimits.splice(i, 1)">Remove</button></td></tr></tbody></table>
        <div class="row" style="margin-top:8px"><button type="button" @click="addBucket">Add area</button>
          <button type="button" @click="resetKeys(['rate_limits'])">Reset all to default</button></div>
      </template>

      <template v-if="tab === 'imports'">
        <label for="s_profile">Import profile (JSON)</label>
        <textarea id="s_profile" v-model="profile" rows="14" style="width:100%;font-family:monospace" />
        <div class="muted">Sheet names, which columns hold names and handles, how match statuses map, and which cell values mean "yes".
          <button type="button" class="link" @click="resetKeys(['import_profile_json'])">Reset to default</button></div>
      </template>

      <div class="row" style="margin-top:16px">
        <button class="primary" :disabled="busy || !dirty.length">{{ busy ? 'Saving…' : 'Save changes' }}</button>
        <button type="button" :disabled="busy || !dirty.length" @click="load">Discard</button>
        <span v-if="dirty.length" class="muted">{{ dirty.length }} unsaved change{{ dirty.length > 1 ? 's' : '' }} (all sections)</span>
      </div>
    </form>

    <section v-else class="card">
      <h3>Priorities</h3>
      <p class="muted">Higher rank = more urgent. A priority's name is permanent because tickets refer to it: deactivate instead of deleting. Exactly one active priority is the default.</p>
      <table><thead><tr><th>Name</th><th>Rank</th><th>Active</th><th>Default</th><th /></tr></thead>
        <tbody><tr v-for="p in data.priorities" :key="p.name">
          <td>{{ p.priority_name }}</td>
          <td><input :aria-label="'Rank of ' + p.priority_name" v-model.number="p.rank" type="number" /></td>
          <td><input :aria-label="'Active: ' + p.priority_name" v-model="p.is_active" type="checkbox" :true-value="1" :false-value="0" /></td>
          <td><input :aria-label="'Default: ' + p.priority_name" v-model="p.is_default" type="checkbox" :true-value="1" :false-value="0" /></td>
          <td><button :disabled="busy" @click="savePriority(p)">Save</button></td></tr></tbody></table>
      <form class="row" style="margin-top:12px" @submit.prevent="addPriority">
        <label class="sr" for="np">New priority name</label><input id="np" v-model="newPriority.priority_name" placeholder="New priority name" required />
        <label class="sr" for="nr">Rank</label><input id="nr" v-model.number="newPriority.rank" type="number" />
        <button class="primary" :disabled="busy">Add priority</button></form>
    </section>
  </div>
</template>

<style scoped>
.tabs { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 16px }
.tabs button { border-radius: 0 }
.tabs button.on { border-color: var(--accent); color: var(--fg-1); box-shadow: var(--glow-violet-sm) }
button.link { border: 0; background: none; padding: 0 6px; color: var(--accent-text); text-decoration: underline; font-weight: 500 }
input[type=number] { width: 140px }
td input:not([type=number]):not([type=checkbox]) { width: 100% }
</style>
