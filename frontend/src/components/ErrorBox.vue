<script setup lang="ts">
import type { ApiError } from '../api'
defineProps<{ error: ApiError | Error }>()
defineEmits<{ (e: 'retry'): void }>()
</script>
<template>
  <div class="err" role="alert">
    <strong>{{ (error as any).code === 'conflict' ? 'This ticket changed' : (error as any).code === 'forbidden' ? 'Not permitted' : 'Something went wrong' }}:</strong>
    {{ error.message }}
    <button style="margin-left:8px" @click="$emit('retry')">Retry / reload</button>
  </div>
</template>
