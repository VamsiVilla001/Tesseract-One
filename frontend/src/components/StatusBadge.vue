<script setup lang="ts">
// Design system Chip (6:5). Status is always conveyed as text; the dot only reinforces it.
import { computed } from 'vue'
const props = defineProps<{ group: string; label?: string }>()
const tones: Record<string, string> = {
  Assigned: 'active', 'In Progress': 'active', Review: 'active', Resolved: 'done', Closed: 'done', Blocked: 'alert', Rejected: 'alert',
}
const tone = computed(() => tones[props.group] || 'neutral')
</script>
<template><span class="chip" :class="'tone-' + tone"><span class="dot" aria-hidden="true" />{{ label || group }}</span></template>
