# -*- coding: utf-8 -*-
"""
study-tracker  M1 第一步：内存版自由计时器
==========================================

这一版的目标：把"计时逻辑"跑通，暂时不碰界面、不碰数据库。

运行后你应该看到：
    1. 程序问你要学什么科目，你输入，比如：数学
    2. 然后进入一个循环，等你敲命令
    3. 敲 1 -> 开始计时，过一会儿敲 1 -> 暂停
    4. 暂停期间挂多久都不影响最终时长
    5. 敲 3 -> 结束，程序打印这段学习的真实时长
    6. 敲 4 -> 退出程序

核心设计（面试可讲点）：
    "暂停"的实现不是"停止累加"，而是把开始时间往后推。
    比如 10:00 开始学，10:20 暂停，10:40 继续。
    继续时我们把开始时间从 10:00 改成 10:20，这样到了 11:00：
        11:00 - 10:20 = 40 分钟   <- 正好是真实学习时间，那 20 分钟暂停被自动排除
    好处：任何时刻算"已学多久"都只需要一个公式：现在 - 开始时间。
"""

from datetime import datetime


# ============ 工具函数区 ============

def now_text():
    """返回当前时间的可读字符串，例如 14:03:27"""
    return datetime.now().strftime("%H:%M:%S")


def fmt_duration(seconds):
    """把秒数变成人看得懂的样子：3725 秒 -> 1小时2分5秒"""
    seconds = int(seconds)          # 去掉小数部分
    hours = seconds // 3600         # // 是"整除"，只取整数部分
    minutes = (seconds % 3600) // 60
    secs = seconds % 60

    parts = []
    if hours > 0:
        parts.append(f"{hours}小时")
    if minutes > 0:
        parts.append(f"{minutes}分")
    parts.append(f"{secs}秒")

    return "".join(parts)


# ============ 核心：一次学习会话 ============

# 每学完一段，就往这个列表里放一个字典。
# 这一版它只活在内存里，程序一关就没了 —— M2 会把它存进数据库。
sessions = []


def start_session(subject):
    """开始一段学习，返回这段学习的"档案"（一个字典）"""
    session = {
        "subject": subject,            # 科目
        "start": datetime.now(),       # 本段计时真正开始的时间（会被暂停往后推）
        "pause_at": None,              # 如果正在暂停，这里记着"什么时候暂停的"；None 表示正在跑
        "paused_total": 0.0,           # 累计暂停了多少秒（只是拿来展示，不参与计算）
    }
    print(f"\n[开始] {subject} 的学习计时，现在时间 {now_text()}")
    return session


def toggle_pause(session):
    """暂停 / 继续，靠同一个函数切换"""
    if session["pause_at"] is None:
        # 当前是"正在跑"的状态 -> 执行暂停
        session["pause_at"] = datetime.now()
        print(f"[暂停] 已暂停，时间 {now_text()}（暂停期间不计入学习时长）")
    else:
        # 当前是"暂停中"的状态 -> 执行继续
        gap = (datetime.now() - session["pause_at"]).total_seconds()
        session["start"] = session["start"] + (datetime.now() - session["pause_at"])
        session["paused_total"] += gap
        session["pause_at"] = None
        print(f"[继续] 已继续计时，时间 {now_text()}（刚才暂停了 {fmt_duration(gap)}，已排除）")


def show_status(session):
    """随时查看当前状态和已学时长"""
    if session["pause_at"] is None:
        elapsed = (datetime.now() - session["start"]).total_seconds()
        print(f"[状态] 正在学习中，已学 {fmt_duration(elapsed)}")
    else:
        elapsed = (session["pause_at"] - session["start"]).total_seconds()
        print(f"[状态] 暂停中，暂停前已学 {fmt_duration(elapsed)}")


def finish_session(session, end_time):
    """结束这段学习，把记录存起来，并打印结果"""
    end = end_time if end_time is not None else datetime.now()

    # 关键计算：结束时间 - (已被推后的)开始时间 = 真实学习时长
    seconds = (end - session["start"]).total_seconds()

    record = {
        "subject": session["subject"],
        "start": session["start"].strftime("%Y-%m-%d %H:%M:%S"),
        "end": end.strftime("%Y-%m-%d %H:%M:%S"),
        "seconds": seconds,
    }
    sessions.append(record)

    print("\n" + "=" * 46)
    print(f"  科目：{record['subject']}")
    print(f"  开始：{record['start']}")
    print(f"  结束：{record['end']}")
    print(f"  真实学习时长：{fmt_duration(seconds)}")
    if session["paused_total"] > 0:
        print(f"  （其中暂停了 {fmt_duration(session['paused_total'])}，未计入）")
    print("=" * 46)


# ============ 主程序 ============

def main():
    print("=" * 46)
    print("      study-tracker 学习计时器  (内存版 v1)")
    print("=" * 46)

    subject = input("请输入你现在要学的科目（例如：数学）：").strip()
    if subject == "":
        subject = "未命名科目"

    session = start_session(subject)

    while True:
        print("\n1=暂停/继续   2=查看状态   3=结束这段学习   4=退出程序")
        command = input("请选择：").strip()

        if command == "1":
            toggle_pause(session)
        elif command == "2":
            show_status(session)
        elif command == "3":
            finish_session(session, None)
            break
        elif command == "4":
            # 退出时如果还在计时，先把这段存下来，别让学习白记
            if session["pause_at"] is None:
                print("\n提示：你还在计时中，我先帮你把这段学习记下来。")
                finish_session(session, None)
            print("\n已退出。再见！")
            break
        else:
            print("没看懂这个命令，请输入 1 / 2 / 3 / 4")

    # 打印本次所有记录，验证数据有没有被正确收集
    if sessions:
        print(f"\n本次运行共记录 {len(sessions)} 段学习：")
        total = 0
        for i, r in enumerate(sessions, start=1):
            print(f"  {i}. {r['subject']}  {r['start']} -> {r['end']}  {fmt_duration(r['seconds'])}")
            total += r["seconds"]
        print(f"  合计：{fmt_duration(total)}")


# 这行的意思是：只有"直接运行这个文件"时才执行 main()
# 如果将来别的文件 import 它，就不会自动跑起来，这是个好习惯
if __name__ == "__main__":
    main()
