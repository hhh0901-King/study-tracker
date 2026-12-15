# -*- coding: utf-8 -*-
"""
study-tracker  M5：学习诊断
============================

这个文件有两种"诊断"能力：

【一】规则版（不需要联网、不花钱、不用 Key）
    用固定的算法从数据里算出几个指标：
      - 总时长、学习段数
      - 每段学习的平均时长（判断是不是"学一会儿就走神"）
      - 每科的占比和碎片化程度
      - 最专注的时段
    然后按写好的模板生成一段人话。

【二】AI 版（下一节加）
    把上面这些算好的数据交给大模型，让它自由组织语言、给建议。
    关键区别：AI 版会让模型**自己决定要不要再查更多数据**（工具调用）。

为什么要分两层？——这是面试可以讲的设计：
    规则版负责"算得准"（确定性、免费、快）
    AI 版负责"说得好"（理解、建议、灵活）
    让算法干算法擅长的事，让模型干模型擅长的事。
"""

from datetime import datetime, timedelta

import db


# ============ 工具函数 ============

def _parse(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")


def _fmt_minutes(seconds):
    """秒 -> '12分30秒' 这种简短写法"""
    seconds = int(seconds)
    m = seconds // 60
    s = seconds % 60
    if m == 0:
        return f"{s}秒"
    return f"{m}分{s}秒" if s else f"{m}分"


# ============ 数据收集（给 AI 用的"工具"）============

def collect_recent_sessions(days=7):
    """
    最近 N 天的学习记录明细。

    这个函数将来会成为一个"工具"交给 AI 调用 ——
    也就是说：AI 自己判断"我需要看看最近的数据"，然后要求调用它。
    """
    today = datetime.now().date()
    start = today - timedelta(days=days - 1)

    result = []
    for row in _load_all_rows():
        row_date = _parse(row["start_time"]).date()
        if start <= row_date <= today:
            result.append({
                "科目": row["subject"],
                "日期": row["start_time"][:10],
                "开始": row["start_time"][11:16],
                "结束": row["end_time"][11:16],
                "学习秒数": round(row["duration_sec"]),
                "暂停秒数": round(row["paused_sec"]),
            })
    return result


def _load_all_rows():
    """把数据库里的记录全部读出来（按开始时间排序）"""
    conn = db.get_connection()
    try:
        return conn.execute("SELECT * FROM sessions ORDER BY start_time").fetchall()
    finally:
        conn.close()


def collect_stats(days=7):
    """
    最近 N 天的汇总统计。
    这是给 AI 的第二个工具：如果 AI 只想知道概况，就不用拉全部明细。
    """
    rows = collect_recent_sessions(days)
    if not rows:
        return {"有数据": False, "说明": f"最近 {days} 天没有学习记录"}

    total = sum(r["学习秒数"] for r in rows)
    paused = sum(r["暂停秒数"] for r in rows)

    # 按科目汇总
    by_subject = {}
    for r in rows:
        by_subject.setdefault(r["科目"], {"秒数": 0, "段数": 0})
        by_subject[r["科目"]]["秒数"] += r["学习秒数"]
        by_subject[r["科目"]]["段数"] += 1

    # 按"日期"汇总，看有没有断档
    by_date = {}
    for r in rows:
        by_date[r["日期"]] = by_date.get(r["日期"], 0) + r["学习秒数"]

    # 按"整点"汇总，看时段习惯
    by_hour = {}
    for r in rows:
        h = int(r["开始"][:2])
        by_hour[h] = by_hour.get(h, 0) + r["学习秒数"]

    avg_segment = total / len(rows)

    return {
        "有数据": True,
        "统计天数": days,
        "总学习秒数": total,
        "总暂停秒数": paused,
        "有效学习占比": round(total / (total + paused) * 100, 1) if (total + paused) > 0 else 100.0,
        "学习段数": len(rows),
        "平均每段秒数": round(avg_segment),
        "有学习的日期数": len(by_date),
        "按科目": by_subject,
        "按日期": by_date,
        "按整点": by_hour,
        "最长的一段秒数": max(r["学习秒数"] for r in rows),
        "最短的一段秒数": min(r["学习秒数"] for r in rows),
    }


# ============ 规则版诊断 ============

def build_rule_diagnosis(days=7):
    """
    规则版诊断：用固定算法 + 写好的判断模板，生成一段人话。

    好处：不花钱、不联网、结果稳定可预测。
    局限（面试可以讲）：只会说数据里"有"的东西，不会推理、不会给个性化建议。
    """
    stats = collect_stats(days)

    if not stats["有数据"]:
        return {
            "版本": "规则版",
            "有数据": False,
            "结论": f"最近 {days} 天还没有学习记录，先学一段再来看看。",
            "要点": [],
        }

    points = []

    # --- 判断 1：学习是不是太碎 ---
    avg_seg = stats["平均每段秒数"]
    if avg_seg < 300:
        points.append({
            "类型": "碎片化",
            "结论": f"平均每段只有 {_fmt_minutes(avg_seg)}，学习比较零碎。",
            "建议": "试着一次连续学 25 分钟以上，中途尽量不暂停。",
        })
    elif avg_seg < 1500:
        points.append({
            "类型": "节奏尚可",
            "结论": f"平均每段 {_fmt_minutes(avg_seg)}，节奏还行。",
            "建议": "可以往单段 25-45 分钟推进。",
        })
    else:
        points.append({
            "类型": "专注度高",
            "结论": f"平均每段 {_fmt_minutes(avg_seg)}，能坐得住。",
            "建议": "保持这个节奏，注意中间休息。",
        })

    # --- 判断 2：暂停多不多（有效学习占比）---
    ratio = stats["有效学习占比"]
    if ratio < 70:
        points.append({
            "类型": "中断偏多",
            "结论": f"有效学习占比只有 {ratio}%，暂停时间占得比较多。",
            "建议": "暂停前先想清楚要做什么，减少来回切换。",
        })

    # --- 判断 3：有没有偏科 ---
    subject_seconds = {k: v["秒数"] for k, v in stats["按科目"].items()}
    if len(subject_seconds) >= 2:
        top = max(subject_seconds, key=subject_seconds.get)
        low = min(subject_seconds, key=subject_seconds.get)
        top_share = round(subject_seconds[top] / stats["总学习秒数"] * 100)
        if top_share >= 60:
            points.append({
                "类型": "偏科",
                "结论": f"「{top}」占了 {top_share}% 的学习时间，「{low}」明显偏少。",
                "建议": f"给「{low}」安排固定的时间段，别一直往后拖。",
            })
        else:
            points.append({
                "类型": "分配均衡",
                "结论": f"各科分配比较均衡，最多的是「{top}」（{top_share}%）。",
                "建议": "继续保持。",
            })

    # --- 判断 4：最专注的时段 ---
    hour_seconds = stats["按整点"]
    if hour_seconds:
        best_hour = max(hour_seconds, key=hour_seconds.get)
        points.append({
            "类型": "黄金时段",
            "结论": f"你在 {best_hour}:00 前后学得最多（共 {_fmt_minutes(hour_seconds[best_hour])}）。",
            "建议": f"把最难、最需要动脑的科目安排在 {best_hour} 点前后。",
        })

    # --- 判断 5：坚持情况 ---
    days_with = stats["有学习的日期数"]
    if days_with < days:
        points.append({
            "类型": "坚持度",
            "结论": f"最近 {days} 天里有 {days_with} 天学了，有 {days - days_with} 天空着。",
            "建议": "哪怕每天只学 20 分钟，也别让记录断掉。",
        })

    # --- 汇总成一段话 ---
    headline = (
        f"最近 {days} 天共学习 {_fmt_minutes(stats['总学习秒数'])}，"
        f"{stats['学习段数']} 段，平均每段 {_fmt_minutes(stats['平均每段秒数'])}。"
    )

    return {
        "版本": "规则版",
        "有数据": True,
        "结论": headline,
        "要点": points,
        "统计": stats,
    }


if __name__ == "__main__":
    # 直接运行这个文件可以看到规则版诊断
    print("=" * 56)
    print("  学习诊断（规则版）")
    print("=" * 56)
    result = build_rule_diagnosis(7)
    print("\n" + result["结论"])
    for p in result["要点"]:
        print(f"\n【{p['类型']}】{p['结论']}")
        print(f"  建议：{p['建议']}")
