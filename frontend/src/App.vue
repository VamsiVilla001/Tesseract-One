<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import { call, ApiError } from './api'
import MyWork from './views/MyWork.vue'
import TicketList from './views/TicketList.vue'
import TicketCreate from './views/TicketCreate.vue'
import TicketDetail from './views/TicketDetail.vue'
import Queue from './views/Queue.vue'
import Approvals from './views/Approvals.vue'
import Board from './views/Board.vue'
import Config from './views/Config.vue'
import Portal from './views/Portal.vue'
import Settings from './views/Settings.vue'
import ErrorBox from './components/ErrorBox.vue'
import mark from './assets/tesseract-mark.svg'
import { theme, toggleTheme } from './theme'

const route = ref(location.hash.slice(1) || '/')
const onHash = () => (route.value = location.hash.slice(1) || '/')
const ctx = ref<any>(null)
const loading = ref(true)
const error = ref<ApiError | null>(null)
const bump = ref(0) // forces views to refetch after an organisation switch

async function load() {
  loading.value = true
  error.value = null
  try { ctx.value = await call('organisation.my_context') } catch (e) { error.value = e as ApiError } finally { loading.value = false }
}
async function switchOrg(ev: Event) {
  const v = (ev.target as HTMLSelectElement).value
  try {
    await call('organisation.switch_organisation', { organisation: v || undefined }, true)
    await load()
    bump.value++
  } catch (e) { error.value = e as ApiError }
}
async function signOut() {
  try { await fetch('/api/method/logout', { credentials: 'same-origin' }) } finally { window.location.href = '/tc-login' }
}
onMounted(() => { window.addEventListener('hashchange', onHash); load() })
onBeforeUnmount(() => window.removeEventListener('hashchange', onHash))

const parts = computed(() => route.value.split('/').filter(Boolean))
const clientOnly = computed(() => !!ctx.value?.is_client && !ctx.value?.internal)
const section = computed(() => parts.value[0] || (clientOnly.value ? 'portal' : 'my-work'))
const baseNav = [['my-work', 'My Work'], ['tickets', 'Tickets'], ['board', 'Board'], ['queue', 'Queue'], ['approvals', 'Approvals'], ['config', 'Configuration']]
const nav = computed(() => (ctx.value?.is_org_admin || ctx.value?.is_configurator ? [...baseNav, ['settings', 'Settings']] : baseNav))
</script>

<template>
  <header class="top">
    <a class="lockup" href="#/my-work" aria-label="Tesseract Central home">
      <img :src="mark" alt="" width="50" height="28" />
      <span class="wordmark">TESSERACT</span>
    </a>
    <nav class="nav-links" aria-label="Primary">
      <template v-if="clientOnly"><a href="#/portal" aria-current="page">Your requests</a></template>
      <a v-for="[k, label] in nav" v-else :key="k" :href="'#/' + k" :aria-current="section === k ? 'page' : undefined">{{ label }}</a>
    </nav>
    <div class="header-right">
      <template v-if="ctx?.internal">
        <label class="sr" for="org">Organisation</label>
        <select id="org" :value="ctx.active_organisation || ''" @change="switchOrg">
          <option value="">All my organisations</option>
          <option v-for="o in ctx.organisations" :key="o.name" :value="o.name">{{ o.org_name }}</option>
        </select>
        <a class="btn primary" href="#/tickets/new">New ticket</a>
      </template>
      <span class="muted">{{ ctx?.full_name }}</span>
      <a v-if="ctx?.is_org_admin || ctx?.is_configurator" class="btn" href="/app">Desk</a>
      <button :aria-pressed="theme === 'light'" :title="'Switch to ' + (theme === 'dark' ? 'light' : 'dark') + ' mode'" @click="toggleTheme">
        {{ theme === 'dark' ? 'Light mode' : 'Dark mode' }}
      </button>
      <button @click="signOut">Sign out</button>
    </div>
  </header>
  <main>
    <nav class="breadcrumb" aria-label="Breadcrumb">
      <span>Central</span><span aria-hidden="true">/</span>
      <span :class="{ current: !parts[1] }">{{ section.replace('-', ' ') }}</span>
      <template v-if="parts[1]"><span aria-hidden="true">/</span><span class="current">{{ parts[1] }}</span></template>
    </nav>
    <p v-if="loading" role="status">Loading…</p>
    <ErrorBox v-else-if="error" :error="error" @retry="load" />
    <Portal v-else-if="clientOnly" :parts="['portal', ...(parts[0] === 'portal' ? parts.slice(1) : [])]" />
    <div v-else-if="!ctx?.internal" class="card">
      <h2>No access yet</h2>
      <p>{{ ctx?.message || 'Your account is not linked to an active, verified membership. Contact an administrator.' }}</p>
    </div>
    <template v-else>
      <MyWork v-if="section === 'my-work'" :key="'w' + bump" />
      <TicketCreate v-else-if="section === 'tickets' && parts[1] === 'new'" />
      <TicketDetail v-else-if="section === 'tickets' && parts[1]" :key="parts[1]" :ticket="parts[1]" />
      <TicketList v-else-if="section === 'tickets'" :key="'l' + bump" />
      <Board v-else-if="section === 'board'" :key="'b' + bump" />
      <Queue v-else-if="section === 'queue'" :key="'q' + bump" />
      <Approvals v-else-if="section === 'approvals'" :key="'a' + bump" />
      <Config v-else-if="section === 'config'" />
      <Settings v-else-if="section === 'settings' && (ctx.is_org_admin || ctx.is_configurator)" />
      <p v-else class="empty">Page not found.</p>
    </template>
  </main>
</template>
