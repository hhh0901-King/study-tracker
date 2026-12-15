# -*- coding: utf-8 -*-
"""
study-tracker  M2：数据库层
============================

这个文件只干一件事：跟数据库打交道。
"跟数据库打交道"的代码单独放一个文件，好处是：
    - 以后想做网页版（M3），网页和命令行可以共用这些函数
    - 想换数据库（比如换成 MySQL），只改这一个文件

关于 SQLite：
    它是 Python 自带的数据库，不用安装、不用启动服务、不用配账号密码。
    整个数据库就是一个文件（我们把它放在 data/study.db）。
    对你这个单机项目完全够用，而且零运维成本 —— 这是选它的理由，面试可以讲。
"""

import os
import sqlite3
from datetime import datetime, timedelta

# 数据库文件的路径：放在项目目录下的 data/study.db
# __file__ 是"当前这个 py 文件自己的路径"，这样无论你在哪个目录运行，它都能找对地方
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "study.db")


def get_connection():
    """
    打开数据库连接。
    sqlite3.connect(路径) 时，如果文件不存在，它会自动创建 —— 不用你手动建库。
    """
    os.makedirs(DATA_DIR, exist_ok=True)     # 确保 data 文件夹存在
    conn = sqlite3.connect(DB_PATH)
    # 这一行让查询结果可以按"列名"取值，例如 row["subject"]，而不是 row[1]
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """建表。如果表已经存在就什么都不做（IF NOT EXISTS 的作用）"""
    conn = get_connection()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                subject       TEXT    NOT NULL,
                start_time    TEXT    NOT NULL,
                end_time      TEXT    NOT NULL,
                duration_sec  REAL    NOT NULL,
                paused_sec    REAL    NOT NULL DEFAULT 0,
                created_at    TEXT    NOT NULL
            )
        """)
        # 索引：让"按日期查"变快。
        # 现在数据量小，差别看不出来；但这是好习惯，也是面试常问的点。
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_sessions_start_time
            ON sessions (start_time)
        """)
        # 学习计划表（给 AI 的 save_study_plan 工具用）：
        # 模型生成的学习计划可以存下来，以后翻看
        conn.execute("""
            CREATE TABLE IF NOT EXISTS study_plans (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                plan        TEXT    NOT NULL,
                created_at  TEXT    NOT NULL
            )
        """)
        # AI 复盘对话表：只保留最近 20 条（用户选的方案 B）
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_messages (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                role        TEXT    NOT NULL,   -- 'user' 或 'assistant'
                content     TEXT    NOT NULL,
                created_at  TEXT    NOT NULL
            )
        """)
        conn.commit()
    finally:
        conn.close()


def save_session(subject, start_time, end_time, duration_sec, paused_sec=0.0):
    """把一段学习记录存进数据库（永久保存，关程序、关机都不会丢）"""
    conn = get_connection()
    try:
        cursor = conn.execute(
            """
            INSERT INTO sessions
                (subject, start_time, end_time, duration_sec, paused_sec, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                subject,
                start_time,
                end_time,
                round(duration_sec, 3),
                round(paused_sec, 3),
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
        conn.commit()
        return cursor.lastrowid          # 返回新记录的编号
    finally:
        conn.close()


def load_sessions_by_date(date_text):
    """
    读取某一天的所有学习记录。
    date_text 形如 '2026-09-28'。
    date(start_time) 会从 '2026-09-28 21:19:07' 里取出日期部分再比较，
    这样比用字符串前缀匹配更安全、更标准。
    """
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT * FROM sessions
            WHERE date(start_time) = ?
            ORDER BY start_time
            """,
            (date_text,),
        ).fetchall()
        return rows
    finally:
        conn.close()


def sum_by_date(date_text):
    """某天一共学了多少秒"""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT COALESCE(SUM(duration_sec), 0) AS total FROM sessions WHERE date(start_time) = ?",
            (date_text,),
        ).fetchone()
        return row["total"]
    finally:
        conn.close()


def count_all():
    """数据库里一共有多少条记录（用来验证数据真的存进去了）"""
    conn = get_connection()
    try:
        row = conn.execute("SELECT COUNT(*) AS n FROM sessions").fetchone()
        return row["n"]
    finally:
        conn.close()


# ============ 以下是"历史记录增删改"相关（给历史查询页用）============

def get_session(session_id):
    """按编号查一条记录。找不到返回 None。"""
    conn = get_connection()
    try:
        return conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    finally:
        conn.close()


def update_session(session_id, subject=None, start_time=None, end_time=None,
                   duration_sec=None, paused_sec=None):
    """
    修改一条记录。只更新传进来的字段（没传的保持原样）。
    返回 True 表示改到了，False 表示没这条记录。
    """
    fields = []
    values = []

    if subject is not None:
        fields.append("subject = ?")
        values.append(subject)
    if start_time is not None:
        fields.append("start_time = ?")
        values.append(start_time)
    if end_time is not None:
        fields.append("end_time = ?")
        values.append(end_time)
    if duration_sec is not None:
        fields.append("duration_sec = ?")
        values.append(round(float(duration_sec), 3))
    if paused_sec is not None:
        fields.append("paused_sec = ?")
        values.append(round(float(paused_sec), 3))

    if not fields:
        return False

    values.append(session_id)
    conn = get_connection()
    try:
        cursor = conn.execute(
            "UPDATE sessions SET " + ", ".join(fields) + " WHERE id = ?", values
        )
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def delete_session(session_id):
    """删除一条记录。返回 True 表示删掉了。"""
    conn = get_connection()
    try:
        cursor = conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def list_dates():
    """列出所有有记录的日期（新的在前），给"日期选择"用"""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT DISTINCT date(start_time) AS d FROM sessions ORDER BY d DESC"
        ).fetchall()
        return [row["d"] for row in rows]
    finally:
        conn.close()


def load_range(start_date, end_date):
    """按日期范围查记录（含首尾两天）"""
    conn = get_connection()
    try:
        return conn.execute(
            """
            SELECT * FROM sessions
            WHERE date(start_time) >= ? AND date(start_time) <= ?
            ORDER BY start_time
            """,
            (start_date, end_date),
        ).fetchall()
    finally:
        conn.close()


# ============ 跨零点按天切分（需求④）============

def split_by_day(start_text, end_text, duration_sec, paused_sec=0.0):
    """
    跨零点切分：把一段跨越 0 点的学习，按天拆成多条。

    时长怎么分？按"在每一天里待的时间占比"来分。
    比如 23:50 学到次日 00:30（共 40 分钟），其中学习 30 分钟：
        第一天 23:50-24:00（10 分钟）-> 学习 30 x 10/40 = 7.5 分钟
        第二天 00:00-00:30（30 分钟）-> 学习 30 x 30/40 = 22.5 分钟

    返回 [{start_time, end_time, duration_sec, paused_sec}, ...]
    没跨天就返回一条。
    """
    fmt = "%Y-%m-%d %H:%M:%S"

    try:
        start = datetime.strptime(start_text, fmt)
        end = datetime.strptime(end_text, fmt)
    except Exception:
        # 时间格式不对就不切，原样返回（不能让保存失败）
        return [{
            "start_time": start_text,
            "end_time": end_text,
            "duration_sec": float(duration_sec),
            "paused_sec": float(paused_sec),
        }]

    if start.date() == end.date() or end <= start:
        return [{
            "start_time": start_text,
            "end_time": end_text,
            "duration_sec": float(duration_sec),
            "paused_sec": float(paused_sec),
        }]

    total_span = (end - start).total_seconds()

    # 按天切成若干段
    pieces = []
    cursor = start
    while cursor.date() < end.date():
        day_end = datetime.combine(cursor.date() + timedelta(days=1), datetime.min.time())
        pieces.append((cursor, day_end))
        cursor = day_end
    pieces.append((cursor, end))

    result = []
    for seg_start, seg_end in pieces:
        span = (seg_end - seg_start).total_seconds()
        ratio = span / total_span if total_span else 0
        result.append({
            "start_time": seg_start.strftime(fmt),
            "end_time": seg_end.strftime(fmt),
            "duration_sec": round(float(duration_sec) * ratio, 3),
            "paused_sec": round(float(paused_sec) * ratio, 3),
        })
    return result


def save_session_split(subject, start_time, end_time, duration_sec, paused_sec=0.0):
    """
    保存一段学习；跨了零点就自动按天拆成多条。
    返回存下来的编号列表。
    """
    ids = []
    for piece in split_by_day(start_time, end_time, duration_sec, paused_sec):
        ids.append(save_session(
            subject=subject,
            start_time=piece["start_time"],
            end_time=piece["end_time"],
            duration_sec=piece["duration_sec"],
            paused_sec=piece["paused_sec"],
        ))
    return ids


# ============ 学习计划（AI 生成后保存）============

def save_plan(plan_text):
    """保存一条学习计划，返回编号"""
    conn = get_connection()
    try:
        cursor = conn.execute(
            "INSERT INTO study_plans (plan, created_at) VALUES (?, ?)",
            (plan_text, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def load_plans(limit=10):
    """读最近的学习计划（新的在前）"""
    conn = get_connection()
    try:
        return conn.execute(
            "SELECT * FROM study_plans ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    finally:
        conn.close()


# ============ AI 复盘对话（只保留最近 N 条，方案 B）============

CHAT_KEEP = 20      # 只保留最近 20 条


def save_chat(role, content):
    """存一条对话，并自动裁掉旧的（保持不超过 CHAT_KEEP 条）"""
    conn = get_connection()
    try:
        cursor = conn.execute(
            "INSERT INTO chat_messages (role, content, created_at) VALUES (?, ?, ?)",
            (role, content, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        new_id = cursor.lastrowid
        # 裁剪：只保留最近 CHAT_KEEP 条
        conn.execute(
            """
            DELETE FROM chat_messages
            WHERE id NOT IN (
                SELECT id FROM chat_messages ORDER BY id DESC LIMIT ?
            )
            """,
            (CHAT_KEEP,),
        )
        conn.commit()
        return new_id
    finally:
        conn.close()


def load_chat(limit=CHAT_KEEP):
    """读最近的对话（按时间正序返回，方便喂给模型）"""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM chat_messages ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    finally:
        conn.close()
    return list(reversed(rows))


def clear_chat():
    """清空对话"""
    conn = get_connection()
    try:
        conn.execute("DELETE FROM chat_messages")
        conn.commit()
    finally:
        conn.close()


# 这个文件也可以单独运行：`python db.py`，用来看看数据库现在有什么
if __name__ == "__main__":
    init_db()
    print(f"数据库文件位置：{DB_PATH}")
    print(f"目前共有 {count_all()} 条学习记录")

    today = datetime.now().strftime("%Y-%m-%d")
    rows = load_sessions_by_date(today)
    if rows:
        print(f"\n今天（{today}）的记录：")
        for row in rows:
            print(f"  #{row['id']}  {row['subject']}  "
                  f"{row['start_time']} -> {row['end_time']}  "
                  f"{round(row['duration_sec'])}秒")
    else:
        print(f"\n今天（{today}）还没有记录。")
