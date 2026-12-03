<template>
  <section class="page">
    <header class="page-head">
      <div>
        <h2>运营概览</h2>
        <p class="page-desc">汇总各业务模块的关键指标，先看总量再看异常。</p>
      </div>
    </header>
    <RouterLink class="continuation-banner" to="/continuation" data-testid="overview-continuation-entry">
      <span class="cb-title">复核续办联（S11 专项）</span>
      <span class="cb-text">证据更新后的改类续办：提交改类意见并查决定是否生效、纠错凭据一决定一份、异地领取与离线回交、断线恢复后核对签收、唯一确认采用；状态明确显示「有效 / 待重新核对 / 已办结」。</span>
      <span class="cb-go">打开续办联 →</span>
    </RouterLink>
    <p v-if="state === 'error'" role="alert">概览暂时无法读取。 <button class="btn" @click="reload">重试</button></p>
    <p v-else-if="state === 'loading'" role="status">正在读取概览…</p>
    <div v-if="state === 'ready'" class="stat-row">
      <article v-for="card in cards" :key="card.label" class="stat-card">
        <span class="stat-label">{{ card.label }}</span>
        <strong class="stat-value">{{ card.value }}</strong>
      </article>
    </div>
    <div v-if="state === 'ready'" class="table-scroll"><table class="data-table">
      <thead>
        <tr><th>业务模块</th><th>记录总数</th><th>待处理</th><th>异常量</th></tr>
      </thead>
      <tbody>
        <tr v-for="row in moduleRows" :key="row.name">
          <td>{{ row.name }}</td>
          <td>{{ row.created }}</td>
          <td>{{ row.pending }}</td>
          <td>{{ row.abnormal }}</td>
        </tr>
      </tbody>
    </table></div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { fetchJson } from '@/api/client'

type Overview = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

const cards = ref<Overview['cards']>([])
const moduleRows = ref<Overview['modules']>([])

const state = ref<'loading' | 'ready' | 'error'>('loading')
async function reload() {
  state.value = 'loading'
  try {
    const payload = await fetchJson<Overview>('/api/overview')
    cards.value = payload.cards
    moduleRows.value = payload.modules
    state.value = 'ready'
  } catch {
    state.value = 'error'
  }
}
onMounted(reload)
</script>

<style scoped>
.continuation-banner {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin: 0 0 16px;
  padding: 14px 18px;
  background: linear-gradient(90deg, #eaf3ee, #f7faf8);
  border: 1px solid #b9cfc2;
  border-left: 4px solid #175849;
  border-radius: 10px;
  text-decoration: none;
  color: #192e27;
}
.continuation-banner:hover { box-shadow: 0 6px 18px rgb(23 60 50 / 12%); }
.cb-title { font-weight: 800; font-size: 15px; color: #173c32; white-space: nowrap; }
.cb-text { flex: 1; min-width: 260px; font-size: 12.5px; line-height: 1.7; color: #475569; }
.cb-go { font-size: 13px; font-weight: 700; color: #175849; white-space: nowrap; }
</style>
