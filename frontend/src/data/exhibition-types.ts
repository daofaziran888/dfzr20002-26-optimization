/** 会展引擎专用类型 */

export interface EventRecord {
  id: number
  timestamp: number
  module: string
  entry_id: number
  action: string
  before: Record<string, unknown> | null
  after: Record<string, unknown> | null
  extra: Record<string, unknown>
}

export interface SafetyStatus {
  ok: boolean
  reason: string
  total_inspections: number
  failed_inspections: Record<string, unknown>[]
}

export interface ElectricalQuota {
  booth_no: string
  design_load: number
  total_circuit_power: number
  over_draw: number
  circuits: Record<string, unknown>[]
}

export interface ExhibitionHistory {
  booth_no: string
  booth: Record<string, unknown> | null
  design: Record<string, unknown> | null
  events: EventRecord[]
  event_count: number
  current_safety: SafetyStatus
  current_electrical: { ok: boolean; reason: string; quota: ElectricalQuota }
  schedule_conflicts: Record<string, unknown>[]
}

export interface QuotaItem {
  venue: string
  venue_id: number
  ok: boolean
  reason: string
  quota: Record<string, unknown>
}

export interface PowerQuotaItem {
  ok: boolean
  reason: string
  quota: ElectricalQuota
}

export interface ScheduleConflict {
  type?: string
  transport_id?: number
  exhibit?: string
  arrival?: string
  schedule_id?: number
  event?: string
  setup_start?: string
  conflict: string
  // 泊位容量冲突（type = berth_over_capacity）字段
  venue_id?: number
  venue?: string
  slot?: string
  capacity?: number
  arrived_vehicles?: number
  berths?: string[]
}

/** 场馆单时段泊位余位 */
export interface BerthSlotRemaining {
  slot: string
  capacity: number
  used: number
  remaining: number
  occupied_berths: string[]
}

/** 场馆泊位资源汇总（容量按场馆各自上限计算） */
export interface VenueBerthOverview {
  venue_id: number
  venue: string
  capacity: number | null
  slots: BerthSlotRemaining[]
}

/** 泊位预约/改签/核销回执 */
export interface BerthReceipt {
  receipt_no: string
  transport_id: number
  venue_id: number
  venue: string
  slot: string
  berth: string
  status: string
}

/** 车辆泊位轨迹 */
export interface VehicleBerthTimeline {
  ok: boolean
  transport_id: number
  exhibit: string
  checked_in: boolean
  active_count: number
  active_booking: Record<string, unknown> | null
  history: Record<string, unknown>[]
}

export interface QuotaSummary {
  area_quotas: QuotaItem[]
  power_quotas: PowerQuotaItem[]
  schedule_conflicts: ScheduleConflict[]
  schedule_conflict_count: number
  berth_conflicts?: ScheduleConflict[]
  berth_remaining?: VenueBerthOverview[]
  dag_cycle: string[] | null
  dag_ok: boolean
  overall_ok: boolean
}

export interface DAGStatus {
  cycle: string[] | null
  has_cycle: boolean
  topological_order: string[]
  node_count: number
}

export interface HandoverResult {
  ok: boolean
  reason: string
  handover?: Record<string, unknown>
  validation?: Record<string, unknown>
}