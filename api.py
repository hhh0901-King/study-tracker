# -*- coding: utf-8 -*-
"""
study-tracker  后端接口（API 层）
==================================

分层说明：
    api.py    只管"收请求、改状态、返回 JSON"
    db.py     只管跟数据库打交道（唯一直接碰数据库的文件）
    runtime.py 只管计时状态的持久化（心跳 / 恢复）
    config.py 只管用户设置
    agent.py  管 AI 智能体（多工具协作）

【这一版新增的功能（按用户需求）】
    ① 自动保存：开始/暂停/继续时写存档；按设置的间隔更新心跳；
       程序重启后能恢复未结束的计时，并让用户选"继续"还是"结束并保存"
    ② 历史查询：按日期查、单条增删改
    ③ 设置：主题 / 心跳间隔 / 诊断天数 / 显示格式 / 模型
    ④ 跨零点按天切分（保存时自动拆）
    ⑤ 数据导出（CSV）、数据库备份
"""

import csv
import io
import os
import shutil
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

import config
import db
import runtime

router = APIRouter()

# ---------- 状态常量 ----------
STATE_READY = "ready"
STATE_RUNNING = "running"
STATE_PAUSED = "paused"
STATE_FINISHED = "finished"

STATE_CN = {
    STATE_READY: "待开始",
    STATE_RUNNING: "学习中",
    STATE_PAUSED: "暂停中",
    STATE_FINISHED: "已结束",
}

# ---------- 当前的计时状态（内存里）----------
current = {
    "state": STATE_READY,
    "subject": None,
    "start": None,
    "pause_at": None,
    "paused_total": 0.0,
    "begun_at": None,
}

# ---------- 恢复相关 ----------
# 程序启动时如果发现上次有没结束的计时，先挂在这里，等用户决定怎么处理
pending_recovery = None      # {"subject":.., "begun_at":.., "last_seen":.., "state":..}
_last_heartbeat_at = None    # 上次写心跳的时间（给心跳节流用）


def _try_restore_on_import():
    """
    服务启动时自动跑一次：看有没有"上次没结束的计时"。
    注意：这里只读取并挂起，不自动改数据库 —— 要让用户决定。
    """
    global pending_recovery
    state, last_seen = runtime.load()
    if not state:
        return
    if state.get("state") not in (STATE_RUNNING, STATE_PAUSED):
        # 存档里的状态不是"进行中"，说明是脏数据，直接清掉
        runtime.clear()
        return
    if state.get("begun_at") is None:
        runtime.clear()
        return

    pending_recovery = {
        "subject": state.get("subject"),
        "state": state.get("state"),
        # start 是"扣掉暂停后的有效计时起点"，恢复时必须用它来算时长
        "start": state.get("start"),
        "begun_at": state.get("begun_at"),
        "last_seen": last_seen or datetime.now(),
        "paused_total": state.get("paused_total") or 0.0,
    }


_try_restore_on_import()


# ---------- 请求体 ----------
class StartRequest(BaseModel):
    subject: str = ""


class SettingsRequest(BaseModel):
    theme: str = None
    heartbeat: int = None
    diagnosis_days: int = None
    time_format: str = None
    model: str = None


class SessionRequest(BaseModel):
    """新增/修改记录用"""
    subject: str
    start_time: str
    end_time: str
    duration_sec: float = None      # 不传就按 结束-开始 自动算
    paused_sec: float = 0.0


# ---------- 工具函数 ----------

def _now():
    return datetime.now()


def _now_text():
    return _now().strftime("%H:%M:%S")


def _fmt_duration(seconds):
    """秒数 -> 人话，例如 3725 -> '1小时2分5秒'"""
    seconds = int(seconds)
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60

    parts = []
    if hours > 0:
        parts.append(f"{hours}小时")
    if minutes > 0:
        parts.append(f"{minutes}分")
    parts.append(f"{secs}秒")
    return "".join(parts)


def _elapsed():
    """当前这段学习真实学了多久（扣掉暂停）"""
    if current["start"] is None:
        return 0.0
    if current["state"] == STATE_PAUSED and current["pause_at"] is not None:
        endpoint = current["pause_at"]
    else:
        endpoint = _now()
    return (endpoint - current["start"]).total_seconds() - current["paused_total"]


def _today():
    return _now().strftime("%Y-%m-%d")


def _persist():
    """
    把当前状态写进存档（自动保存）。
    每次开始/暂停/继续都调一次，程序意外退出也能恢复。
    """
    global _last_heartbeat_at
    runtime.save(current)
    _last_heartbeat_at = _now()


def _maybe_heartbeat():
    """
    心跳节流：按设置里的间隔写存档，而不是每次请求都写（省电、少写磁盘）。
    """
    global _last_heartbeat_at
    if current["state"] not in (STATE_RUNNING, STATE_PAUSED):
        return
    interval = config.load().get("heartbeat", 300)
    now = _now()
    if _last_heartbeat_at is None or (now - _last_heartbeat_at).total_seconds() >= interval:
        runtime.save(current)
        _last_heartbeat_at = now


def _reset_current():
    current["state"] = STATE_READY
    current["subject"] = None
    current["start"] = None
    current["pause_at"] = None
    current["paused_total"] = 0.0
    current["begun_at"] = None


def _row_to_item(row):
    """数据库行 -> 前端好用的字典"""
    return {
        "id": row["id"],
        "subject": row["subject"],
        "date": row["start_time"][:10],
        "start_time": row["start_time"],
        "end_time": row["end_time"],
        "start": row["start_time"][11:16],
        "end": row["end_time"][11:16],
        "duration": _fmt_duration(row["duration_sec"]),
        "duration_sec": row["duration_sec"],
        "paused": _fmt_duration(row["paused_sec"]),
        "paused_sec": row["paused_sec"],
    }


def _day_summary(date_text):
    """某一天的数据汇总（记录 + 科目占比 + 时段分布）"""
    rows = db.load_sessions_by_date(date_text)

    by_subject = {}
    items = []
    for row in rows:
        seconds = row["duration_sec"]
        by_subject[row["subject"]] = by_subject.get(row["subject"], 0.0) + seconds
        items.append(_row_to_item(row))

    return {
        "date": date_text,
        "sessions": len(rows),
        "total_sec": sum(r["duration_sec"] for r in rows),
        "by_subject": by_subject,
        "items": items,
        "hourly": _hour_distribution_from(rows),
    }


def _split_by_hour(start_text, end_text, duration_sec):
    """
    把一段学习按小时切片，返回 [(hour, seconds), ...]。
    时长按"在该小时里待的时间占比"分配。

    为什么要这么做（需求⑤）：
        一小时只有 60 分钟。如果 14:00 开始学了 114 分钟，全部算给 14 点的话，
        柱子上会出现 114 分钟这个不可能的数字。
        正确做法：14 点 60 分钟，15 点 54 分钟。
    """
    fmt = "%Y-%m-%d %H:%M:%S"
    try:
        start = datetime.strptime(start_text, fmt)
        end = datetime.strptime(end_text, fmt)
    except Exception:
        return []

    total_span = (end - start).total_seconds()
    if total_span <= 0:
        # 异常数据（结束早于开始）：全给开始那个小时，至少不崩
        return [(start.hour, float(duration_sec))]

    result = []
    cursor = start
    while cursor < end:
        hour_end = cursor.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        seg_end = min(hour_end, end)
        span = (seg_end - cursor).total_seconds()
        ratio = span / total_span
        result.append((cursor.hour, float(duration_sec) * ratio))
        cursor = seg_end
    return result


def _hour_distribution_from(rows):
    """
    按小时分桶，给柱状图用。
    **按实际时间切分**（不是按开始时间整段归属），所以每个柱子最多 60 分钟。
    """
    buckets = {}
    for row in rows:
        for hour, sec in _split_by_hour(row["start_time"], row["end_time"], row["duration_sec"]):
            buckets[hour] = buckets.get(hour, 0.0) + sec

    if not buckets:
        return {"hours": [], "peak_hour": None, "peak_sec": 0}

    first = min(buckets)
    last = max(buckets)
    if last - first > 18:
        first = max(0, last - 17)

    hours = []
    for h in range(first, last + 1):
        sec = buckets.get(h, 0.0)
        hours.append({
            "hour": h,
            "label": f"{h}:00",
            "sec": sec,
            "minutes": round(sec / 60),
            "text": _fmt_duration(sec) if sec > 0 else "",
        })

    peak_hour = max(buckets, key=buckets.get)
    return {"hours": hours, "peak_hour": peak_hour, "peak_sec": buckets[peak_hour]}


def _recovery_payload():
    """把"发现未结束的计时"这件事告诉前端"""
    if not pending_recovery:
        return None
    begun = pending_recovery["begun_at"]
    last_seen = pending_recovery["last_seen"]
    learned = (last_seen - begun).total_seconds() - pending_recovery["paused_total"]
    return {
        "subject": pending_recovery["subject"],
        "begun_at": begun.strftime("%Y-%m-%d %H:%M:%S"),
        "last_seen": last_seen.strftime("%Y-%m-%d %H:%M:%S"),
        "learned_sec": max(0.0, learned),
        "learned_text": _fmt_duration(max(0.0, learned)),
    }


def _state_payload():
    """组装返回给前端的完整状态"""
    _maybe_heartbeat()
    today = _today()
    return {
        "state": current["state"],
        "state_cn": STATE_CN[current["state"]],
        "subject": current["subject"],
        "elapsed": _elapsed(),
        "elapsed_text": _fmt_duration(_elapsed()),
        "paused_total": current["paused_total"],
        "begun_at": current["begun_at"].strftime("%H:%M:%S") if current["begun_at"] else None,
        "server_time": _now_text(),
        "today": _day_summary(today),
        "hourly": _hour_distribution_from(db.load_sessions_by_date(today)),
        "total_records": db.count_all(),
        "settings": config.load(),
        "recovery": _recovery_payload(),
    }


# ==================== 计时接口 ====================

@router.get("/api/state")
def get_state():
    """前端定时调用，用来刷新界面（顺便做心跳）"""
    return _state_payload()


@router.post("/api/start")
def start(req: StartRequest):
    if current["state"] in (STATE_RUNNING, STATE_PAUSED):
        raise HTTPException(
            status_code=409,
            detail=f"当前还有一段「{current['subject']}」正在进行中，请先结束它。",
        )

    subject = (req.subject or "").strip() or "未命名科目"

    if current["state"] != STATE_READY or current["subject"] != subject:
        _reset_current()
        current["subject"] = subject

    current["start"] = _now()
    current["begun_at"] = current["start"]
    current["state"] = STATE_RUNNING
    _persist()                     # 自动保存
    return _state_payload()


@router.post("/api/pause")
def pause():
    if current["state"] != STATE_RUNNING:
        raise HTTPException(status_code=409, detail="当前不在计时中，无法暂停。")
    current["pause_at"] = _now()
    current["state"] = STATE_PAUSED
    _persist()
    return _state_payload()


@router.post("/api/resume")
def resume():
    if current["state"] != STATE_PAUSED:
        raise HTTPException(status_code=409, detail="当前不在暂停中，无法继续。")
    gap = (_now() - current["pause_at"]).total_seconds()
    current["paused_total"] += gap
    current["pause_at"] = None
    current["state"] = STATE_RUNNING
    _persist()
    return _state_payload()


def _finish_at(end_time):
    """把当前这段存进数据库（内部用）。end_time 是 datetime。"""
    seconds = _elapsed_at(end_time)
    ids = db.save_session_split(
        subject=current["subject"],
        start_time=current["begun_at"].strftime("%Y-%m-%d %H:%M:%S"),
        end_time=end_time.strftime("%Y-%m-%d %H:%M:%S"),
        duration_sec=seconds,
        paused_sec=current["paused_total"],
    )
    subject = current["subject"]
    current["state"] = STATE_FINISHED
    current["start"] = None
    current["pause_at"] = None
    runtime.clear()                # 存档可以删了
    return subject, seconds, ids


def _elapsed_at(end_time):
    """算到指定时刻为止的净学习时长"""
    if current["start"] is None:
        return 0.0
    endpoint = current["pause_at"] if current["state"] == STATE_PAUSED and current["pause_at"] else end_time
    return max(0.0, (endpoint - current["start"]).total_seconds() - current["paused_total"])


@router.post("/api/finish")
def finish():
    """结束这段学习 -> 存进数据库（跨零点会自动按天拆开）"""
    if current["state"] not in (STATE_RUNNING, STATE_PAUSED):
        raise HTTPException(status_code=409, detail="当前没有正在进行的计时。")

    subject, seconds, ids = _finish_at(_now())
    payload = _state_payload()
    payload["saved_id"] = ids[0] if ids else None
    payload["saved_ids"] = ids
    payload["saved_subject"] = subject
    payload["saved_duration"] = _fmt_duration(seconds)
    payload["split_count"] = len(ids)
    return payload


# ==================== 恢复接口（需求①）====================

@router.post("/api/recover/continue")
def recover_continue():
    """
    用户选择"继续计时"：
    保留之前已经学的时间，把"程序关闭期间"算成暂停，从现在接着算。
    """
    global pending_recovery
    if not pending_recovery:
        raise HTTPException(status_code=404, detail="没有需要恢复的计时。")

    now = _now()
    start = pending_recovery["start"] or pending_recovery["begun_at"]

    _reset_current()
    current["subject"] = pending_recovery["subject"]
    current["begun_at"] = pending_recovery["begun_at"]
    current["start"] = start
    # 关键：把"关闭期间"加进暂停里，这样它不会被算成学习时间，
    # 而关闭之前学的那段时间依然保留。
    gap = max(0.0, (now - pending_recovery["last_seen"]).total_seconds())
    current["paused_total"] = pending_recovery["paused_total"] + gap
    current["state"] = STATE_RUNNING
    current["pause_at"] = None

    pending_recovery = None
    _persist()
    return _state_payload()


@router.post("/api/recover/finish")
def recover_finish():
    """
    用户选择"结束并保存"：
    结束时间 = 最后一次心跳时间（约等于程序关闭时间），
    开始时间 = 存档里的原始起点，这样中间学的时间不会丢。
    """
    global pending_recovery
    if not pending_recovery:
        raise HTTPException(status_code=404, detail="没有需要恢复的计时。")

    start = pending_recovery["start"] or pending_recovery["begun_at"]

    _reset_current()
    current["subject"] = pending_recovery["subject"]
    current["begun_at"] = pending_recovery["begun_at"]
    current["start"] = start
    current["paused_total"] = pending_recovery["paused_total"]
    current["state"] = STATE_RUNNING
    current["pause_at"] = None

    subject, seconds, ids = _finish_at(pending_recovery["last_seen"])
    pending_recovery = None

    payload = _state_payload()
    payload["saved_id"] = ids[0] if ids else None
    payload["saved_ids"] = ids
    payload["saved_subject"] = subject
    payload["saved_duration"] = _fmt_duration(seconds)
    return payload


@router.post("/api/recover/discard")
def recover_discard():
    """用户选择"放弃这段"（不保存）"""
    global pending_recovery
    pending_recovery = None
    runtime.clear()
    return {"ok": True}


# ==================== 历史查询接口（需求②⑧）====================

@router.get("/api/dates")
def get_dates():
    """所有有记录的日期（新的在前），给日期选择下拉用"""
    return {"dates": db.list_dates(), "today": _today()}


@router.get("/api/day")
def get_day(date: str = ""):
    """某一天的完整数据：记录列表 + 科目占比 + 时段分布"""
    target = (date or "").strip() or _today()
    return _day_summary(target)


@router.get("/api/subjects")
def get_subjects():
    """
    返回"用过的科目"，按使用次数从多到少。
    给前端输入框做下拉提示 —— 避免 python / Python / py 被当成三个不同科目。
    """
    conn = db.get_connection()
    try:
        rows = conn.execute(
            """
            SELECT subject, COUNT(*) AS n, SUM(duration_sec) AS sec
            FROM sessions
            WHERE subject IS NOT NULL AND subject != ''
            GROUP BY subject
            ORDER BY n DESC, sec DESC
            """
        ).fetchall()
    finally:
        conn.close()
    return {"subjects": [r["subject"] for r in rows]}


@router.get("/api/history")
def get_history(limit: int = 20):
    """最近的学习记录"""
    conn = db.get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM sessions ORDER BY start_time DESC LIMIT ?", (limit,)
        ).fetchall()
    finally:
        conn.close()
    return {"items": [_row_to_item(r) for r in rows], "count": len(rows)}


@router.get("/api/stats/subjects")
def get_subject_stats(date: str = ""):
    """按科目汇总（饼图数据）"""
    target_date = date.strip() or _today()
    rows = db.load_sessions_by_date(target_date)

    seconds_by_subject = {}
    for row in rows:
        seconds_by_subject[row["subject"]] = (
            seconds_by_subject.get(row["subject"], 0.0) + row["duration_sec"]
        )

    total = sum(seconds_by_subject.values())
    ordered = sorted(seconds_by_subject.items(), key=lambda kv: kv[1], reverse=True)

    subjects = []
    for index, (name, seconds) in enumerate(ordered):
        subjects.append({
            "name": name,
            "sec": seconds,
            "minutes": round(seconds / 60, 1),
            "text": _fmt_duration(seconds),
            "percent": round(seconds / total * 100, 1) if total > 0 else 0.0,
            "color_index": index,
        })

    # 修正四舍五入误差：把误差补给占比最大的那一项
    if subjects and total > 0:
        others = sum(s["percent"] for s in subjects[1:])
        subjects[0]["percent"] = round(100.0 - others, 1)

    return {
        "date": target_date,
        "total_sec": total,
        "total_text": _fmt_duration(total) if total > 0 else "0秒",
        "session_count": len(rows),
        "subjects": subjects,
    }


def _validate_times(start_text, end_text):
    """
    校验时间（需求④）：结束必须晚于开始。

    前端也会校验（提前给用户提示），但这里才是**最后一道防线** ——
    前端可以绕过（改请求、用 curl），后端不能。
    之前就吃过亏：一条 16:19 -> 15:53 的记录被静默存成了 0 秒。
    """
    fmt = "%Y-%m-%d %H:%M:%S"
    try:
        s = datetime.strptime(start_text, fmt)
        e = datetime.strptime(end_text, fmt)
    except Exception:
        raise HTTPException(status_code=400, detail="时间格式不对，应形如 2026-10-28 16:19:00")

    if e <= s:
        raise HTTPException(
            status_code=400,
            detail=f"结束时间（{end_text}）不能早于开始时间（{start_text}），请检查后再保存。",
        )


def _auto_duration(start_text, end_text, paused_sec):
    """按开始/结束时间自动算时长（把暂停减掉）"""
    try:
        s = datetime.strptime(start_text, "%Y-%m-%d %H:%M:%S")
        e = datetime.strptime(end_text, "%Y-%m-%d %H:%M:%S")
    except Exception:
        return 0.0
    return max(0.0, (e - s).total_seconds() - float(paused_sec or 0))


@router.post("/api/sessions")
def create_session(req: SessionRequest):
    """新增一条记录（用于"完全忘了开计时器"的补录）"""
    _validate_times(req.start_time, req.end_time)

    subject = (req.subject or "").strip() or "未命名科目"
    duration = req.duration_sec
    if duration is None:
        duration = _auto_duration(req.start_time, req.end_time, req.paused_sec)

    ids = db.save_session_split(
        subject=subject,
        start_time=req.start_time,
        end_time=req.end_time,
        duration_sec=duration,
        paused_sec=req.paused_sec or 0.0,
    )
    return {"ok": True, "ids": ids, "split_count": len(ids)}


@router.put("/api/sessions/{sid}")
def update_session(sid: int, req: SessionRequest):
    """修改一条记录（改时间、科目等）"""
    if not db.get_session(sid):
        raise HTTPException(status_code=404, detail="没有这条记录。")

    _validate_times(req.start_time, req.end_time)

    subject = (req.subject or "").strip() or "未命名科目"
    duration = req.duration_sec
    if duration is None:
        duration = _auto_duration(req.start_time, req.end_time, req.paused_sec)

    ok = db.update_session(
        sid,
        subject=subject,
        start_time=req.start_time,
        end_time=req.end_time,
        duration_sec=duration,
        paused_sec=req.paused_sec or 0.0,
    )
    return {"ok": ok}


@router.delete("/api/sessions/{sid}")
def delete_session(sid: int):
    """删除一条记录"""
    if not db.delete_session(sid):
        raise HTTPException(status_code=404, detail="没有这条记录。")
    return {"ok": True}


# ==================== 设置接口（需求⑦）====================

@router.get("/api/settings")
def get_settings():
    return config.load()


@router.post("/api/settings")
def set_settings(req: SettingsRequest):
    """保存设置（只接受合法的键和取值，非法值会被忽略）"""
    payload = {k: v for k, v in req.dict().items() if v is not None}
    return config.save(payload)


# ==================== 导出 / 备份（需求⑦）====================

@router.get("/api/export/csv")
def export_csv():
    """把所有学习记录导出成 CSV（Excel 能直接打开）"""
    conn = db.get_connection()
    try:
        rows = conn.execute("SELECT * FROM sessions ORDER BY start_time").fetchall()
    finally:
        conn.close()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["编号", "科目", "开始时间", "结束时间", "学习秒数", "学习分钟", "暂停秒数"])
    for r in rows:
        writer.writerow([
            r["id"], r["subject"], r["start_time"], r["end_time"],
            round(r["duration_sec"], 1), round(r["duration_sec"] / 60, 1),
            round(r["paused_sec"], 1),
        ])

    # 加 BOM，这样 Excel 打开中文不会乱码
    content = "\ufeff" + buf.getvalue()
    return PlainTextResponse(
        content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="study_records.csv"'},
    )


@router.post("/api/backup")
def backup_db():
    """备份数据库到 data/backups/ 下（文件名带时间戳）"""
    backup_dir = os.path.join(db.DATA_DIR, "backups")
    os.makedirs(backup_dir, exist_ok=True)
    stamp = _now().strftime("%Y%m%d_%H%M%S")
    target = os.path.join(backup_dir, f"study_{stamp}.db")
    shutil.copy2(db.DB_PATH, target)
    return {"ok": True, "file": os.path.basename(target), "dir": backup_dir}


@router.get("/api/backups")
def list_backups():
    """列出已有的备份"""
    backup_dir = os.path.join(db.DATA_DIR, "backups")
    if not os.path.isdir(backup_dir):
        return {"items": []}
    items = []
    for name in sorted(os.listdir(backup_dir), reverse=True):
        if name.endswith(".db"):
            p = os.path.join(backup_dir, name)
            items.append({
                "file": name,
                "size_kb": round(os.path.getsize(p) / 1024, 1),
                "time": datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y-%m-%d %H:%M:%S"),
            })
    return {"items": items}


# ==================== AI 诊断 ====================

@router.post("/api/diagnosis")
def get_diagnosis(days: int = 0):
    """
    让 AI 智能体分析学习数据，给出学习诊断。
    天数不传时用设置里的默认值。
    """
    if days <= 0:
        days = config.load().get("diagnosis_days", 7)
    if days < 1 or days > 365:
        raise HTTPException(status_code=400, detail="天数需要在 1 到 365 之间")

    try:
        import agent
    except ImportError as e:
        raise HTTPException(status_code=500, detail=f"智能体模块加载失败：{e}")

    try:
        result = agent.run_diagnosis_agent(days=days)
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"智能体执行出错：{type(e).__name__} {e}")

    if not result.get("ok"):
        raise HTTPException(status_code=502, detail=result.get("error", "智能体没能给出结论"))

    today = _now().date()
    start = today - timedelta(days=days - 1)

    return {
        "ok": True,
        "days": days,
        "range": f"{start.isoformat()} 至 {today.isoformat()}",
        "answer": result["answer"],
        "model": result.get("model"),
        "rounds": result.get("rounds"),
        "tool_calls": result.get("tool_calls"),
        "steps": result.get("steps", []),
    }


# ==================== 趋势分析（折线图，需求⑥）====================

@router.get("/api/trend")
def get_trend(start: str = "", end: str = ""):
    """
    按日期范围返回"每天的学习时长"，给折线图用。
    没有记录的天会补 0 —— 这样折线是连续的，不会断成几截。
    """
    today = _now().date()
    try:
        end_date = today if not end else datetime.strptime(end, "%Y-%m-%d").date()
        start_date = (today - timedelta(days=6)) if not start else datetime.strptime(start, "%Y-%m-%d").date()
    except Exception:
        raise HTTPException(status_code=400, detail="日期格式不对，应形如 2026-10-28")

    if start_date > end_date:
        raise HTTPException(status_code=400, detail="开始日期不能晚于结束日期")
    if (end_date - start_date).days > 365:
        raise HTTPException(status_code=400, detail="范围太大，最多 365 天")

    rows = db.load_range(str(start_date), str(end_date))
    by_day = {}
    for r in rows:
        d = r["start_time"][:10]
        by_day[d] = by_day.get(d, 0.0) + r["duration_sec"]

    days = []
    cursor = start_date
    while cursor <= end_date:
        d = str(cursor)
        sec = by_day.get(d, 0.0)
        days.append({
            "date": d,
            "sec": sec,
            "minutes": round(sec / 60),
            "text": _fmt_duration(sec) if sec > 0 else "",
        })
        cursor += timedelta(days=1)

    total = sum(x["sec"] for x in days)
    return {
        "start": str(start_date),
        "end": str(end_date),
        "days": days,
        "total_sec": total,
        "total_text": _fmt_duration(total) if total > 0 else "0秒",
        "avg_sec": total / len(days) if days else 0,
        "active_days": sum(1 for x in days if x["sec"] > 0),
    }


# ==================== AI 复盘对话（需求①）====================

class ChatRequest(BaseModel):
    message: str = ""


@router.get("/api/chat")
def get_chat():
    """读最近的对话记录（最多 20 条）"""
    rows = db.load_chat()
    return {
        "messages": [
            {"role": r["role"], "content": r["content"], "time": r["created_at"]}
            for r in rows
        ],
        "keep": db.CHAT_KEEP,
    }


@router.post("/api/chat")
def post_chat(req: ChatRequest):
    """
    发一条消息，AI 回复。
    对话存数据库，只保留最近 20 条（方案 B）。
    """
    text = (req.message or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="消息不能为空")
    if len(text) > 1000:
        raise HTTPException(status_code=400, detail="消息太长（最多 1000 字）")

    db.save_chat("user", text)          # 先存用户这条

    try:
        import agent
    except ImportError as e:
        raise HTTPException(status_code=500, detail=f"智能体模块加载失败：{e}")

    history = [{"role": r["role"], "content": r["content"]} for r in db.load_chat()]

    try:
        result = agent.run_chat_agent(history)
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"智能体执行出错：{type(e).__name__} {e}")

    if not result.get("ok"):
        raise HTTPException(status_code=502, detail=result.get("error", "AI 没有回复"))

    reply = result["answer"]
    db.save_chat("assistant", reply)

    return {
        "ok": True,
        "reply": reply,
        "model": result.get("model"),
        "tool_calls": result.get("tool_calls"),
        "steps": result.get("steps", []),
    }


@router.delete("/api/chat")
def delete_chat():
    """清空对话"""
    db.clear_chat()
    return {"ok": True}
