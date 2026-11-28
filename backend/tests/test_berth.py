"""卸货泊位冲突判定与改签回执测试。

场景：A 厅 09:00 只有 1 个泊位，载结构件的甲车已到入口，
该泊位被尚未到场的乙车预约；B 厅同时仍有空位。
验证：
1. 泊位容量按场馆各自上限分别计算；
2. 甲车在 A 厅 09:00 入场被拒，冲突指向乙车原预约；
3. 乙车改签后只保留一个可用时段，回执关联实际泊位；
4. 改签后两馆余位分别正确；
5. 已核销车辆不能重新入队或改签。
"""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services import berth, exhibition
from app.store import store

A_VENUE = 1   # A馆主展厅，泊位上限 1
B_VENUE = 2   # B馆多功能厅，泊位上限 2
JIA = 4       # 甲车：主展台钢结构件，现场到场
YI = 5        # 乙车：灯具与展柜包装，预约 A 厅 09:00
SLOT_0900 = "2026-09-15 09:00"
SLOT_1000 = "2026-09-15 10:00"


class BerthTestCase(unittest.TestCase):
    def setUp(self):
        # 泊位表是全局单例，每个用例前后恢复种子状态
        self._saved_bookings = copy.deepcopy(store.rows("berth_booking"))

    def tearDown(self):
        store._tables["berth_booking"] = copy.deepcopy(self._saved_bookings)
        store.rebuild_indices()

    def test_venue_capacity_is_per_venue_resource(self):
        """泊位上限按场馆实际资源分别读取：A 厅 1 个、B 厅 2 个。"""
        self.assertEqual(berth.venue_capacity(A_VENUE), 1)
        self.assertEqual(berth.venue_capacity(B_VENUE), 2)

    def test_initial_remaining_a_full_b_available(self):
        """开场状态：A 厅 09:00 被乙车约满，B 厅同时段仍有 2 个空位。"""
        a = berth.remaining_slots(A_VENUE, SLOT_0900)
        self.assertTrue(a["ok"])
        self.assertEqual(a["capacity"], 1)
        self.assertEqual(a["used"], 1)
        self.assertEqual(a["remaining"], 0)
        self.assertEqual(a["occupied_berths"], ["A-01"])

        b = berth.remaining_slots(B_VENUE, SLOT_0900)
        self.assertEqual(b["capacity"], 2)
        self.assertEqual(b["used"], 0)
        self.assertEqual(b["remaining"], 2)

    def test_jia_checkin_blocked_by_yi_booking(self):
        """甲车在 A 厅 09:00 入场应被拒，回执给出占位的乙车。"""
        result = berth.check_in(JIA, A_VENUE, SLOT_0900)
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "berth_full")
        plates = [h["plate"] for h in result["holders"]]
        self.assertIn("乙B-002", plates)
        # 甲车没有产生任何预约/回执记录
        self.assertIsNone(berth.active_booking_for_vehicle(JIA))

    def test_yi_original_booking_can_be_queried(self):
        """用乙车原预约核对它当前登记的入场时段与泊位。"""
        booking = berth.active_booking_for_vehicle(YI)
        self.assertIsNotNone(booking)
        self.assertEqual(booking["预约时段"], SLOT_0900)
        self.assertEqual(booking["泊位编号"], "A-01")
        self.assertEqual(booking["venue_id"], A_VENUE)

    def test_rebook_keeps_single_active_slot_and_binds_berth(self):
        """乙车改签至 A 厅 10:00：旧预约作废，同车只剩一个可用时段。"""
        result = berth.rebook(YI, A_VENUE, SLOT_1000)
        self.assertTrue(result["ok"], result.get("reason"))

        # 新回执关联实际占用的泊位
        receipt = result["receipt"]
        self.assertEqual(receipt["berth"], "A-01")
        self.assertEqual(receipt["venue_id"], A_VENUE)
        self.assertEqual(receipt["slot"], SLOT_1000)
        self.assertEqual(receipt["status"], berth.STATUS_BOOKED)
        self.assertTrue(receipt["receipt_no"].startswith("RCPT-"))

        # 旧预约已改签不再可用
        self.assertEqual(result["old_booking"]["status"], berth.STATUS_REBOOKED)

        timeline = berth.vehicle_timeline(YI)
        self.assertEqual(timeline["active_count"], 1, "改签后同一车辆只能有一个可用时段")
        self.assertEqual(timeline["active_booking"]["预约时段"], SLOT_1000)
        self.assertEqual(len(timeline["history"]), 2, "历史保留原预约与改签两条轨迹")
        statuses = {h["status"] for h in timeline["history"]}
        self.assertEqual(statuses, {berth.STATUS_BOOKED, berth.STATUS_REBOOKED})

    def test_remaining_after_rebook_for_both_venues(self):
        """改签后分别查两个场馆余位：A 厅 09:00 释放、10:00 占满，B 厅不变。"""
        berth.rebook(YI, A_VENUE, SLOT_1000)

        a_0900 = berth.remaining_slots(A_VENUE, SLOT_0900)
        self.assertEqual(a_0900["used"], 0)
        self.assertEqual(a_0900["remaining"], 1)

        a_1000 = berth.remaining_slots(A_VENUE, SLOT_1000)
        self.assertEqual(a_1000["used"], 1)
        self.assertEqual(a_1000["remaining"], 0)
        self.assertEqual(a_1000["occupied_berths"], ["A-01"])

        b_0900 = berth.remaining_slots(B_VENUE, SLOT_0900)
        self.assertEqual(b_0900["remaining"], 2, "B 厅容量独立计算，不受 A 厅改签影响")

    def test_jia_enters_after_berth_freed_and_receipt_binds_berth(self):
        """乙车改签释放泊位后，甲车入场成功，核销回执绑定实际泊位 A-01。"""
        berth.rebook(YI, A_VENUE, SLOT_1000)
        result = berth.check_in(JIA, A_VENUE, SLOT_0900)
        self.assertTrue(result["ok"], result.get("reason"))

        receipt = result["receipt"]
        self.assertEqual(receipt["berth"], "A-01")
        self.assertEqual(receipt["status"], berth.STATUS_CHECKED_IN)
        self.assertEqual(receipt["venue"], "A馆主展厅")

        # 核销记录真实占用泊位并计入占用
        self.assertEqual(berth.remaining_slots(A_VENUE, SLOT_0900)["used"], 1)
        self.assertTrue(berth.is_checked_in(JIA))

    def test_checked_in_vehicle_cannot_reenter_or_rebook(self):
        """已核销车辆不能重新入队，也不能再次改签。"""
        berth.rebook(YI, A_VENUE, SLOT_1000)
        berth.check_in(JIA, A_VENUE, SLOT_0900)

        reenter = berth.check_in(JIA, B_VENUE, SLOT_0900)
        self.assertFalse(reenter["ok"])
        self.assertEqual(reenter["code"], "already_checked_in")

        rebook_again = berth.rebook(JIA, B_VENUE, SLOT_1000)
        self.assertFalse(rebook_again["ok"])
        self.assertEqual(rebook_again["code"], "already_checked_in")

    def test_rebook_into_full_slot_rejected(self):
        """目标时段满位时改签被拒，原预约保持可用。"""
        result = berth.rebook(YI, A_VENUE, SLOT_0900)
        self.assertFalse(result["ok"])
        # 原预约仍是唯一可用记录
        self.assertEqual(berth.vehicle_timeline(YI)["active_count"], 1)
        self.assertEqual(berth.active_booking_for_vehicle(YI)["预约时段"], SLOT_0900)

    def test_b_hall_accepts_vehicle_while_a_full(self):
        """A 厅满位时 B 厅仍可办理入场，两馆容量互不挤占。"""
        result = berth.check_in(JIA, B_VENUE, SLOT_0900)
        self.assertTrue(result["ok"], result.get("reason"))
        self.assertEqual(result["receipt"]["berth"], "B-01")
        self.assertEqual(berth.remaining_slots(B_VENUE, SLOT_0900)["remaining"], 1)
        # A 厅乙车预约不受影响
        self.assertEqual(berth.remaining_slots(A_VENUE, SLOT_0900)["remaining"], 0)

    def test_over_capacity_conflict_detection(self):
        """同馆同时段车次超过泊位上限时能检测出泊位冲突。"""
        # 人为构造一条超容数据（模拟两条有效预约落在 A 厅 09:00）
        store.rows("berth_booking").append({
            "id": 99, "status": berth.STATUS_BOOKED, "active": True,
            "transport_id": JIA, "车牌": "甲A-001", "venue_id": A_VENUE,
            "场馆名称": "A馆主展厅", "预约时段": SLOT_0900, "泊位编号": "A-01",
            "回执编号": "RCPT-9999", "回执类型": "原预约", "核销时刻": "",
            "备注说明": "超容构造数据",
        })
        conflicts = berth.detect_berth_conflicts()
        self.assertEqual(len(conflicts), 1)
        conflict = conflicts[0]
        self.assertEqual(conflict["venue_id"], A_VENUE)
        self.assertEqual(conflict["capacity"], 1)
        self.assertEqual(conflict["arrived_vehicles"], 2)
        self.assertIn("超过泊位上限", conflict["conflict"])

        # 综合冲突视图同时包含时间冲突与泊位冲突
        all_conflicts = exhibition.detect_schedule_conflicts()
        kinds = {c.get("type") for c in all_conflicts}
        self.assertIn("berth_over_capacity", kinds)
        self.assertIn("arrival_after_setup", kinds)

    def test_conflict_cleared_after_rebook(self):
        """改签释放超容时段后，泊位冲突随之消除。"""
        store.rows("berth_booking").append({
            "id": 99, "status": berth.STATUS_BOOKED, "active": True,
            "transport_id": JIA, "车牌": "甲A-001", "venue_id": A_VENUE,
            "场馆名称": "A馆主展厅", "预约时段": SLOT_0900, "泊位编号": "A-01",
            "回执编号": "RCPT-9999", "回执类型": "原预约", "核销时刻": "",
            "备注说明": "超容构造数据",
        })
        self.assertEqual(len(berth.detect_berth_conflicts()), 1)
        # 乙车改签后 A 厅 09:00 只剩甲车 1 条，恰好在泊位上限内
        berth.rebook(YI, A_VENUE, SLOT_1000)
        self.assertEqual(berth.detect_berth_conflicts(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
