<template>
  <section class="page">
    <header class="page-head">
      <div>
        <h2>卸货泊位调度</h2>
        <p class="page-desc">
          按场馆实际泊位上限分别判定容量：到场入场、预约改签均在余位内办理，
          回执关联实际占用泊位；同一车辆改签后只保留一个可用时段，已核销车辆不能重新入队。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="refresh-berth" type="button" @click="refresh">
          刷新余位
        </button>
      </div>
    </header>

    <p v-if="message" class="info-text" :class="messageOk ? 'text-success' : 'text-danger'">
      {{ message }}
    </p>

    <!-- 各场馆余位（容量分别计算） -->
    <section class="dashboard-card">
      <h4>场馆泊位余位</h4>
      <div v-if="overviews.length">
        <article v-for="venue in overviews" :key="venue.venue_id" class="venue-block">
          <div class="venue-head">
            <strong>{{ venue.venue }}</strong>
            <span class="capacity-tag">泊位上限 {{ venue.capacity ?? '未配置' }}</span>
          </div>
          <table class="berth-table">
            <thead>
              <tr><th>时段</th><th>容量</th><th>已占用</th><th>余位</th><th>占用泊位</th></tr>
            </thead>
            <tbody>
              <tr v-for="row in venue.slots" :key="row.slot">
                <td>{{ row.slot }}</td>
                <td>{{ row.capacity }}</td>
                <td>{{ row.used }}</td>
                <td :class="row.remaining > 0 ? 'text-success' : 'text-danger'">
                  {{ row.remaining }}
                </td>
                <td>{{ row.occupied_berths.join('、') || '—' }}</td>
              </tr>
            </tbody>
          </table>
        </article>
      </div>
      <p v-else class="empty-state">暂无泊位数据</p>
    </section>

    <!-- 车辆调度操作 -->
    <section class="dashboard-card">
      <h4>入场 / 改签办理</h4>
      <div class="dispatch-form">
        <label>
          运输单（车辆）
          <select v-model.number="form.transportId" data-testid="berth-transport">
            <option v-for="t in transports" :key="t.id" :value="t.id">
              #{{ t.id }} {{ t['展品名称'] }}（{{ vehiclePlate(t) }}）
            </option>
          </select>
        </label>
        <label>
          目标场馆
          <select v-model.number="form.venueId" data-testid="berth-venue">
            <option v-for="v in venues" :key="v.id" :value="v.id">
              {{ v['场馆名称'] }}（上限 {{ v['泊位上限'] }}）
            </option>
          </select>
        </label>
        <label>
          入场时段
          <input v-model="form.slot" data-testid="berth-slot" placeholder="2026-09-15 09:00" />
        </label>
        <div class="form-actions">
          <button class="btn primary" data-testid="berth-checkin" type="button" @click="onCheckin">
            办理入场
          </button>
          <button class="btn" data-testid="berth-rebook" type="button" @click="onRebook">
            办理改签
          </button>
          <button class="btn" type="button" @click="onQuery">核对原预约</button>
        </div>
      </div>
    </section>

    <!-- 车辆轨迹 -->
    <section v-if="timeline" class="dashboard-card">
      <h4>
        车辆轨迹：{{ timeline.exhibit }}
        <span :class="timeline.checked_in ? 'text-danger' : 'text-success'">
          （{{ timeline.checked_in ? '已核销，禁止重新入队' : '未核销' }}）
        </span>
      </h4>
      <p>当前可用时段数：<strong>{{ timeline.active_count }}</strong>（改签后同车只保留 1 个）</p>
      <table class="berth-table">
        <thead>
          <tr><th>回执编号</th><th>类型</th><th>场馆</th><th>时段</th><th>实际泊位</th><th>状态</th></tr>
        </thead>
        <tbody>
          <tr v-for="row in timeline.history" :key="String(row.id)">
            <td>{{ row['回执编号'] }}</td>
            <td>{{ row['回执类型'] }}</td>
            <td>{{ row['场馆名称'] }}</td>
            <td>{{ row['预约时段'] }}</td>
            <td>{{ row['泊位编号'] }}</td>
            <td :class="row.status === '已改签' ? 'text-danger' : 'text-success'">
              {{ row.status }}
            </td>
          </tr>
        </tbody>
      </table>
    </section>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import {
  fetchBerthRemaining,
  fetchVehicleBerth,
  checkinVehicle,
  rebookVehicle,
} from '@/api/exhibition-client'
import { request } from '@/api/client'
import type { VenueBerthOverview, VehicleBerthTimeline } from '@/data/exhibition-types'

interface OptionRow {
  id: number
  [key: string]: unknown
}

const overviews = ref<VenueBerthOverview[]>([])
const venues = ref<OptionRow[]>([])
const transports = ref<OptionRow[]>([])
const timeline = ref<VehicleBerthTimeline | null>(null)
const message = ref('')
const messageOk = ref(true)

const form = ref({
  transportId: 4,
  venueId: 1,
  slot: '2026-09-15 09:00',
})

function vehiclePlate(transport: OptionRow): string {
  const remark = String(transport['备注说明'] ?? '')
  return remark.includes('车牌') ? remark.split('车牌')[1] : remark
}

function notify(text: string, ok: boolean) {
  message.value = text
  messageOk.value = ok
}

async function refresh() {
  try {
    const [berthData, venueData, transportData] = await Promise.all([
      fetchBerthRemaining(),
      request('/api/venue').then((r) => r.json()),
      request('/api/transport').then((r) => r.json()),
    ])
    overviews.value = berthData.venues
    venues.value = (venueData.items as OptionRow[]).filter((v) => v['泊位上限'] != null)
    transports.value = transportData.items as OptionRow[]
  } catch (e) {
    notify(e instanceof Error ? e.message : '泊位数据加载失败', false)
  }
}

async function onCheckin() {
  try {
    const result = await checkinVehicle(form.value.transportId, form.value.venueId, form.value.slot)
    const r = result.receipt
    notify(r ? `入场成功：${r.venue} 泊位 ${r.berth}，回执 ${r.receipt_no}` : '入场成功', true)
    await Promise.all([refresh(), onQuery()])
  } catch (e) {
    notify(e instanceof Error ? e.message : '入场失败', false)
  }
}

async function onRebook() {
  try {
    const result = await rebookVehicle(form.value.transportId, form.value.venueId, form.value.slot)
    const r = result.receipt
    notify(r ? `改签成功：新泊位 ${r.berth}，回执 ${r.receipt_no}` : '改签成功', true)
    await Promise.all([refresh(), onQuery()])
  } catch (e) {
    notify(e instanceof Error ? e.message : '改签失败', false)
  }
}

async function onQuery() {
  try {
    timeline.value = await fetchVehicleBerth(form.value.transportId)
  } catch (e) {
    notify(e instanceof Error ? e.message : '车辆轨迹查询失败', false)
  }
}

onMounted(refresh)
</script>

<style scoped>
.dashboard-card {
  background: #f8f9fa; border-radius: 8px;
  padding: 16px; margin-bottom: 16px;
}
.dashboard-card h4 { margin: 0 0 12px; color: #333; }
.venue-block { margin-bottom: 16px; }
.venue-head {
  display: flex; align-items: center; gap: 12px; margin-bottom: 8px;
}
.capacity-tag {
  font-size: 12px; padding: 2px 8px; border-radius: 4px;
  background: #e8f4ff; color: #1890ff;
}
.berth-table {
  width: 100%; border-collapse: collapse; font-size: 13px; background: #fff;
}
.berth-table th, .berth-table td {
  border: 1px solid #e8e8e8; padding: 8px 10px; text-align: left;
}
.berth-table th { background: #fafafa; }
.dispatch-form {
  display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-end;
}
.dispatch-form label {
  display: flex; flex-direction: column; gap: 4px; font-size: 13px; color: #555;
}
.dispatch-form select, .dispatch-form input {
  padding: 6px 10px; border: 1px solid #d9d9d9; border-radius: 6px; min-width: 200px;
}
.form-actions { display: flex; gap: 8px; }
.info-text { padding: 10px 14px; border-radius: 6px; font-size: 14px; }
.text-success { color: #52c41a; }
.text-danger { color: #f5222d; }
.empty-state { color: #999; }
</style>
