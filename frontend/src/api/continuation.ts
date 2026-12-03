/** 复核续办联接口封装：所有动作接口返回 { ok, message, ... } 业务信封。 */
import { request } from './client'

export type EvidenceItem = {
  evidence_id: string
  quote: string
  explanation: string
  category_hint: string
  weight: number
  version?: number
}

export type ReceiptDTO = {
  id: number
  receipt_no: string
  kind: string
  ref_type?: string
  ref_id?: number
  slip_id: number
  decision_id?: number
  title: string
  issued_at: string
  status: string
}

export type CredentialDTO = {
  id: number
  code: string
  decision_id: number
  slip_id: number
  case_no: string
  status: string
  evidence_version: number
  basis: string
  issued_at: string
  issued_by: string
  used_at: string | null
  invalid_reason: string | null
}

export type ClaimDTO = {
  id: number
  claim_no: string
  slip_id: number
  decision_id?: number
  workstation_id: string
  workstation_name: string
  claimed_at: string
  state: string
  signed_at: string | null
  sign_receipt_no: string | null
}

export type EventDTO = {
  id: number
  at: string
  slip_id: number | null
  type: string
  actor: string
  text: string
}

export type DecisionDTO = {
  id: number
  decision_no: string
  slip_id: number
  review_no?: string
  case_no: string
  prediction_no: string
  specialist: string
  specialist_id?: string
  category: string
  opinion: string
  submitted_at: string
  status: string
  effective: boolean
  effective_category: string | null
  evidence_version_at_submit: number
  cited_evidence_ids: string[]
  cited_evidence: EvidenceItem[]
  receipt_no: string
  receipt?: ReceiptDTO | null
  current_evidence_version?: number
  snapshot_matches_current?: boolean
}

export type SlipListItem = {
  id: number
  slip_no: string
  title: string
  case_no: string
  prediction_no: string
  specialist?: string
  chosen_category?: string
  decision_no?: string
  decision_effective?: boolean
  receipt_no?: string
  continuation_status: string
  eligibility: { code: string; label: string; can_claim: boolean; can_confirm: boolean }
  claim_state: string
  workstation_name?: string
  credential_code?: string
  credential_status?: string
  evidence_version_at_submit?: number
  current_evidence_version?: number
  evidence_drift: boolean
  sync_state: string
  next_action: string
  todo_reason: string
  updated_at: string
}

export type SlipDetail = SlipListItem & {
  recheck_required: boolean
  evidence_recheck: {
    at: string
    specialist: string
    evidence_version: number
    note: string
    snapshot: EvidenceItem[]
  } | null
  confirmed_at: string | null
  confirm_receipt_no: string | null
  last_denial: { at: string; credential_code: string; reason: string; attempt_id: number } | null
  decision: DecisionDTO | null
  prediction: {
    id: number
    prediction_no: string
    case_no: string
    predicted_category: string
    confidence: string
    model_version: string
    evidence_version: number
    evidence: EvidenceItem[]
    evidence_versions: { version: number; changed_at: string; note: string; items: EvidenceItem[] }[]
  } | null
  credential: CredentialDTO | null
  credentials: CredentialDTO[]
  claim: ClaimDTO | null
  receipts: ReceiptDTO[]
  events: EventDTO[]
  access_attempts: Record<string, unknown>[]
  links: Record<string, { label: string; online: boolean }>
}

export type TodoItem = {
  slip_id: number | null
  slip_no?: string
  case_no?: string
  decision_no?: string | null
  chosen_category?: string | null
  continuation_status: string
  action: string
  reason: string
  blocked: boolean
  attempt_no?: number
}

export type OrderOption = {
  case_no: string
  title: string
  description: string
  channel: string
  prediction_no: string
  predicted_category: string
  confidence: string
  evidence_version: number
  evidence: EvidenceItem[]
  has_slip: boolean
  effective_category: string | null
}

export type Overview = {
  ok: boolean
  stats: Record<string, number>
  links: Record<string, { label: string; online: boolean }>
  category_options: string[]
  orders: OrderOption[]
  slips: SlipListItem[]
  todos: TodoItem[]
}

export type ActionResult = {
  ok: boolean
  message: string
  error_code?: string
  [key: string]: unknown
}

async function call<T = ActionResult>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  const data = (await response.json().catch(() => ({}))) as T
  return data
}

function post(path: string, body?: unknown): Promise<ActionResult> {
  return call<ActionResult>(path, {
    method: 'POST',
    body: body === undefined ? JSON.stringify({}) : JSON.stringify(body),
  })
}

export function getOverview(): Promise<Overview> {
  return call<Overview>(`/api/continuation/overview`)
}

export function listSlips(view: string, keyword: string): Promise<{ items: SlipListItem[]; total: number }> {
  const query = new URLSearchParams({ view })
  if (keyword) query.set('keyword', keyword)
  return call(`/api/continuation/slips?${query.toString()}`)
}

export function getSlip(ref: string | number): Promise<{ ok: boolean; slip: SlipDetail; message?: string }> {
  return call(`/api/continuation/slips/${encodeURIComponent(String(ref))}`)
}

export function submitDecision(body: Record<string, unknown>): Promise<ActionResult> {
  return post('/api/continuation/decisions', body)
}

export function issueCredential(ref: string | number): Promise<ActionResult> {
  return post(`/api/continuation/slips/${ref}/credentials`, {})
}

export function claimSlip(ref: string | number, body: Record<string, string> = {}): Promise<ActionResult> {
  return post(`/api/continuation/slips/${ref}/claim`, body)
}

export function offlineProcess(ref: string | number, note: string): Promise<ActionResult> {
  return post(`/api/continuation/slips/${ref}/offline-process`, { note })
}

export function correctEvidence(ref: string, note: string): Promise<ActionResult> {
  return post(`/api/continuation/predictions/${encodeURIComponent(ref)}/correct-evidence`, { note })
}

export function submitResult(ref: string | number): Promise<ActionResult> {
  return post(`/api/continuation/slips/${ref}/submit-result`, {})
}

export function reconcileSlip(ref: string | number): Promise<ActionResult> {
  return post(`/api/continuation/slips/${ref}/reconcile`, {})
}

export function recheckSlip(ref: string | number, specialist: string, note: string): Promise<ActionResult> {
  return post(`/api/continuation/slips/${ref}/recheck`, { specialist, note })
}

export function confirmAdoption(body: Record<string, unknown>): Promise<ActionResult> {
  return post('/api/continuation/confirm', body)
}

export function verifyCredential(body: { code: string; case_no?: string; slip_ref?: string | number }): Promise<ActionResult> {
  return post('/api/continuation/credentials/verify', body)
}

export function setLink(key: string, online: boolean): Promise<ActionResult> {
  return post('/api/continuation/links', { key, online })
}

export function resetScenario(): Promise<ActionResult> {
  return post('/api/continuation/reset', {})
}
