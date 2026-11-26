<script setup lang="ts">
import StatusBadge from './StatusBadge.vue'
defineProps<{ rows: any[]; empty?: string }>()
const fmt = (d?: string) => (d ? d.slice(0, 16).replace('T', ' ') : '—')
</script>
<template>
  <p v-if="!rows.length" class="empty">{{ empty || 'No tickets to show.' }}</p>
  <table v-else>
    <thead><tr><th>Ticket</th><th>Subject</th><th>Status</th><th>Priority</th><th>Owner</th><th>Due</th></tr></thead>
    <tbody>
      <tr v-for="r in rows" :key="r.name">
        <td><a :href="'#/tickets/' + r.name">{{ r.name }}</a></td>
        <td>{{ r.subject }}<div class="muted">{{ r.type_label }}<span v-if="r.queue_label"> · {{ r.queue_label }}</span></div></td>
        <td><StatusBadge :group="r.state_group" /></td>
        <td>{{ r.priority }}</td>
        <td>{{ r.owner_name || 'Unassigned' }}</td>
        <td>{{ fmt(r.current_due_at) }}</td>
      </tr>
    </tbody>
  </table>
</template>
