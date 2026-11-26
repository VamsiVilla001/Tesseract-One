<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { call, ApiError } from '../api'
import ErrorBox from '../components/ErrorBox.vue'

const meta = ref<any>(null)
const error = ref<ApiError | null>(null)
onMounted(async () => { try { meta.value = await call('tickets.meta') } catch (e) { error.value = e as ApiError } })
</script>
<template>
  <h2>Configuration</h2>
  <p class="muted">Ticket types and workflows are versioned data. Editing is done in the Desk by users with the Ticket Configurator role; published versions are immutable.</p>
  <ErrorBox v-if="error" :error="error" />
  <table v-if="meta">
    <thead><tr><th>Type</th><th>Schema version</th><th>Default visibility</th><th>Fields</th></tr></thead>
    <tbody>
      <tr v-for="t in meta.types" :key="t.name">
        <td>{{ t.type_label }}</td><td>{{ t.current_version }}</td><td>{{ t.default_visibility }}</td>
        <td>{{ t.fields.map((f: any) => f.field_label).join(', ') || '—' }}</td>
      </tr>
    </tbody>
  </table>
  <p class="muted">Disabled placeholders (HR, finance) are not shown because they are not active.</p>
</template>
