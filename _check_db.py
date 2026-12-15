# -*- coding: utf-8 -*-
"""
自动化验证脚本：检验 db.py 这个数据库层是否工作正常
=================================================

说明：
    这个文件只用来"体检"，不是产品的一部分。验完可以删。
    它会在项目目录下建一个临时数据库 study_check.db，跑完所有检查后删掉，
    绝不碰你真正的 study.db。

为什么要写它：
    M2 的代码里，最怕的是"看着对、实际错"。让程序自己跑一遍完整流程，
    比人眼盯着代码看可靠得多。这叫"自动化测试"，也是专业开发的习惯。
"""

import os
import tempfile
from datetime import datetime, timedelta

import db


def check(title, condition, detail=""):
    """打印一条检查结果"""
    mark = "通过" if condition else "失败"
    print(f"[{mark}] {title}" + (f"  -> {detail}" if detail else ""))
    return condition


def main():
    print("=" * 60)
    print("db.py 自动化体检")
    print("=" * 60)

    # --- 第 1 步：确认配置正确 ---
    print(f"\n真实数据库路径（timer_v3.py 会用的）：{db.DB_PATH}")
    check("数据库路径指向项目下的 data 目录",
          db.DB_PATH.endswith(os.path.join("study-tracker", "data", "study.db")),
          db.DB_PATH)

    # --- 第 2 步：把连接重定向到一个临时库，避免污染真实数据 ---
    real_path = db.DB_PATH
    temp_path = os.path.join(os.path.dirname(real_path), "study_check.db")
    os.makedirs(os.path.dirname(temp_path), exist_ok=True)
    db.DB_PATH = temp_path

    # 确保从干净状态开始
    for f in (temp_path, temp_path + "-journal"):
        if os.path.exists(f):
            os.remove(f)

    ok = True

    # --- 第 3 步：建表 ---
    db.init_db()
    ok &= check("init_db() 建库建表成功", os.path.exists(temp_path), temp_path)

    # --- 第 4 步：初始化后应该是 0 条 ---
    ok &= check("新库初始记录数为 0", db.count_all() == 0, f"实际 {db.count_all()}")

    # --- 第 5 步：模拟两段学习，写入数据库 ---
    now = datetime.now().replace(microsecond=0)
    first_start = now - timedelta(hours=2)
    first_end = first_start + timedelta(minutes=25)

    id1 = db.save_session(
        subject="数学",
        start_time=first_start.strftime("%Y-%m-%d %H:%M:%S"),
        end_time=first_end.strftime("%Y-%m-%d %H:%M:%S"),
        duration_sec=1500,        # 25 分钟
        paused_sec=120,           # 其中暂停 2 分钟
    )
    ok &= check("第 1 条记录写入成功并返回编号", id1 == 1, f"返回编号 {id1}")

    second_start = now - timedelta(minutes=30)
    second_end = now
    id2 = db.save_session(
        subject="英语",
        start_time=second_start.strftime("%Y-%m-%d %H:%M:%S"),
        end_time=second_end.strftime("%Y-%m-%d %H:%M:%S"),
        duration_sec=900,         # 15 分钟
        paused_sec=0,
    )
    ok &= check("第 2 条记录写入成功并编号自增", id2 == 2, f"返回编号 {id2}")

    ok &= check("总记录数变成 2", db.count_all() == 2, f"实际 {db.count_all()}")

    # --- 第 6 步：按日期读取（模拟程序重启后读历史）---
    today = datetime.now().strftime("%Y-%m-%d")
    rows = db.load_sessions_by_date(today)
    ok &= check("按今天日期能查回 2 条", len(rows) == 2, f"实际 {len(rows)} 条")

    if len(rows) == 2:
        ok &= check("查询结果按开始时间排序",
                    rows[0]["start_time"] < rows[1]["start_time"],
                    f"{rows[0]['subject']} -> {rows[1]['subject']}")
        ok &= check("科目内容正确",
                    rows[0]["subject"] == "数学" and rows[1]["subject"] == "英语")
        ok &= check("暂停秒数被正确保存",
                    abs(rows[0]["paused_sec"] - 120) < 0.001,
                    f"数学记录 paused_sec={rows[0]['paused_sec']}")

    # --- 第 7 步：按日期求和（M4 饼图要用）---
    total = db.sum_by_date(today)
    ok &= check("当天总时长 = 1500 + 900 = 2400 秒",
                abs(total - 2400) < 0.001,
                f"实际 {total} 秒")

    # --- 第 8 步：查一个没有数据的日期，应该安全返回空 ---
    empty_rows = db.load_sessions_by_date("1999-01-01")
    empty_total = db.sum_by_date("1999-01-01")
    ok &= check("查不存在的日期返回空列表", len(empty_rows) == 0)
    ok &= check("查不存在的日期求和返回 0（不是崩溃）", empty_total == 0, f"实际 {empty_total}")

    # --- 第 9 步：模拟 M4 的饼图查询：按科目汇总 ---
    conn = db.get_connection()
    try:
        group = conn.execute("""
            SELECT subject, SUM(duration_sec) AS total
            FROM sessions
            WHERE date(start_time) = ?
            GROUP BY subject
            ORDER BY total DESC
        """, (today,)).fetchall()
    finally:
        conn.close()

    ok &= check("按科目分组统计返回 2 组", len(group) == 2, f"实际 {len(group)} 组")
    if len(group) == 2:
        ok &= check("数学(1500秒) 排在英语(900秒) 前面",
                    group[0]["subject"] == "数学" and abs(group[0]["total"] - 1500) < 0.001,
                    f"第一名 {group[0]['subject']} {group[0]['total']}秒")

    # --- 第 10 步：模拟"程序重启" —— 关掉所有连接后重新打开数据库 ---
    import gc
    gc.collect()   # 强制回收，确保 Windows 释放文件句柄
    conn = db.get_connection()
    try:
        rows_after = conn.execute("SELECT COUNT(*) AS n FROM sessions").fetchone()
        reconnected_count = rows_after["n"]
    finally:
        conn.close()

    ok &= check("重开数据库连接后数据仍在（持久化生效）",
                reconnected_count == 2,
                f"实际 {reconnected_count} 条")

    # --- 清理临时文件 ---
    db.DB_PATH = real_path
    removed = False
    for f in (temp_path, temp_path + "-journal"):
        if os.path.exists(f):
            try:
                os.remove(f)
                removed = True
            except OSError as e:
                print(f"  （临时文件暂时删不掉，不影响使用：{e}）")

    print("\n" + "=" * 60)
    if ok:
        print("结论：db.py 全部检查通过，可以放心用它跑 timer_v3.py")
    else:
        print("结论：有检查未通过，需要修正 db.py（把上面的输出发给对方）")
    print("=" * 60)
    print(f"真实的 study.db 是否被创建：{os.path.exists(real_path)}")


if __name__ == "__main__":
    main()
