/** 跨模块会展引擎 API：执行历史、配额视图、进度推进等。 */
import { request } from './client'
import type {
  ExhibitionHistory,
  QuotaSummary,
  DAGStatus,
  HandoverResult,
  VenueBerthOverview,
  VehicleBerthTimeline,
  BerthReceipt,
} from '@/data/exhibition-types'

const EXHIBITION_BASE = '/api/exhibition'

export async function fetchBoothHistory(boothNo: string): Promise<ExhibitionHistory> {
  const response = await request(`${EXHIBITION_BASE}/${boothNo}/history`)
  if (!response.ok) throw new Error('执行历史查询失败')
  return await response.json()
}

export async function advanceConstructionNode(nodeId: number): Promise<{ ok: boolean; reason: string }> {
  const response = await request(`${EXHIBITION_BASE}/advance/${nodeId}`, { method: 'POST' })
  return await response.json()
}

export async function fetchQuotaSummary(): Promise<QuotaSummary> {
  const response = await request(`${EXHIBITION_BASE}/quota`)
  if (!response.ok) throw new Error('配额数据读取失败')
  return await response.json()
}

export async function signoffChecklist(checklistId: number): Promise<{ ok: boolean; reason: string }> {
  const response = await request(`${EXHIBITION_BASE}/checklist/${checklistId}/signoff`, { method: 'POST' })
  return await response.json()
}

export async function confirmHandover(handoverId: number): Promise<HandoverResult> {
  const response = await request(`${EXHIBITION_BASE}/handover/${handoverId}/confirm`, { method: 'POST' })
  return await response.json()
}

export async function issueChangeOrder(changeId: number): Promise<{ ok: boolean; reason: string }> {
  const response = await request(`${EXHIBITION_BASE}/change/${changeId}/issue`, { method: 'POST' })
  return await response.json()
}

export async function fetchSafetyStatus(boothNo: string): Promise<{ ok: boolean; reason: string }> {
  const response = await request(`${EXHIBITION_BASE}/safety/${boothNo}`)
  return await response.json()
}

export async function fetchDAGStatus(): Promise<DAGStatus> {
  const response = await request(`${EXHIBITION_BASE}/dag/validate`)
  return await response.json()
}

export async function fetchScheduleConflicts(): Promise<{ conflicts: Record<string, unknown>[]; count: number }> {
  const response = await request(`${EXHIBITION_BASE}/conflicts`)
  return await response.json()
}

// ---------- 卸货泊位：余位 / 入场 / 改签 ----------

export async function fetchBerthRemaining(): Promise<{ venues: VenueBerthOverview[] }> {
  const response = await request(`${EXHIBITION_BASE}/berths/remaining`)
  if (!response.ok) throw new Error('泊位余位读取失败')
  return await response.json()
}

export async function fetchVehicleBerth(transportId: number): Promise<VehicleBerthTimeline> {
  const response = await request(`${EXHIBITION_BASE}/berths/vehicle/${transportId}`)
  if (!response.ok) throw new Error('车辆泊位轨迹读取失败')
  return await response.json()
}

async function postBerthAction(
  path: string,
  venueId: number,
  slot: string,
): Promise<{ ok: boolean; receipt?: BerthReceipt }> {
  const response = await request(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ venue_id: venueId, slot }),
  })
  const data = await response.json()
  if (!response.ok) {
    throw new Error(data?.detail ?? '泊位操作失败')
  }
  return data
}

export async function checkinVehicle(
  transportId: number,
  venueId: number,
  slot: string,
): Promise<{ ok: boolean; receipt?: BerthReceipt }> {
  return postBerthAction(`${EXHIBITION_BASE}/berths/${transportId}/checkin`, venueId, slot)
}

export async function rebookVehicle(
  transportId: number,
  venueId: number,
  slot: string,
): Promise<{ ok: boolean; receipt?: BerthReceipt }> {
  return postBerthAction(`${EXHIBITION_BASE}/berths/${transportId}/rebook`, venueId, slot)
}