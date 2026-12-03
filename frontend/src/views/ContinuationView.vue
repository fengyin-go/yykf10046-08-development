<template>
  <section class="cont-page" data-testid="continuation-page">
    <header class="cont-head">
      <div>
        <h2>复核续办联</h2>
        <p class="cont-desc">
          人工复核在预测证据更新后接着办理的入口：专员提交改类意见后可查决定是否生效、
          纠错反馈还需办理哪一步；证据快照、纠错凭据、异地领取、断线恢复、签收与唯一确认全程留痕。
        </p>
      </div>
      <div class="head-actions">
        <button class="btn primary" data-testid="open-submit" type="button" @click="openSubmit">
          提交改类意见（按原单）
        </button>
        <button class="btn" data-testid="reset-scenario" type="button" @click="onReset">重置演示场景</button>
      </div>
    </header>

    <div class="link-bar" data-testid="link-bar">
      <div
        v-for="(link, key) in overview?.links ?? {}"
        :key="key"
        class="link-chip"
        :class="{ offline: !link.online }"
        :data-testid="`link-${key}`"
      >
        <span class="dot" :class="{ on: link.online }"></span>
        <span class="link-label">{{ link.label }}</span>
        <span class="link-state">{{ link.online ? '在线' : '断线' }}</span>
        <button
          class="link-toggle"
          type="button"
          :data-testid="`link-toggle-${key}`"
          @click="toggleLink(String(key), !link.online)"
        >
          {{ link.online ? '模拟断线' : '恢复联网' }}
        </button>
      </div>
    </div>

    <p v-if="pageMessage" class="page-message" :class="pageMessage.ok ? 'ok' : 'err'" data-testid="page-message">
      {{ pageMessage.text }}
    </p>

    <div class="stat-row">
      <article class="stat-card" data-testid="stat-slips">
        <span class="stat-label">续办联总数</span><strong class="stat-value">{{ stats.slips }}</strong>
      </article>
      <article class="stat-card" data-testid="stat-valid">
        <span class="stat-label">有效</span><strong class="stat-value green">{{ stats.valid }}</strong>
      </article>
      <article class="stat-card" data-testid="stat-recheck">
        <span class="stat-label">待重新核对</span><strong class="stat-value amber">{{ stats.recheck }}</strong>
      </article>
      <article class="stat-card" data-testid="stat-done">
        <span class="stat-label">已办结</span><strong class="stat-value blue">{{ stats.done }}</strong>
      </article>
      <article class="stat-card" data-testid="stat-unclaimed">
        <span class="stat-label">从未领取</span><strong class="stat-value">{{ stats.unclaimed }}</strong>
      </article>
      <article class="stat-card" data-testid="stat-claimed">
        <span class="stat-label">已领取/签收</span><strong class="stat-value">{{ stats.claimed }}</strong>
      </article>
      <article class="stat-card" data-testid="stat-credential">
        <span class="stat-label">有效纠错凭据</span><strong class="stat-value">{{ stats.credentials_valid }}</strong>
      </article>
    </div>

    <form class="filter-bar" @submit.prevent="applyKeyword">
      <input
        v-model="keyword"
        class="keyword-input"
        data-testid="keyword-input"
        placeholder="检索联号 / 案件号 / 类别 / 凭据号"
      />
      <button class="btn primary" data-testid="query" type="submit">查询</button>
      <div class="view-tabs" role="tablist" aria-label="领取与状态视图">
        <button
          v-for="v in views"
          :key="v.key"
          class="view-tab"
          :class="{ active: view === v.key }"
          :data-testid="`view-${v.key}`"
          type="button"
          @click="switchView(v.key)"
        >
          {{ v.label }}<em>{{ viewCounts[v.key] ?? 0 }}</em>
        </button>
      </div>
      <div class="lookup">
        <input v-model="lookupRef" data-testid="lookup-input" placeholder="输入联号 / 决定号 / 案件号查询" />
        <button class="btn" data-testid="lookup-btn" type="button" @click="lookup">查询续办联</button>
      </div>
    </form>

    <section class="todo-panel" data-testid="todo-panel">
      <h3>纠错反馈还需办理哪一步（待办原因）</h3>
      <p v-if="!todos.length" class="muted">暂无待办，全部续办事项已办结。</p>
      <ul v-else class="todo-list">
        <li
          v-for="(t, idx) in todos"
          :key="`${t.slip_id ?? 'deny'}-${t.attempt_no ?? idx}`"
          class="todo-item"
          :class="{ blocked: t.blocked }"
          :data-testid="`todo-item-${t.slip_id ?? 'deny'}-${idx}`"
        >
          <div class="todo-main">
            <span class="todo-case">{{ t.slip_no || '凭据代办校验' }} · {{ t.case_no }}</span>
            <span class="todo-action">{{ t.action }}</span>
            <span class="todo-reason">{{ t.reason }}</span>
          </div>
          <button v-if="t.slip_id" class="link" type="button" :data-testid="`todo-open-${t.slip_id}`" @click="openDetail(t.slip_id as number)">
            查看续办联
          </button>
        </li>
      </ul>
    </section>

    <div class="table-scroll">
      <table class="data-table cont-table">
        <thead>
          <tr>
            <th>复核续办联</th>
            <th>原单 / 预测</th>
            <th>专员</th>
            <th>改类类别</th>
            <th>续办状态</th>
            <th>领取情况</th>
            <th>纠错凭据</th>
            <th>证据版本</th>
            <th>办理资格 / 下一步</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="row in rows"
            :key="row.id"
            :data-testid="`slip-row-${row.id}`"
            :data-status="row.continuation_status"
          >
            <td>
              <button class="link strong" type="button" :data-testid="`open-detail-${row.id}`" @click="openDetail(row.id)">
                {{ row.slip_no }}
              </button>
              <div class="sub">{{ row.title }}</div>
            </td>
            <td>{{ row.case_no }}<div class="sub">{{ row.prediction_no }}</div></td>
            <td>{{ row.specialist || '—' }}</td>
            <td>
              <span class="cat-badge">{{ row.chosen_category || '—' }}</span>
              <div v-if="row.decision_effective" class="sub ok-text">决定已生效</div>
            </td>
            <td>
              <span class="status-badge" :class="statusClass(row.continuation_status)" :data-testid="`status-badge-${row.id}`">
                {{ row.continuation_status }}
              </span>
            </td>
            <td>
              {{ row.claim_state }}
              <div v-if="row.workstation_name" class="sub">{{ row.workstation_name }}</div>
            </td>
            <td>
              <template v-if="row.credential_code">
                {{ row.credential_code }}
                <div class="sub" :class="credStatusClass(row.credential_status || '')">{{ row.credential_status }}</div>
              </template>
              <span v-else class="muted">未签发</span>
            </td>
            <td>
              v{{ row.evidence_version_at_submit }} → v{{ row.current_evidence_version }}
              <div v-if="row.evidence_drift" class="sub warn-text">证据已变更</div>
            </td>
            <td class="elig-cell">
              <span class="elig">{{ row.eligibility.label }}</span>
              <div class="sub reason">{{ row.todo_reason }}</div>
              <div class="sub next-line">下一步：{{ row.next_action }}</div>
            </td>
            <td>
              <button class="btn small primary" type="button" :data-testid="`row-action-${row.id}`" @click="openDetail(row.id)">
                办理 / 查看
              </button>
            </td>
          </tr>
          <tr v-if="!rows.length">
            <td colspan="10" class="empty-state">没有符合当前视图的复核续办联</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 续办联详情 -->
    <div v-if="detail" class="modal-backdrop" data-testid="detail-modal" @click.self="closeDetail">
      <div class="modal detail-modal" role="dialog" aria-label="复核续办联详情">
        <header class="modal-head">
          <div class="modal-title">
            <h3>
              {{ detail.slip_no }}
              <span class="status-badge" :class="statusClass(detail.continuation_status)">{{ detail.continuation_status }}</span>
            </h3>
            <p class="muted">{{ detail.title }}</p>
          </div>
          <button class="btn" type="button" data-testid="close-detail" @click="closeDetail">关闭</button>
        </header>

        <div v-if="notice" class="notice" :class="notice.ok ? 'ok' : 'err'" data-testid="action-message">
          {{ notice.text }}
        </div>

        <section class="panel">
          <h4>原改类决定与回执 <span class="panel-tag">保留提交时实际引用的归因证据</span></h4>
          <div class="decision-grid">
            <div><label>决定号</label><strong data-testid="decision-no">{{ detail.decision?.decision_no }}</strong></div>
            <div><label>它选择的类别</label><strong class="cat-badge big" data-testid="decision-category">{{ detail.decision?.category }}</strong></div>
            <div>
              <label>决定是否生效</label>
              <strong :class="detail.decision?.effective ? 'ok-text' : 'warn-text'" data-testid="decision-effective">
                {{ detail.decision?.effective ? `已生效（现行类别：${detail.decision.effective_category}）` : '尚未生效 · 待纠错续办确认' }}
              </strong>
            </div>
            <div><label>复核专员 / 提交时间</label><strong>{{ detail.decision?.specialist }} · {{ detail.decision?.submitted_at }}</strong></div>
            <div>
              <label>提交回执（断线恢复后仍可查）</label>
              <strong data-testid="receipt-no">{{ detail.decision?.receipt_no }}（{{ detail.decision?.receipt?.status ?? '有效可查' }}）</strong>
            </div>
            <div><label>采用确认回执</label><strong>{{ detail.confirm_receipt_no || '尚未产生' }}</strong></div>
          </div>
          <p class="opinion"><label>复核改类意见：</label>{{ detail.decision?.opinion }}</p>
        </section>

        <section class="panel">
          <h4>归因证据对照：提交快照 vs 预测端现行</h4>
          <div v-if="detail.evidence_drift" class="drift-banner" data-testid="evidence-drift">
            预测端已更正/替换原解释：证据版本 v{{ detail.decision?.evidence_version_at_submit }} →
            v{{ detail.prediction?.evidence_version }}。原决定提交时实际引用的证据按
            v{{ detail.decision?.evidence_version_at_submit }} 原样固化，替换不影响原决定引用内容。
          </div>
          <div class="evidence-cols">
            <div class="evidence-col" data-testid="evidence-snapshot">
              <h5>提交时实际引用（快照不可变）<em>v{{ detail.decision?.evidence_version_at_submit }}</em></h5>
              <article v-for="e in detail.decision?.cited_evidence ?? []" :key="e.evidence_id" class="evidence-card cited">
                <div class="ev-head">
                  <span class="ev-id">{{ e.evidence_id }}</span>
                  <span class="cat-badge tiny">{{ e.category_hint }}</span>
                  <span class="ev-weight">权重 {{ e.weight }}</span>
                </div>
                <p class="ev-quote">引用片段：{{ e.quote }}</p>
                <p class="ev-explain">归因解释（提交时）：{{ e.explanation }}</p>
              </article>
            </div>
            <div class="evidence-col">
              <h5>预测端现行证据<em>v{{ detail.prediction?.evidence_version }}</em></h5>
              <article v-for="e in detail.prediction?.evidence ?? []" :key="`cur-${e.evidence_id}`" class="evidence-card">
                <div class="ev-head">
                  <span class="ev-id">{{ e.evidence_id }}</span>
                  <span class="cat-badge tiny">{{ e.category_hint }}</span>
                  <span class="ev-weight">权重 {{ e.weight }}</span>
                </div>
                <p class="ev-quote">引用片段：{{ e.quote }}</p>
                <p class="ev-explain">归因解释（现行）：{{ e.explanation }}</p>
              </article>
            </div>
          </div>
          <div class="inline-action">
            <input v-model="evidenceNote" data-testid="evidence-note" placeholder="更正说明（可选）；留空则更正主证据原解释" />
            <button class="btn" type="button" data-testid="correct-evidence" @click="doCorrectEvidence">
              预测端更正原解释（替换证据）
            </button>
          </div>
          <div v-if="detail.evidence_recheck" class="recheck-box" data-testid="recheck-snapshot">
            专员已于 {{ detail.evidence_recheck.at }} 按现行证据 v{{ detail.evidence_recheck.evidence_version }} 完成重新核对：
            {{ detail.evidence_recheck.note }}
          </div>
        </section>

        <section class="panel">
          <h4>纠错凭据 <span class="panel-tag">一次复核 · 同一决定仅一份有效凭据</span></h4>
          <div class="cred-box">
            <div v-if="detail.credential" class="cred-info" data-testid="credential-code">
              <strong class="cred-code">{{ detail.credential.code }}</strong>
              <span class="status-badge" :class="credStatusClass(detail.credential.status)">{{ detail.credential.status }}</span>
              <span class="muted">绑定 {{ detail.credential.case_no }} · 证据 v{{ detail.credential.evidence_version }} · 签发 {{ detail.credential.issued_at }}</span>
              <p v-if="detail.credential.invalid_reason" class="err-text">失效原因：{{ detail.credential.invalid_reason }}</p>
              <p class="muted small">{{ detail.credential.basis }}</p>
            </div>
            <div v-else class="muted">该决定尚无纠错凭据；签发后凭据仅可用于本案件本决定。</div>
            <div class="inline-action">
              <button class="btn primary" type="button" data-testid="issue-credential" @click="doIssueCredential">签发纠错凭据</button>
            </div>
          </div>
          <div class="verify-box">
            <h5>凭据代办资格校验（验证跨案无法代办）</h5>
            <div class="verify-row">
              <input v-model="verifyCode" data-testid="verify-code" placeholder="凭据号，如 CRED-2026-0001" />
              <select v-model="verifyTarget" data-testid="verify-target" aria-label="目标案件">
                <option v-for="o in overview?.orders ?? []" :key="o.case_no" :value="o.case_no">
                  {{ o.case_no }}｜{{ o.title }}
                </option>
              </select>
              <button class="btn" type="button" data-testid="verify-btn" @click="doVerify">校验能否代办</button>
            </div>
            <p v-if="verifyResult" class="verify-result" :class="verifyResult.ok ? 'ok-text' : 'err-text'" data-testid="verify-result">
              {{ verifyResult.message }}
            </p>
          </div>
        </section>

        <section class="panel">
          <h4>续办办理台 <span class="next-hint">当前下一步：{{ detail.next_action }}</span></h4>
          <div class="reason-box" data-testid="todo-reason">
            <strong>待办原因：</strong>{{ detail.todo_reason }}
          </div>
          <div class="claim-info" data-testid="claim-info">
            <template v-if="detail.claim">
              领取单 {{ detail.claim.claim_no }}｜{{ detail.claim.workstation_name }}｜领取于 {{ detail.claim.claimed_at }}｜
              状态：{{ detail.claim.state }}<template v-if="detail.claim.signed_at">｜签收于 {{ detail.claim.signed_at }}（{{ detail.claim.sign_receipt_no }}）</template>
            </template>
            <template v-else>案件队列中：<strong>从未领取</strong></template>
          </div>
          <div class="action-grid">
            <button class="btn" type="button" data-testid="claim-slip" @click="doClaim">异地工作台领取（从案件队列领走）</button>
            <div class="action-cell">
              <input v-model="processNote" data-testid="process-note" placeholder="离线处理备注（可选）" />
              <button class="btn" type="button" data-testid="offline-process" @click="doOfflineProcess">
                离线处理已领取改类 · 保存改类结果与恢复状态
              </button>
            </div>
            <button class="btn" type="button" data-testid="reconnect-workstation" @click="doReconnect">恢复异地工作台联网</button>
            <button class="btn" type="button" data-testid="submit-result" @click="doSubmitResult">接回迟到的纠错结果并回交</button>
            <button class="btn" type="button" data-testid="reconcile" @click="doReconcile">核对原请求实际位置 · 补齐签收</button>
            <button class="btn" type="button" data-testid="recheck" @click="doRecheck">专员重新核对证据</button>
            <div class="action-cell confirm-cell">
              <input v-model="confirmCode" data-testid="confirm-code" placeholder="纠错凭据号" />
              <button class="btn primary" type="button" data-testid="confirm-adopt" @click="doConfirm">
                从原单重试 · 唯一一次确认采用
              </button>
            </div>
          </div>
        </section>

        <section class="panel">
          <h4>流程时间线与回执</h4>
          <ol class="timeline" data-testid="timeline">
            <li v-for="e in detail.events" :key="e.id" class="tl-item">
              <span class="tl-at">{{ e.at }}</span>
              <span class="tl-actor">{{ e.actor }}</span>
              <span class="tl-text">{{ e.text }}</span>
            </li>
          </ol>
          <div class="receipt-list">
            <span v-for="r in detail.receipts" :key="r.id" class="receipt-chip" :data-testid="`receipt-${r.receipt_no}`">
              {{ r.kind }}：{{ r.receipt_no }}（{{ r.status }}）
            </span>
          </div>
        </section>
      </div>
    </div>

    <!-- 提交改类意见 -->
    <div v-if="showSubmit" class="modal-backdrop" data-testid="submit-modal">
      <form class="modal submit-modal" @submit.prevent="doSubmitDecision">
        <header class="modal-head">
          <h3>按原单提交改类意见</h3>
          <button class="btn" type="button" data-testid="cancel-submit" @click="showSubmit = false">取消</button>
        </header>
        <label class="field">
          <span>原单（预测 / 案件）</span>
          <select v-model="submitForm.case_no" data-testid="submit-case" @change="onSubmitCaseChange">
            <option v-for="o in overview?.orders ?? []" :key="o.case_no" :value="o.case_no">
              {{ o.case_no }}｜{{ o.title }}（模型预测：{{ o.predicted_category }}，证据 v{{ o.evidence_version }}）
            </option>
          </select>
        </label>
        <div class="field-row">
          <label class="field">
            <span>改类类别（专员归为）</span>
            <input v-model="submitForm.category" list="category-options" data-testid="submit-category" />
          </label>
          <label class="field">
            <span>复核专员</span>
            <input v-model="submitForm.specialist" data-testid="submit-specialist" />
          </label>
        </div>
        <datalist id="category-options">
          <option v-for="c in overview?.category_options ?? []" :key="c" :value="c"></option>
        </datalist>
        <label class="field">
          <span>复核意见</span>
          <textarea v-model="submitForm.opinion" rows="3" data-testid="submit-opinion"
            placeholder="说明改类依据，以及实际引用了哪些归因证据"></textarea>
        </label>
        <fieldset class="cite-field">
          <legend>提交时实际引用的归因证据（提交内容将固化为快照）</legend>
          <label v-for="e in selectedOrder?.evidence ?? []" :key="e.evidence_id" class="cite-item">
            <input type="checkbox" :value="e.evidence_id" v-model="submitForm.cited_ids"
              :data-testid="`submit-evidence-${e.evidence_id}`" />
            <span><strong>{{ e.evidence_id }}｜{{ e.category_hint }}｜权重 {{ e.weight }}</strong>：{{ e.explanation }}</span>
          </label>
        </fieldset>
        <label class="check-field">
          <input type="checkbox" v-model="submitForm.issue_credential" data-testid="submit-issue-credential" />
          提交后同时签发纠错凭据（同一决定仅一份有效）
        </label>
        <label class="check-field">
          <input type="checkbox" v-model="submitForm.disconnect" data-testid="submit-disconnect" />
          提交后模拟专员断线（决定与回执仍落库，恢复后可查）
        </label>
        <p v-if="submitError" class="err-text" data-testid="submit-error">{{ submitError }}</p>
        <div class="modal-actions">
          <button class="btn" type="button" @click="showSubmit = false">取消</button>
          <button class="btn primary" type="submit" data-testid="submit-decision" :disabled="submitting">
            {{ submitting ? '提交中…' : '提交改类决定' }}
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  confirmAdoption,
  correctEvidence,
  getOverview,
  getSlip,
  issueCredential,
  listSlips,
  claimSlip,
  offlineProcess,
  reconcileSlip,
  recheckSlip,
  resetScenario,
  setLink,
  submitDecision,
  submitResult,
  verifyCredential,
  type ActionResult,
  type Overview,
  type SlipDetail,
  type SlipListItem,
  type TodoItem,
} from '@/api/continuation'

type Notice = { ok: boolean; text: string }

const views = [
  { key: 'all', label: '全部' },
  { key: 'unclaimed', label: '从未领取' },
  { key: 'claimed', label: '已领取' },
  { key: 'recheck', label: '待重新核对' },
  { key: 'done', label: '已办结' },
] as const

const overview = ref<Overview | null>(null)
const rows = ref<SlipListItem[]>([])
const todos = ref<TodoItem[]>([])
const view = ref<string>('all')
const keyword = ref('')
const lookupRef = ref('')
const pageMessage = ref<Notice | null>(null)

const detail = ref<SlipDetail | null>(null)
const notice = ref<Notice | null>(null)
const evidenceNote = ref('')
const processNote = ref('')
const confirmCode = ref('')
const verifyCode = ref('')
const verifyTarget = ref('')
const verifyResult = ref<ActionResult | null>(null)

const showSubmit = ref(false)
const submitting = ref(false)
const submitError = ref('')
const submitForm = ref({
  case_no: '',
  category: '物流',
  specialist: '周敏',
  opinion: '复核意见：核对案例描述与归因证据后，认为应按实际责任环节改归「物流」；提交时引用下方勾选的归因证据，并按提交时内容固化快照。',
  cited_ids: [] as string[],
  issue_credential: false,
  disconnect: false,
})

const stats = computed(() => overview.value?.stats ?? {
  slips: 0, valid: 0, recheck: 0, done: 0, unclaimed: 0, claimed: 0, credentials_valid: 0, receipts: 0,
})
const viewCounts = computed<Record<string, number>>(() => {
  const slips = overview.value?.slips ?? []
  return {
    all: slips.length,
    unclaimed: slips.filter((s) => s.claim_state === '未领取').length,
    claimed: slips.filter((s) => s.claim_state !== '未领取').length,
    recheck: slips.filter((s) => s.continuation_status === '待重新核对').length,
    done: slips.filter((s) => s.continuation_status === '已办结').length,
  }
})
const selectedOrder = computed(() =>
  (overview.value?.orders ?? []).find((o) => o.case_no === submitForm.value.case_no) ?? null,
)

function statusClass(status: string): string {
  if (status === '有效') return 'badge-valid'
  if (status === '待重新核对') return 'badge-recheck'
  if (status === '已办结') return 'badge-done'
  return 'badge-plain'
}
function credStatusClass(status: string): string {
  if (status === '有效') return 'badge-valid'
  if (status === '已使用') return 'badge-done'
  if (status === '已失效') return 'badge-recheck'
  return 'badge-plain'
}

async function refreshOverview() {
  overview.value = await getOverview()
  todos.value = overview.value.todos
}

async function loadList() {
  const result = await listSlips(view.value, keyword.value.trim())
  rows.value = result.items
}

async function refreshAll() {
  await refreshOverview()
  await loadList()
  if (detail.value) {
    const currentId = detail.value.id
    const fresh = await getSlip(currentId)
    if (fresh.ok && fresh.slip) detail.value = fresh.slip
  }
}

async function switchView(key: string) {
  view.value = key
  await loadList()
}

async function applyKeyword() {
  await loadList()
}

async function lookup() {
  const ref = lookupRef.value.trim()
  if (!ref) return
  const found = await getSlip(ref)
  if (found.ok && found.slip) {
    await openDetail(found.slip.id)
    return
  }
  const hit = (overview.value?.slips ?? []).find(
    (s) => s.case_no === ref || s.decision_no === ref || s.slip_no === ref,
  )
  if (hit) {
    await openDetail(hit.id)
  } else {
    pageMessage.value = { ok: false, text: `未查到与「${ref}」相关的复核续办联或决定` }
  }
}

async function openDetail(id: number) {
  notice.value = null
  verifyResult.value = null
  const result = await getSlip(id)
  if (!result.ok || !result.slip) {
    pageMessage.value = { ok: false, text: result.message || '续办联读取失败' }
    return
  }
  detail.value = result.slip
  confirmCode.value = result.slip.credential?.code ?? ''
  verifyCode.value = result.slip.credential?.code ?? ''
  const other = (overview.value?.orders ?? []).find((o) => o.case_no !== result.slip!.case_no)
  verifyTarget.value = other?.case_no ?? result.slip.case_no
  evidenceNote.value = ''
  processNote.value = ''
}

function closeDetail() {
  detail.value = null
  notice.value = null
  verifyResult.value = null
}

async function runModalAction(fn: () => Promise<ActionResult>): Promise<ActionResult | null> {
  if (!detail.value) return null
  try {
    const result = await fn()
    notice.value = { ok: result.ok, text: result.message }
    // 动作响应里已带事务内组装的最新续办联，先直接刷新详情，消除回查窗口；
    // 清单/概览随后统一刷新，未带 slip 的动作再回查详情。
    const updated = result.slip as SlipDetail | undefined
    if (updated && typeof updated.id === 'number' && updated.id === detail.value.id) {
      detail.value = updated
    }
    await refreshOverview()
    await loadList()
    if (!updated && detail.value) {
      const fresh = await getSlip(detail.value.id)
      if (fresh.ok && fresh.slip) detail.value = fresh.slip
    }
    return result
  } catch (error) {
    const text = error instanceof Error ? error.message : '操作失败'
    notice.value = { ok: false, text }
    return { ok: false, message: text }
  }
}

async function toggleLink(key: string, online: boolean) {
  try {
    const result = await setLink(key, online)
    pageMessage.value = { ok: result.ok, text: result.message }
    await refreshOverview()
    if (detail.value) {
      const fresh = await getSlip(detail.value.id)
      if (fresh.ok && fresh.slip) detail.value = fresh.slip
    }
  } catch (error) {
    pageMessage.value = { ok: false, text: error instanceof Error ? error.message : '链路切换失败' }
  }
}

async function onReset() {
  try {
    const result = await resetScenario()
    detail.value = null
    showSubmit.value = false
    keyword.value = ''
    view.value = 'all'
    pageMessage.value = { ok: result.ok, text: result.message }
    await refreshAll()
  } catch (error) {
    pageMessage.value = { ok: false, text: error instanceof Error ? error.message : '重置失败' }
  }
}

function openSubmit() {
  submitError.value = ''
  const first = overview.value?.orders[0]
  submitForm.value = {
    case_no: first?.case_no ?? '',
    category: '物流',
    specialist: '周敏',
    opinion: '复核意见：核对案例描述与归因证据后，认为应按实际责任环节改归「物流」；提交时引用下方勾选的归因证据，并按提交时内容固化快照。',
    cited_ids: first?.evidence.map((e) => e.evidence_id) ?? [],
    issue_credential: false,
    disconnect: false,
  }
  showSubmit.value = true
}

function onSubmitCaseChange() {
  submitForm.value.cited_ids = (selectedOrder.value?.evidence ?? []).map((e) => e.evidence_id)
}

async function doSubmitDecision() {
  if (!submitForm.value.case_no) {
    submitError.value = '请选择原单'
    return
  }
  if (!submitForm.value.opinion.trim()) {
    submitError.value = '请填写复核意见'
    return
  }
  submitting.value = true
  submitError.value = ''
  try {
    const result = await submitDecision({
      case_no: submitForm.value.case_no,
      specialist: submitForm.value.specialist,
      opinion: submitForm.value.opinion,
      category: submitForm.value.category,
      cited_evidence_ids: submitForm.value.cited_ids,
      issue_credential: submitForm.value.issue_credential,
      disconnect_after_submit: submitForm.value.disconnect,
    })
    if (!result.ok) {
      submitError.value = result.message
      return
    }
    showSubmit.value = false
    await refreshAll()
    const slip = result.slip as SlipDetail | undefined
    if (slip) await openDetail(slip.id)
    notice.value = { ok: true, text: result.message }
  } catch (error) {
    submitError.value = error instanceof Error ? error.message : '提交失败'
  } finally {
    submitting.value = false
  }
}

async function doIssueCredential() {
  await runModalAction(() => issueCredential(detail.value!.id))
}
async function doClaim() {
  await runModalAction(() => claimSlip(detail.value!.id))
}
async function doOfflineProcess() {
  const note = processNote.value.trim()
  await runModalAction(() => offlineProcess(detail.value!.id, note))
}
async function doCorrectEvidence() {
  const ref = detail.value!.prediction?.prediction_no ?? detail.value!.prediction_no
  await runModalAction(() => correctEvidence(ref, evidenceNote.value.trim()))
}
async function doReconnect() {
  await runModalAction(() => setLink('workstation', true))
}
async function doSubmitResult() {
  await runModalAction(() => submitResult(detail.value!.id))
}
async function doReconcile() {
  await runModalAction(() => reconcileSlip(detail.value!.id))
}
async function doRecheck() {
  await runModalAction(() => recheckSlip(detail.value!.id, detail.value!.decision?.specialist ?? '复核专员', '专员在续办联详情中重新核对现行证据。'))
}
async function doVerify() {
  if (!verifyCode.value.trim()) {
    verifyResult.value = { ok: false, message: '请输入纠错凭据号' }
    return
  }
  try {
    verifyResult.value = await verifyCredential({
      code: verifyCode.value.trim(),
      case_no: verifyTarget.value,
      slip_ref: detail.value?.id,
    })
    await refreshOverview()
    if (detail.value) {
      const fresh = await getSlip(detail.value.id)
      if (fresh.ok && fresh.slip) detail.value = fresh.slip
    }
  } catch (error) {
    verifyResult.value = { ok: false, message: error instanceof Error ? error.message : '校验失败' }
  }
}
async function doConfirm() {
  const code = confirmCode.value.trim()
  if (!code) {
    notice.value = { ok: false, text: '请输入纠错凭据号后再确认采用' }
    return
  }
  await runModalAction(() => confirmAdoption({ code, slip_ref: detail.value!.id }))
  if (detail.value) confirmCode.value = detail.value.credential?.code ?? code
}

onMounted(async () => {
  try {
    await refreshOverview()
    await loadList()
  } catch (error) {
    pageMessage.value = { ok: false, text: error instanceof Error ? error.message : '续办联数据读取失败' }
  }
})
</script>

<style scoped>
.cont-page { min-width: 0; }
.cont-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; margin: 8px 0 14px; }
.cont-head h2 { font-size: 28px; margin: 0 0 6px; letter-spacing: -0.02em; }
.cont-desc { margin: 0; color: var(--muted, #50665e); font-size: 13px; line-height: 1.7; max-width: 920px; }
.head-actions { display: flex; gap: 10px; flex-wrap: wrap; }

.link-bar { display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 12px; }
.link-chip { display: flex; align-items: center; gap: 8px; background: #fff; border: 1px solid var(--border, #cfdbd5); border-radius: 999px; padding: 7px 12px; font-size: 13px; }
.link-chip .dot { width: 9px; height: 9px; border-radius: 50%; background: #b42318; }
.link-chip .dot.on { background: #16a34a; box-shadow: 0 0 0 3px rgba(22, 163, 74, 0.15); }
.link-label { color: #344e40; font-weight: 600; }
.link-state { font-size: 12px; color: var(--muted, #50665e); }
.link-chip.offline .link-state { color: #b42318; font-weight: 700; }
.link-toggle { border: 1px solid var(--border, #cfdbd5); background: #f6f8f5; border-radius: 6px; padding: 2px 10px; font-size: 12px; cursor: pointer; min-height: 28px; }
.link-toggle:hover { background: #e6ede7; }

.page-message { border-radius: 8px; padding: 10px 14px; font-size: 13px; margin: 0 0 12px; border: 1px solid; }
.page-message.ok { background: #ecfdf3; border-color: #abefc6; color: #067647; }
.page-message.err { background: #fef3f2; border-color: #fecdca; color: #b42318; }

.stat-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 10px; margin-bottom: 14px; }
.stat-card { background: #fff; border: 1px solid var(--border, #cfdbd5); border-top: 3px solid #708c70; border-radius: 10px; padding: 12px 14px; }
.stat-label { display: block; font-size: 12px; color: var(--muted, #50665e); margin-bottom: 4px; }
.stat-value { font-size: 24px; font-family: 'IBM Plex Mono', monospace; }
.stat-value.green { color: #15803d; }
.stat-value.amber { color: #b45309; }
.stat-value.blue { color: #1d4ed8; }

.filter-bar { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; background: #fff; border: 1px solid var(--border, #cfdbd5); border-radius: 10px; padding: 12px; margin-bottom: 14px; }
.keyword-input, .lookup input, .verify-row input, .action-cell input, .inline-action input, .submit-modal input, .submit-modal textarea, .submit-modal select, .verify-row select {
  border: 1px solid #9eafa4; border-radius: 6px; padding: 8px 10px; font: inherit; font-size: 13px; background: #fff;
}
.keyword-input { min-width: 240px; flex: 1; max-width: 360px; }
.view-tabs { display: flex; gap: 4px; flex-wrap: wrap; }
.view-tab { border: 1px solid var(--border, #cfdbd5); background: #f6f8f5; border-radius: 999px; padding: 7px 12px; font-size: 13px; cursor: pointer; min-height: 36px; }
.view-tab em { font-style: normal; margin-left: 6px; color: var(--muted, #50665e); font-size: 12px; }
.view-tab.active { background: #173c32; color: #fff; border-color: #173c32; }
.view-tab.active em { color: #d5e4db; }
.lookup { display: flex; gap: 6px; margin-left: auto; }
.lookup input { min-width: 220px; }

.todo-panel { background: #fff; border: 1px solid var(--border, #cfdbd5); border-radius: 10px; padding: 14px 16px; margin-bottom: 14px; }
.todo-panel h3 { margin: 0 0 10px; font-size: 15px; }
.todo-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.todo-item { display: flex; align-items: center; gap: 12px; border: 1px solid var(--border, #cfdbd5); border-left: 4px solid #708c70; border-radius: 8px; padding: 10px 12px; background: #fafcf9; }
.todo-item.blocked { border-left-color: #d97706; background: #fffbeb; }
.todo-main { display: flex; flex-direction: column; gap: 2px; min-width: 0; flex: 1; }
.todo-case { font-size: 12px; color: var(--muted, #50665e); font-family: 'IBM Plex Mono', monospace; }
.todo-action { font-size: 14px; font-weight: 700; color: #192e27; }
.todo-reason { font-size: 12.5px; color: #475569; line-height: 1.6; }

.table-scroll { overflow-x: auto; border: 1px solid var(--border, #cfdbd5); border-radius: 10px; background: #fff; }
.cont-table { min-width: 1180px; }
.cont-table th { background: #e6ede7; color: #344e40; font-size: 12.5px; white-space: nowrap; }
.cont-table td { font-size: 12.5px; vertical-align: top; line-height: 1.55; }
.sub { font-size: 11.5px; color: var(--muted, #50665e); margin-top: 2px; }
.sub.reason { max-width: 260px; }
.sub.next-line { color: #173c32; font-weight: 600; }
.link.strong { font-weight: 700; font-size: 13px; }
.muted { color: var(--muted, #50665e); }
.ok-text { color: #15803d; font-weight: 700; }
.warn-text { color: #b45309; font-weight: 700; }
.err-text { color: #b42318; font-size: 12.5px; margin: 6px 0; }
.small { font-size: 12px; padding: 4px 10px; min-height: 32px; }

.cat-badge { display: inline-block; background: #e7f0ea; color: #173c32; border: 1px solid #b9cfc2; border-radius: 6px; padding: 2px 8px; font-weight: 700; font-size: 12.5px; white-space: nowrap; }
.cat-badge.big { font-size: 18px; padding: 4px 12px; }
.cat-badge.tiny { font-size: 11px; padding: 1px 6px; }
.status-badge { display: inline-block; border-radius: 999px; padding: 3px 10px; font-size: 12px; font-weight: 700; white-space: nowrap; }
.badge-valid { background: #ecfdf3; color: #067647; border: 1px solid #abefc6; }
.badge-recheck { background: #fffaeb; color: #b54708; border: 1px solid #fedf89; }
.badge-done { background: #eff8ff; color: #175cd3; border: 1px solid #b2ddff; }
.badge-plain { background: #f2f4f7; color: #475467; border: 1px solid #d0d5dd; }
.elig { font-size: 12px; font-weight: 700; color: #173c32; }

/* 模态与详情 */
.modal-backdrop { position: fixed; inset: 0; background: rgb(15 23 42 / 42%); display: grid; place-items: center; padding: 18px; z-index: 40; }
.modal { background: #fff; border-radius: 14px; box-shadow: 0 24px 60px rgb(15 23 42 / 25%); }
.detail-modal { width: min(1080px, 100%); max-height: 92vh; overflow-y: auto; padding: 22px 24px; }
.modal-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 12px; }
.modal-head h3 { margin: 0; font-size: 20px; display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.modal-head p { margin: 4px 0 0; font-size: 12.5px; }
.notice { border-radius: 8px; padding: 10px 14px; font-size: 13px; margin-bottom: 14px; border: 1px solid; line-height: 1.6; }
.notice.ok { background: #ecfdf3; border-color: #abefc6; color: #067647; }
.notice.err { background: #fef3f2; border-color: #fecdca; color: #b42318; }

.panel { border: 1px solid var(--border, #cfdbd5); border-radius: 10px; padding: 14px 16px; margin-bottom: 14px; background: #fcfdfb; }
.panel h4 { margin: 0 0 12px; font-size: 15px; display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.panel-tag { font-size: 11.5px; font-weight: 500; color: #50665e; background: #e6ede7; border-radius: 999px; padding: 2px 10px; }
.next-hint { font-size: 12px; font-weight: 600; color: #175cd3; }
.decision-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 10px 18px; }
.decision-grid label { display: block; font-size: 12px; color: var(--muted, #50665e); margin-bottom: 3px; }
.decision-grid strong { font-size: 13.5px; }
.opinion { margin: 12px 0 0; font-size: 13px; line-height: 1.7; background: #fff; border: 1px dashed var(--border, #cfdbd5); border-radius: 8px; padding: 10px 12px; }
.opinion label { color: var(--muted, #50665e); }

.drift-banner { background: #fffaeb; border: 1px solid #fedf89; color: #93370d; border-radius: 8px; padding: 9px 12px; font-size: 12.5px; line-height: 1.6; margin-bottom: 12px; }
.evidence-cols { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.evidence-col h5 { margin: 0 0 8px; font-size: 13px; color: #344e40; display: flex; justify-content: space-between; }
.evidence-col h5 em { font-style: normal; font-family: 'IBM Plex Mono', monospace; color: #b45309; }
.evidence-card { background: #fff; border: 1px solid var(--border, #cfdbd5); border-radius: 8px; padding: 10px 12px; margin-bottom: 8px; }
.evidence-card.cited { border-left: 4px solid #1f6feb; }
.ev-head { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; flex-wrap: wrap; }
.ev-id { font-family: 'IBM Plex Mono', monospace; font-size: 12px; font-weight: 700; }
.ev-weight { margin-left: auto; font-size: 11.5px; color: var(--muted, #50665e); }
.ev-quote { margin: 0 0 4px; font-size: 12.5px; }
.ev-explain { margin: 0; font-size: 12.5px; color: #475569; line-height: 1.6; }
.inline-action { display: flex; gap: 8px; margin-top: 8px; flex-wrap: wrap; }
.inline-action input { flex: 1; min-width: 220px; }
.recheck-box { margin-top: 10px; background: #ecfdf3; border: 1px solid #abefc6; color: #067647; border-radius: 8px; padding: 9px 12px; font-size: 12.5px; line-height: 1.6; }

.cred-box { background: #fff; border: 1px solid var(--border, #cfdbd5); border-radius: 8px; padding: 12px; }
.cred-info { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.cred-code { font-family: 'IBM Plex Mono', monospace; font-size: 16px; letter-spacing: 0.02em; }
.cred-info p { width: 100%; margin: 4px 0 0; }
.verify-box { margin-top: 12px; border-top: 1px dashed var(--border, #cfdbd5); padding-top: 12px; }
.verify-box h5 { margin: 0 0 8px; font-size: 13px; }
.verify-row { display: flex; gap: 8px; flex-wrap: wrap; }
.verify-row input { width: 200px; }
.verify-row select { flex: 1; min-width: 260px; }
.verify-result { margin: 8px 0 0; font-size: 12.5px; line-height: 1.6; background: #fff; border-radius: 6px; padding: 8px 10px; border: 1px solid var(--border, #cfdbd5); }

.reason-box { background: #f0f6f2; border: 1px solid #c9dccf; border-radius: 8px; padding: 10px 12px; font-size: 13px; line-height: 1.7; margin-bottom: 10px; }
.claim-info { font-size: 12.5px; color: #344e40; background: #fff; border: 1px solid var(--border, #cfdbd5); border-radius: 8px; padding: 9px 12px; margin-bottom: 12px; line-height: 1.7; }
.action-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 10px; }
.action-cell { display: flex; flex-direction: column; gap: 6px; }
.action-cell input { width: 100%; }
.confirm-cell { grid-column: span 1; }

.timeline { list-style: none; margin: 0; padding: 0; max-height: 260px; overflow-y: auto; border: 1px solid var(--border, #cfdbd5); border-radius: 8px; background: #fff; }
.tl-item { display: grid; grid-template-columns: 140px 150px 1fr; gap: 10px; padding: 9px 12px; border-bottom: 1px solid #f0f2f5; font-size: 12.5px; line-height: 1.6; }
.tl-item:last-child { border-bottom: none; }
.tl-at { font-family: 'IBM Plex Mono', monospace; color: var(--muted, #50665e); font-size: 11.5px; }
.tl-actor { font-weight: 700; color: #173c32; }
.tl-text { color: #374151; }
.receipt-list { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
.receipt-chip { font-size: 12px; background: #eef4ff; border: 1px solid #c7d7fe; color: #1e40af; border-radius: 999px; padding: 4px 12px; }

.submit-modal { width: min(680px, 100%); max-height: 90vh; overflow-y: auto; padding: 22px 24px; }
.field { display: block; margin-bottom: 12px; }
.field > span { display: block; font-size: 12px; color: var(--muted, #50665e); margin-bottom: 4px; }
.field input, .field textarea, .field select { width: 100%; }
.field-row { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.cite-field { border: 1px solid var(--border, #cfdbd5); border-radius: 8px; padding: 10px 12px; margin: 0 0 12px; }
.cite-field legend { font-size: 12.5px; color: #344e40; font-weight: 700; padding: 0 6px; }
.cite-item { display: flex; gap: 8px; align-items: flex-start; font-size: 12.5px; line-height: 1.6; padding: 6px 0; cursor: pointer; }
.cite-item input { margin-top: 3px; }
.check-field { display: flex; gap: 8px; align-items: center; font-size: 13px; margin-bottom: 8px; }
.modal-actions { display: flex; justify-content: flex-end; gap: 10px; margin-top: 14px; }

.btn { border: 1px solid var(--border, #cfdbd5); background: #fff; border-radius: 7px; padding: 8px 14px; cursor: pointer; font-size: 13px; min-height: 38px; }
.btn.primary { background: #175849; border-color: #175849; color: #fff; }
.btn.primary:hover { background: #1d6b58; }
.btn.small { padding: 4px 10px; min-height: 32px; font-size: 12px; }
.btn:disabled { opacity: 0.6; cursor: wait; }
.link { border: none; background: none; color: #1f6feb; cursor: pointer; padding: 0; font-size: 13px; }
.link:hover { text-decoration: underline; }

@media (max-width: 860px) {
  .evidence-cols { grid-template-columns: 1fr; }
  .tl-item { grid-template-columns: 1fr; gap: 2px; }
  .lookup { margin-left: 0; width: 100%; }
  .lookup input { flex: 1; }
  .field-row { grid-template-columns: 1fr; }
}
</style>
