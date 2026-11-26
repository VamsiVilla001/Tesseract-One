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
import mark from './assets/brand-t/logomark-primary.svg'
import wordWhite from './assets/brand-t/wordmark-white.svg'
import wordBlack from './assets/brand-t/wordmark-black.svg'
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
      <img class="lm-mark" :src="mark" alt="" />
      <img class="lm-word lm-on-dark" :src="wordWhite" alt="" />
      <img class="lm-word lm-on-light" :src="wordBlack" alt="" />
      <span class="wordmark">Tesseract</span>
    </a>
    <nav class="nav-links" aria-label="Primary">
      <template v-if="clientOnly"><a href="#/portal" aria-current="page">Your requests</a></template>
      <a v-for="[k, label] in nav" v-else :key="k" :href="'#/' + k" :aria-current="section === k ? 'page' : undefined">{{ label }}</a>
    </nav>
    <div class="header-right">
      <a v-if="ctx?.is_org_admin || ctx?.is_configurator" class="navlink" href="/app">Desk</a>
      <button class="icon" :aria-pressed="theme === 'light'" :aria-label="'Switch to ' + (theme === 'dark' ? 'light' : 'dark') + ' mode'" :title="'Switch to ' + (theme === 'dark' ? 'light' : 'dark') + ' mode'" @click="toggleTheme">
        <svg v-if="theme === 'dark'" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>
        <svg v-else viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>
      </button>
      <button class="navlink" @click="signOut">Sign out</button>
    </div>
  </header>
  <main>
    <div class="subbar">
      <nav class="breadcrumb" aria-label="Breadcrumb">
        <span>Central</span><span aria-hidden="true">/</span>
        <span :class="{ current: !parts[1] }">{{ section.replace('-', ' ') }}</span>
        <template v-if="parts[1]"><span aria-hidden="true">/</span><span class="current">{{ parts[1] }}</span></template>
      </nav>
      <div class="row" v-if="ctx?.internal">
        <label class="sr" for="org">Organisation</label>
        <select id="org" :value="ctx.active_organisation || ''" @change="switchOrg">
          <option value="">All my organisations</option>
          <option v-for="o in ctx.organisations" :key="o.name" :value="o.name">{{ o.org_name }}</option>
        </select>
        <a class="btn primary" href="#/tickets/new">New ticket</a>
        <span class="muted">{{ ctx?.full_name }}</span>
      </div>
      <span v-else class="muted">{{ ctx?.full_name }}</span>
    </div>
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
