"""展品运输与卸货泊位引擎。

旧逻辑只按「预计到达 vs 布展起始」判断时间冲突，无法描述同一时段多辆车
争抢同一场馆卸货泊位的问题。本引擎按场馆实际泊位资源做容量判定：

- 泊位容量按场馆各自的「泊位上限」分别计算，不跨场馆合并；
- 入场/改签回执必须关联实际占用的泊位编号；
- 改签后同一车辆只保留一个可用（active）时段，旧预约标记为已改签；
- 已核销（完成卸货）的车辆不能重新入队或再次改签；
- 余位查询按场馆分别返回容量、已占用和剩余泊位。
"""
from __future__ import annotations

import copy
from typing import Any

from app.store import store

# 预约记录状态
STATUS_BOOKED = "预约"
STATUS_REBOOKED = "已改签"
STATUS_CHECKED_IN = "已核销"

ACTIVE_STATUSES = (STATUS_BOOKED,)
# 占用泊位的状态：预约中的占坑 + 已核销（车辆仍在泊位卸货）
OCCUPYING_STATUSES = (STATUS_BOOKED, STATUS_CHECKED_IN)

RECEIPT_PREFIX = "RCPT"


# ---------- 基础查询 ----------

def _venues() -> list[dict[str, Any]]:
    return store.rows("venue")


def _bookings() -> list[dict[str, Any]]:
    return store.rows("berth_booking")


def venue_capacity(venue_id: int) -> int | None:
    """读取场馆实际泊位上限；字段缺失或不可解析时返回 None。"""
    venue = store.find("venue", venue_id)
    if venue is None:
        return None
    try:
        return int(str(venue.get("泊位上限", "")).strip())
    except ValueError:
        return None


def active_bookings() -> list[dict[str, Any]]:
    """当前仍可用的泊位预约（不含已改签/作废记录）。"""
    return [b for b in _bookings() if b.get("active") and b.get("status") in ACTIVE_STATUSES]


def bookings_for_vehicle(transport_id: int) -> list[dict[str, Any]]:
    """同一车辆的全部预约记录（含历史改签记录）。"""
    return [b for b in _bookings() if str(b.get("transport_id")) == str(transport_id)]


def active_booking_for_vehicle(transport_id: int) -> dict[str, Any] | None:
    """同一车辆当前唯一的可用预约；改签规则保证最多一条。"""
    actives = [b for b in bookings_for_vehicle(transport_id)
               if b.get("active") and b.get("status") in ACTIVE_STATUSES]
    return actives[0] if actives else None


def is_checked_in(transport_id: int) -> bool:
    """车辆是否已核销（已完成入场卸货）。已核销车辆不能重新入队。"""
    return any(b.get("status") == STATUS_CHECKED_IN for b in bookings_for_vehicle(transport_id))


def occupied_berths(venue_id: int, slot: str) -> set[str]:
    """指定场馆时段内已被占用的泊位编号集合。"""
    return {
        str(b.get("泊位编号"))
        for b in _bookings()
        if str(b.get("venue_id")) == str(venue_id)
        and str(b.get("预约时段")) == str(slot)
        and b.get("status") in OCCUPYING_STATUSES
        and b.get("泊位编号")
    }


def used_count(venue_id: int, slot: str) -> int:
    """指定场馆时段已占用的泊位数（按记录计数，上限按该场馆资源计算）。"""
    return len([
        b for b in _bookings()
        if str(b.get("venue_id")) == str(venue_id)
        and str(b.get("预约时段")) == str(slot)
        and b.get("status") in OCCUPYING_STATUSES
    ])


def remaining_slots(venue_id: int, slot: str) -> dict[str, Any]:
    """单个场馆单个时段的泊位余位，容量标准取该场馆自身的泊位上限。"""
    venue = store.find("venue", venue_id)
    if venue is None:
        return {"ok": False, "reason": f"场馆 {venue_id} 不存在"}
    capacity = venue_capacity(venue_id)
    if capacity is None:
        return {"ok": False, "reason": f"场馆 {venue.get('场馆名称', venue_id)} 缺少有效的泊位上限"}
    used = used_count(venue_id, slot)
    occupied = sorted(occupied_berths(venue_id, slot))
    return {
        "ok": True,
        "venue_id": venue_id,
        "venue": venue.get("场馆名称", ""),
        "slot": slot,
        "capacity": capacity,
        "used": used,
        "remaining": max(capacity - used, 0),
        "occupied_berths": occupied,
    }


def venue_remaining_overview() -> list[dict[str, Any]]:
    """按场馆汇总各预约时段的余位（场馆之间分别计算，互不影响）。"""
    result: list[dict[str, Any]] = []
    slots = sorted({str(b.get("预约时段")) for b in _bookings() if b.get("预约时段")})
    for venue in _venues():
        venue_id = int(venue.get("id", 0))
        capacity = venue_capacity(venue_id)
        per_slot = []
        for slot in slots:
            info = remaining_slots(venue_id, slot)
            if info.get("ok"):
                per_slot.append({
                    "slot": slot,
                    "capacity": info["capacity"],
                    "used": info["used"],
                    "remaining": info["remaining"],
                    "occupied_berths": info["occupied_berths"],
                })
        result.append({
            "venue_id": venue_id,
            "venue": venue.get("场馆名称", ""),
            "capacity": capacity,
            "slots": per_slot,
        })
    return result


# ---------- 泊位分配 ----------

def _berth_names(venue_id: int, capacity: int) -> list[str]:
    """按场馆生成泊位编号：A 馆 → A-01..，沿用已有预约的编号前缀。"""
    venue = store.find("venue", venue_id) or {}
    prefix = str(venue.get("场馆名称", "")).strip()
    letter = ""
    for ch in prefix:
        if "A" <= ch <= "Z" or "a" <= ch <= "z":
            letter = ch.upper()
            break
    if not letter:
        letter = f"V{venue_id}"
    return [f"{letter}-{i:02d}" for i in range(1, capacity + 1)]


def allocate_berth(venue_id: int, slot: str) -> dict[str, Any]:
    """在指定场馆时段内挑一个空闲泊位；满位时返回失败。"""
    info = remaining_slots(venue_id, slot)
    if not info.get("ok"):
        return {"ok": False, "reason": info["reason"]}
    if info["remaining"] <= 0:
        return {
            "ok": False,
            "reason": f"{info['venue']} {slot} 泊位已满（上限 {info['capacity']}）",
            "remaining": info,
        }
    capacity = info["capacity"]
    occupied = occupied_berths(venue_id, slot)
    for name in _berth_names(venue_id, capacity):
        if name not in occupied:
            return {"ok": True, "berth": name, "remaining": info}
    return {
        "ok": False,
        "reason": f"{info['venue']} {slot} 无可用泊位编号",
        "remaining": info,
    }


def _next_receipt_no() -> str:
    existing = [b.get("回执编号", "") for b in _bookings()]
    nums = [int(str(n).split("-")[-1]) for n in existing
            if str(n).startswith(f"{RECEIPT_PREFIX}-") and str(n).split("-")[-1].isdigit()]
    return f"{RECEIPT_PREFIX}-{max(nums, default=0) + 1:04d}"


def _vehicle_label(transport_id: int) -> tuple[str, str]:
    transport = store.find("transport", transport_id)
    if transport is None:
        return "", ""
    plate = str(transport.get("备注说明", ""))
    # 备注形如「甲车 ... 车牌甲A-001」，提取车牌与车辆代号
    plate_no = plate.split("车牌")[-1].strip() if "车牌" in plate else ""
    return plate_no, str(transport.get("展品名称", ""))


def _deactivate(booking: dict[str, Any], reason: str) -> None:
    """把旧预约作废（改签后同一车辆只留一个可用时段）。"""
    booking["active"] = False
    booking["status"] = STATUS_REBOOKED
    booking["备注说明"] = f"{booking.get('备注说明', '')}｜{reason}".strip("｜")


def _insert_booking(
    transport_id: int, venue_id: int, slot: str, berth: str,
    receipt_type: str, remark: str,
) -> dict[str, Any]:
    plate, exhibit = _vehicle_label(transport_id)
    venue = store.find("venue", venue_id) or {}
    booking = {
        "id": store.next_id("berth_booking"),
        "status": STATUS_BOOKED,
        "active": True,
        "transport_id": transport_id,
        "车牌": plate,
        "venue_id": venue_id,
        "场馆名称": venue.get("场馆名称", ""),
        "预约时段": slot,
        "泊位编号": berth,
        "回执编号": _next_receipt_no(),
        "回执类型": receipt_type,
        "核销时刻": "",
        "备注说明": remark,
    }
    _bookings().append(booking)
    store.event_log.record(
        module="berth_booking",
        entry_id=booking["id"],
        action=receipt_type,
        after=copy.deepcopy(booking),
        extra={
            "transport_id": transport_id,
            "venue_id": venue_id,
            "slot": slot,
            "berth": berth,
            "receipt": booking["回执编号"],
            "exhibit": exhibit,
        },
    )
    return booking


# ---------- 冲突检测（泊位维度） ----------

def detect_berth_conflicts() -> list[dict[str, Any]]:
    """检测同一场馆同一时段到场车次超过泊位上限的冲突。

    判定标准按场馆实际泊位上限分别计算；只统计仍占用泊位的记录
    （预约 + 已核销），已改签记录不再占位。
    """
    conflicts: list[dict[str, Any]] = []
    venues = {int(v.get("id", 0)): v for v in _venues()}
    grouped: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for booking in _bookings():
        if booking.get("status") not in OCCUPYING_STATUSES:
            continue
        key = (int(booking.get("venue_id", 0)), str(booking.get("预约时段", "")))
        grouped.setdefault(key, []).append(booking)

    for (venue_id, slot), rows in sorted(grouped.items()):
        capacity = venue_capacity(venue_id)
        if capacity is None:
            continue
        if len(rows) > capacity:
            venue = venues.get(venue_id, {})
            conflicts.append({
                "type": "berth_over_capacity",
                "venue_id": venue_id,
                "venue": venue.get("场馆名称", ""),
                "slot": slot,
                "capacity": capacity,
                "arrived_vehicles": len(rows),
                "transport_ids": [r.get("transport_id") for r in rows],
                "berths": sorted({str(r.get("泊位编号")) for r in rows if r.get("泊位编号")}),
                "conflict": (
                    f"{venue.get('场馆名称', venue_id)} {slot} 到场/预约车次 {len(rows)} "
                    f"超过泊位上限 {capacity}"
                ),
            })
    return conflicts


# ---------- 到场入场（办理入场回执） ----------

def check_in(transport_id: int, venue_id: int, slot: str) -> dict[str, Any]:
    """现场车辆到场入场：在目标场馆时段泊位上限内分配实际泊位并核销回执。

    - 已核销车辆不能重新入队；
    - 满位时拒绝并返回当前占用车辆，提示先改签；
    - 成功时回执关联实际占用泊位，车辆状态置为已核销。
    """
    transport = store.find("transport", transport_id)
    if transport is None:
        return {"ok": False, "reason": f"运输单 {transport_id} 不存在"}
    venue = store.find("venue", venue_id)
    if venue is None:
        return {"ok": False, "reason": f"场馆 {venue_id} 不存在"}

    if is_checked_in(transport_id):
        return {"ok": False, "reason": "车辆已核销完成卸货，不能重新入队",
                "code": "already_checked_in"}

    allocation = allocate_berth(venue_id, slot)
    if not allocation["ok"]:
        holders = [
            {
                "transport_id": b.get("transport_id"),
                "plate": b.get("车牌", ""),
                "berth": b.get("泊位编号", ""),
                "status": b.get("status", ""),
                "receipt": b.get("回执编号", ""),
            }
            for b in _bookings()
            if str(b.get("venue_id")) == str(venue_id)
            and str(b.get("预约时段")) == str(slot)
            and b.get("status") in OCCUPYING_STATUSES
        ]
        return {
            "ok": False,
            "reason": allocation["reason"],
            "code": "berth_full",
            "remaining": allocation["remaining"],
            "holders": holders,
        }

    # 该车已有预约（无论预约的是哪个场馆/时段），入场后旧预约一律失效，
    # 保证同一车辆只留一个可用时段。
    previous = active_booking_for_vehicle(transport_id)
    if previous is not None:
        _deactivate(previous, f"车辆 {slot} 现场入场，原预约作废")

    berth = allocation["berth"]
    booking = _insert_booking(
        transport_id, venue_id, slot, berth,
        receipt_type="入场回执",
        remark=f"{transport.get('展品名称', '')} 现场到场入场",
    )
    booking["status"] = STATUS_CHECKED_IN
    booking["active"] = False
    booking["核销时刻"] = slot
    store.event_log.record(
        module="berth_booking",
        entry_id=booking["id"],
        action="入场核销",
        after=copy.deepcopy(booking),
        extra={"transport_id": transport_id, "venue_id": venue_id,
               "slot": slot, "berth": berth, "receipt": booking["回执编号"]},
    )
    store.rebuild_indices()
    return {
        "ok": True,
        "reason": f"入场成功，占用 {venue.get('场馆名称', '')} 泊位 {berth}",
        "receipt": {
            "receipt_no": booking["回执编号"],
            "transport_id": transport_id,
            "venue_id": venue_id,
            "venue": booking["场馆名称"],
            "slot": slot,
            "berth": berth,
            "status": STATUS_CHECKED_IN,
        },
        "remaining_after": remaining_slots(venue_id, slot),
    }


# ---------- 改签回执 ----------

def rebook(transport_id: int, venue_id: int, slot: str) -> dict[str, Any]:
    """为预约车辆办理改签：在目标场馆时段泊位上限内重新分配泊位。

    - 已核销车辆不能改签/重新入队；
    - 目标时段满位则拒绝；
    - 改签成功后旧预约标记为已改签，同一车辆只保留一个可用时段；
    - 新回执关联实际占用泊位。
    """
    transport = store.find("transport", transport_id)
    if transport is None:
        return {"ok": False, "reason": f"运输单 {transport_id} 不存在"}
    venue = store.find("venue", venue_id)
    if venue is None:
        return {"ok": False, "reason": f"场馆 {venue_id} 不存在"}

    if is_checked_in(transport_id):
        return {"ok": False, "reason": "车辆已核销完成卸货，不能重新入队或改签",
                "code": "already_checked_in"}

    previous = active_booking_for_vehicle(transport_id)
    if previous is None:
        return {"ok": False, "reason": "车辆没有可用预约，无法改签",
                "code": "no_active_booking"}

    # 同馆同时段改签没有意义
    if str(previous.get("venue_id")) == str(venue_id) and \
            str(previous.get("预约时段")) == str(slot):
        return {"ok": False,
                "reason": "新时段与原预约完全相同，无需改签",
                "code": "same_slot"}

    allocation = allocate_berth(venue_id, slot)
    if not allocation["ok"]:
        return {"ok": False, "reason": allocation["reason"],
                "code": "berth_full", "remaining": allocation["remaining"]}

    old_snapshot = copy.deepcopy(previous)
    _deactivate(previous, f"改签至 {venue.get('场馆名称', '')} {slot}")
    berth = allocation["berth"]
    booking = _insert_booking(
        transport_id, venue_id, slot, berth,
        receipt_type="改签回执",
        remark=(f"由 {old_snapshot.get('场馆名称')} {old_snapshot.get('预约时段')} "
                f"泊位 {old_snapshot.get('泊位编号')} 改签而来"),
    )
    store.rebuild_indices()
    return {
        "ok": True,
        "reason": (f"改签成功：{old_snapshot.get('场馆名称')} {old_snapshot.get('预约时段')} "
                   f"→ {venue.get('场馆名称', '')} {slot}，新泊位 {berth}"),
        "old_booking": {
            "receipt_no": old_snapshot.get("回执编号"),
            "venue": old_snapshot.get("场馆名称"),
            "slot": old_snapshot.get("预约时段"),
            "berth": old_snapshot.get("泊位编号"),
            "status": STATUS_REBOOKED,
        },
        "receipt": {
            "receipt_no": booking["回执编号"],
            "transport_id": transport_id,
            "venue_id": venue_id,
            "venue": booking["场馆名称"],
            "slot": slot,
            "berth": berth,
            "status": STATUS_BOOKED,
        },
        "remaining_after": remaining_slots(venue_id, slot),
    }


def vehicle_timeline(transport_id: int) -> dict[str, Any]:
    """查询车辆的预约/改签/核销轨迹，并确认当前只有一个可用时段。"""
    transport = store.find("transport", transport_id)
    if transport is None:
        return {"ok": False, "reason": f"运输单 {transport_id} 不存在"}
    history = sorted(bookings_for_vehicle(transport_id), key=lambda b: int(b.get("id", 0)))
    active = active_booking_for_vehicle(transport_id)
    return {
        "ok": True,
        "transport_id": transport_id,
        "exhibit": transport.get("展品名称", ""),
        "checked_in": is_checked_in(transport_id),
        "active_count": 1 if active else 0,
        "active_booking": active,
        "history": history,
    }
