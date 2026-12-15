# -*- coding: utf-8 -*-
"""
自动化验证：检验 M3 的后端接口是否工作正常
==========================================

用 FastAPI 自带的 TestClient 来测——它不需要真的启动服务器、不占端口，
直接模拟浏览器发请求，非常适合自动化检查。

注意：TestClient 默认会使用 httpx 的临时目录，在当前沙箱下可能受限。
如果它跑不起来，我们会改用"真的启动一次服务器再访问"的方式验证。
"""

import sqlite3

from fastapi.testclient import TestClient

import db
import main


def check(title, condition, detail=""):
    mark = "通过" if condition else "失败"
    print(f"[{mark}] {title}" + (f"  -> {detail}" if detail else ""))
    return condition


def main_check():
    print("=" * 60)
    print("M3 后端接口自动化体检")
    print("=" * 60)

    # 明确建一次表（不依赖启动钩子，这样在任何环境下都能跑）
    db.init_db()

    client = TestClient(main.app)
    ok = True

    # 为了让测试能重复运行，先把上一次的测试记录清掉
    conn = db.get_connection()
    conn.execute("DELETE FROM sessions WHERE subject IN ('测试科目A', '测试科目B')")
    conn.commit()
    conn.close()
    baseline = db.count_all()
    print(f"\n（本次基线：数据库里已有 {baseline} 条记录）\n")

    # --- 1. 初始状态 ---
    r = client.get("/api/state")
    ok &= check("GET /api/state 返回 200", r.status_code == 200, f"状态码 {r.status_code}")
    s = r.json()
    ok &= check("初始状态是 ready 或 finished", s["state"] in ("ready", "finished"), s["state"])
    ok &= check("返回里带了服务器时间", bool(s.get("server_time")), s.get("server_time"))

    # --- 2. 首页能打开 ---
    r = client.get("/")
    ok &= check("GET / 能返回页面", r.status_code == 200 and "<html" in r.text.lower(),
                f"状态码 {r.status_code}, 长度 {len(r.text)}")

    # --- 3. 开始计时 ---
    r = client.post("/api/start", json={"subject": "测试科目A"})
    ok &= check("POST /api/start 开始成功", r.status_code == 200, f"状态码 {r.status_code}")
    s = r.json()
    ok &= check("状态变成 running", s["state"] == "running", s["state"])
    ok &= check("科目记录正确", s["subject"] == "测试科目A", s["subject"])
    ok &= check("计时从 0 开始", s["elapsed"] < 1.5, f"{s['elapsed']:.2f} 秒")

    # --- 4. 计时的过程中不能被重复开始 ---
    r = client.post("/api/start", json={"subject": "测试科目B"})
    ok &= check("计时中重复开始会被拒绝(409)", r.status_code == 409, f"状态码 {r.status_code}")

    # --- 5. 暂停 ---
    r = client.post("/api/pause")
    s = r.json()
    ok &= check("POST /api/pause 后状态变 paused", s["state"] == "paused", s["state"])

    # --- 6. 暂停中不能暂停 ---
    r = client.post("/api/pause")
    ok &= check("暂停中重复暂停被拒绝(409)", r.status_code == 409, f"状态码 {r.status_code}")

    # --- 7. 继续 ---
    r = client.post("/api/resume")
    s = r.json()
    ok &= check("POST /api/resume 后状态变 running", s["state"] == "running", s["state"])

    # --- 8. 结束并保存 ---
    before = db.count_all()
    r = client.post("/api/finish")
    s = r.json()
    ok &= check("POST /api/finish 结束成功", r.status_code == 200, f"状态码 {r.status_code}")
    ok &= check("返回了保存的记录编号", "saved_id" in s, str(s.get("saved_id")))
    ok &= check("数据库记录数 +1", db.count_all() == before + 1,
                f"{before} -> {db.count_all()}")

    # --- 9. 校验刚存进去的那条记录内容 ---
    conn = db.get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM sessions WHERE subject='测试科目A' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    finally:
        conn.close()

    if row:
        ok &= check("科目正确落库", row["subject"] == "测试科目A")
        ok &= check("时长是正数", row["duration_sec"] >= 0, f"{row['duration_sec']:.1f} 秒")
        ok &= check("开始/结束时间格式正确",
                    len(row["start_time"]) == 19 and row["start_time"][4] == "-",
                    row["start_time"])
    else:
        ok &= check("能在数据库里找到刚存的记录", False, "没找到")

    # --- 10. 结束状态下的错误操作 ---
    r = client.post("/api/pause")
    ok &= check("已结束后暂停被拒绝(409)", r.status_code == 409, f"状态码 {r.status_code}")
    r = client.post("/api/finish")
    ok &= check("已结束后重复结束被拒绝(409)", r.status_code == 409, f"状态码 {r.status_code}")

    # --- 11. 结束之后可以再开一段新的（一天多次计时）---
    r = client.post("/api/start", json={"subject": "测试科目B"})
    ok &= check("结束后能开始新的一段", r.status_code == 200 and r.json()["subject"] == "测试科目B")
    r = client.post("/api/finish")
    ok &= check("第二段也能正常保存", r.status_code == 200)

    # --- 12. 历史记录接口 ---
    r = client.get("/api/history?limit=5")
    h = r.json()
    ok &= check("GET /api/history 可用", r.status_code == 200 and h["count"] > 0,
                f"{h['count']} 条")
    if h["items"]:
        first = h["items"][0]
        ok &= check("历史记录带科目/时间/时长",
                    all(k in first for k in ("subject", "date", "start", "duration")))

    # --- 13. 今日统计 ---
    r = client.get("/api/state")
    today = r.json()["today"]
    ok &= check("今日统计能拿到科目分布", isinstance(today.get("by_subject"), dict),
                str(list(today.get("by_subject", {}).keys())))

    # ==================== M4 图表数据专项检查 ====================
    print("\n--- M4 图表数据检查 ---")

    # 先把今天已有的记录数记下来，测完恢复
    today_str = __import__("datetime").datetime.now().strftime("%Y-%m-%d")
    before_chart = len(db.load_sessions_by_date(today_str))

    # 1. 数据为空时两个接口都不能崩
    #    用"一个不可能有数据的日期"来测空数据，
    #    绝对不要去删今天的真实记录（那是用户的学习数据）
    r = client.get("/api/stats/subjects?date=1999-01-01")
    ok &= check("空数据时 /api/stats/subjects 不崩", r.status_code == 200, f"状态码 {r.status_code}")
    stats = r.json()
    ok &= check("空数据时 subjects 是空列表", stats["subjects"] == [], str(stats["subjects"]))
    ok &= check("空数据时总时长为 0", stats["total_sec"] == 0, str(stats["total_sec"]))

    r = client.get("/api/stats/subjects")
    ok &= check("查今天也能正常返回", r.status_code == 200 and "hourly" not in r.json())

    r = client.get("/api/state")
    ok &= check("state 里带 hourly 字段", "hourly" in r.json(),
                str(r.json()["hourly"])[:60])

    # 先确认"往前推 5 小时"仍然落在今天。
    # 如果是凌晨（比如 2 点）运行，测试数据会落到昨天，断言就没意义了，直接跳过。
    from datetime import datetime, timedelta
    base = datetime.now()
    earliest = base - timedelta(hours=5)

    if earliest.strftime("%Y-%m-%d") != base.strftime("%Y-%m-%d"):
        print("[跳过] 现在是凌晨，测试数据会跨到昨天，跳过 M4 图表断言")
        skip_chart = True
        samples = []
    else:
        skip_chart = False
        samples = [
            ("图表测试数学", base - timedelta(hours=5), 1200),   # 20 分钟
            ("图表测试英语", base - timedelta(hours=3), 600),    # 10 分钟
            ("图表测试数学", base - timedelta(hours=1), 900),    # 15 分钟
        ]

    # 记录测试前的基线（必须放在插入测试数据之前！否则基线里已经含了测试数据，
    # 算出来的"增量"永远是 0 —— 这正是之前两项断言失败的原因）
    prev_stats = client.get("/api/stats/subjects").json()
    prev_total = prev_stats["total_sec"]
    prev_hours_sum = sum(
        h["sec"] for h in client.get("/api/state").json()["hourly"]["hours"]
    )

    for subj, start_dt, secs in samples:
        end_dt = start_dt + timedelta(seconds=secs)
        db.save_session(
            subject=subj,
            start_time=start_dt.strftime("%Y-%m-%d %H:%M:%S"),
            end_time=end_dt.strftime("%Y-%m-%d %H:%M:%S"),
            duration_sec=secs,
        )

    # 3. 饼图数据：新增 2700 秒，两科
    if skip_chart:
        print("[跳过] 凌晨模式：不做图表数值断言")
    else:
        stats = client.get("/api/stats/subjects").json()
        names = [s["name"] for s in stats["subjects"]]
        ok &= check("新造的数据产生 2 个科目",
                    all(n in names for n in ("图表测试数学", "图表测试英语")), str(names))
        delta = stats["total_sec"] - prev_total
        ok &= check("总时长增量正确（1200+600+900=2700）",
                    abs(delta - 2700) < 0.001, f"增量 {delta:.0f} 秒")

        total_pct = sum(s["percent"] for s in stats["subjects"])
        # 容差收紧到 0.05：验证"四舍五入误差已经被修正"，
        # 而不是像之前那样用 0.5 的宽松容差把 100.1% 放过
        ok &= check("各科占比加起来正好是 100%",
                    abs(total_pct - 100) < 0.05, f"{total_pct:.1f}%")

        target = [s for s in stats["subjects"] if s["name"] == "图表测试数学"]
        if target:
            ok &= check("图表测试数学 秒数 = 2100", abs(target[0]["sec"] - 2100) < 0.001,
                        str(target[0]["sec"]))
            expected_pct = 2100 / stats["total_sec"] * 100
            # 注意：为了让所有占比加起来正好 100%，误差被补给了占比最大的那一项，
            # 所以它的百分比允许和理论值相差 0.1
            ok &= check("它的占比算得对（误差修正后允许差 0.1）",
                        abs(target[0]["percent"] - expected_pct) < 0.15,
                        f"{target[0]['percent']}% vs 理论 {expected_pct:.1f}%")
        else:
            ok &= check("能找到 图表测试数学 这一项", False, str(names))

        ok &= check("饼图给每个科目分配了颜色序号",
                    all("color_index" in s for s in stats["subjects"]))

        # 4. 柱状图数据：时段分桶
        hourly = client.get("/api/state").json()["hourly"]
        delta_hours = sum(h["sec"] for h in hourly["hours"]) - prev_hours_sum
        ok &= check("各时段秒数增量等于总时长增量",
                    abs(delta_hours - 2700) < 0.001, f"增量 {delta_hours:.0f} 秒")
        ok &= check("高峰时段被算出来了", hourly["peak_hour"] is not None,
                    str(hourly["peak_hour"]))

    # 5. 清理测试数据，恢复原状
    conn = db.get_connection()
    conn.execute("DELETE FROM sessions WHERE subject LIKE '图表测试%'")
    conn.commit()
    conn.close()
    ok &= check("图表测试数据已清理", len(db.load_sessions_by_date(today_str)) == before_chart,
                f"现有 {len(db.load_sessions_by_date(today_str))} 条")

    # ==================== M5 AI 诊断接口检查 ====================
    print("\n--- M5 AI 诊断接口检查 ---")

    # 1. 天数参数校验（不做真实 AI 调用，避免花钱）
    r = client.post("/api/diagnosis?days=0")
    ok &= check("days=0 被拒绝(400)", r.status_code == 400, f"状态码 {r.status_code}")

    r = client.post("/api/diagnosis?days=999")
    ok &= check("days=999 被拒绝(400)", r.status_code == 400, f"状态码 {r.status_code}")

    # 2. 接口存在且能响应（不配置 Key 时会返回可读的错误提示，而不是崩溃）
    import os
    from pathlib import Path
    env_exists = (Path(__file__).resolve().parent / ".env").exists()

    r = client.post("/api/diagnosis?days=7")
    if env_exists:
        print("      （检测到 .env，这里会真实调用 AI，可能要等 10-40 秒）")
        if r.status_code == 200:
            data = r.json()
            ok &= check("AI 诊断返回成功", data.get("ok") is True)
            ok &= check("返回了诊断正文", bool(data.get("answer")), f"{len(data.get('answer',''))} 字")
            ok &= check("返回了分析范围", bool(data.get("range")), str(data.get("range")))
            ok &= check("返回了模型名", bool(data.get("model")), str(data.get("model")))
            print(f"      模型自主调用工具 {data.get('tool_calls')} 次，共 {data.get('rounds')} 轮")
        else:
            detail = ""
            try:
                detail = r.json().get("detail", "")
            except Exception:
                pass
            # 余额不足、Key 无效属于外部原因，不算代码错误
            if r.status_code in (400, 502) and detail:
                print(f"      [提示] AI 调用未成功，但接口错误处理正常：{detail[:120]}")
            else:
                ok &= check("AI 诊断接口响应正常", False, f"状态码 {r.status_code} {detail[:120]}")
    else:
        ok &= check("没有 .env 时返回友好错误(400)而不是崩溃",
                    r.status_code == 400,
                    f"状态码 {r.status_code}")
        try:
            detail = r.json().get("detail", "")
            ok &= check("错误提示里说明了要配 Key", "DEEPSEEK_API_KEY" in detail or "Key" in detail,
                        detail[:80])
        except Exception:
            pass

    # ==================== 清理测试数据 ====================
    conn = db.get_connection()
    conn.execute("DELETE FROM sessions WHERE subject IN ('测试科目A', '测试科目B')")
    conn.commit()
    conn.close()
    ok &= check("测试数据已清理，数据库恢复原样", db.count_all() == baseline,
                f"现有 {db.count_all()} 条")

    print("\n" + "=" * 60)
    print("结论：" + ("M3 后端接口全部通过，可以打开浏览器用了"
                      if ok else "有检查未通过，需要修正"))
    print("=" * 60)


if __name__ == "__main__":
    main_check()
