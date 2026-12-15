# -*- coding: utf-8 -*-
"""
study-tracker  M3：带数据库的计时器 v3
=======================================

v2 的问题：程序一关，数据全没了。
v3 解决了它：每次学习结束，记录写进 SQLite 数据库，永久保存。

相比 v2，改了三处（状态机逻辑完全没动，那部分是对的）：
    1. 启动时先连数据库，并显示"今天已经学了多久"
    2. 结束一段学习时，调用 db.save_session() 落库
    3. 支持"一天多次计时"：一段结束后可以接着开始下一段，全部都会存下来

重要概念：数据流
    用户操作 -> 内存里的 session 字典 -> 结束时转成一条记录 -> 存进数据库
    这条链路在 M3 会变成：用户操作 -> 网页 -> 后端 -> 数据库
    链路变长了，但每一段的职责没变。
"""

from datetime import datetime

import db   # 我们自己写的数据库层（同目录下的 db.py）


# ---------- 状态常量 ----------
STATE_READY = "ready"
STATE_RUNNING = "running"
STATE_PAUSED = "paused"
STATE_FINISHED = "finished"

# 状态的中文名，显示给用户看
STATE_CN = {
    STATE_READY: "待开始",
    STATE_RUNNING: "学习中",
    STATE_PAUSED: "暂停中",
    STATE_FINISHED: "已结束",
}


# ============ 工具函数 ============

def now_text():
    """当前时间的可读字符串，例如 14:03:27"""
    return datetime.now().strftime("%H:%M:%S")


def fmt_duration(seconds):
    """把秒数变成人看得懂的样子：3725 秒 -> 1小时2分5秒"""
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


def divider():
    print("=" * 52)


# ============ 一次学习会话 ============

def new_session(subject):
    """建一段新会话（还没开始计时）"""
    return {
        "state": STATE_READY,
        "subject": subject,
        "start": None,          # 计时起点（点"开始"那一刻）
        "pause_at": None,       # 暂停的那一刻；None 表示没在暂停
        "paused_total": 0.0,    # 累计暂停秒数
        "begun_at": None,       # 第一次点"开始"的时刻
    }


def elapsed_of(session):
    """真实学习时长（已扣掉暂停）"""
    if session["start"] is None:
        return 0.0

    if session["state"] == STATE_PAUSED and session["pause_at"] is not None:
        endpoint = session["pause_at"]
    else:
        endpoint = datetime.now()

    return (endpoint - session["start"]).total_seconds() - session["paused_total"]


# ============ 各状态下的动作 ============

def do_start(session):
    session["start"] = datetime.now()
    session["begun_at"] = session["start"]
    session["state"] = STATE_RUNNING
    print(f"\n[开始] {session['subject']} 计时开始（{now_text()}），去学吧！")


def do_pause(session):
    session["pause_at"] = datetime.now()
    session["state"] = STATE_PAUSED
    learned = elapsed_of(session)
    print(f"\n[暂停] {now_text()} 已暂停。截至目前已学 {fmt_duration(learned)}，"
          f"从现在起的时间不会计入。")


def do_resume(session):
    gap = (datetime.now() - session["pause_at"]).total_seconds()
    session["paused_total"] += gap
    session["pause_at"] = None
    session["state"] = STATE_RUNNING
    print(f"\n[继续] {now_text()} 已继续。刚才暂停了 {fmt_duration(gap)}（已排除）。")


def do_finish(session):
    """结束这段学习 -> 写进数据库"""
    end = datetime.now()
    seconds = elapsed_of(session)

    start_text = session["begun_at"].strftime("%Y-%m-%d %H:%M:%S")
    end_text = end.strftime("%Y-%m-%d %H:%M:%S")

    # >>> 关键的一步：落库 <<<
    new_id = db.save_session(
        subject=session["subject"],
        start_time=start_text,
        end_time=end_text,
        duration_sec=seconds,
        paused_sec=session["paused_total"],
    )

    session["state"] = STATE_FINISHED

    print("\n" + "=" * 52)
    print(f"  科目：{session['subject']}")
    print(f"  开始：{start_text}")
    print(f"  结束：{end_text}")
    print(f"  真实学习时长：{fmt_duration(seconds)}")
    if session["paused_total"] > 0:
        print(f"  （其中暂停了 {fmt_duration(session['paused_total'])}，未计入）")
    print(f"  已存入数据库，记录编号 #{new_id}")
    print("=" * 52)


def show_status(session):
    state = session["state"]
    if state == STATE_READY:
        print("\n[状态] 还没开始计时，准备好了就按 1。")
    elif state == STATE_RUNNING:
        print(f"\n[状态] 正在学习 {session['subject']}，已学 {fmt_duration(elapsed_of(session))}")
    elif state == STATE_PAUSED:
        print(f"\n[状态] 暂停中，暂停时已学 {fmt_duration(elapsed_of(session))}")
    else:
        print("\n[状态] 这段学习已经结束并存进数据库了。")


# ============ 显示今天的历史 ============

def print_today_summary():
    """显示今天已经记录的学习情况（数据来自数据库，不是内存）"""
    today = datetime.now().strftime("%Y-%m-%d")
    rows = db.load_sessions_by_date(today)

    if not rows:
        print(f"今天（{today}）还没有学习记录，这是第一段。")
        return

    total = db.sum_by_date(today)
    print(f"今天（{today}）已经记录了 {len(rows)} 段学习，累计 {fmt_duration(total)}：")
    for row in rows:
        print(f"  #{row['id']}  {row['subject']:<8} {row['start_time'][11:16]} -> "
              f"{row['end_time'][11:16]}  {fmt_duration(row['duration_sec'])}")


# ============ 主程序 ============

def print_menu(session):
    state = session["state"]
    print(f"\n【{STATE_CN[state]}】{session['subject']}")

    if state == STATE_READY:
        print("  1=开始计时   2=查看状态   4=退出程序")
    elif state == STATE_RUNNING:
        print("  1=暂停   2=查看状态   3=结束这段学习   4=退出程序")
    elif state == STATE_PAUSED:
        print("  1=继续   2=查看状态   3=结束这段学习   4=退出程序")
    else:
        print("  5=再学一段   4=退出程序")


def main():
    divider()
    print("      study-tracker 学习计时器 v3 （数据永久保存）")
    print(f"      数据库：{db.DB_PATH}")
    divider()

    # 1. 确保表建好了
    db.init_db()

    # 2. 显示今天的历史（证明数据是从数据库读出来的，不是内存）
    print_today_summary()

    # 3. 输入科目
    subject = input("\n请输入你现在要学的科目（例如：数学）：").strip()
    if subject == "":
        subject = "未命名科目"

    session = new_session(subject)
    print(f"\n科目「{subject}」已选好。想好了按 1，中间可以随便翻书查资料，不算时长。")

    while True:
        print_menu(session)
        command = input("请选择：").strip()
        state = session["state"]

        if command == "1":
            if state == STATE_READY:
                do_start(session)
            elif state == STATE_RUNNING:
                do_pause(session)
            elif state == STATE_PAUSED:
                do_resume(session)
            else:
                print("这段已经结束了，想再学一段请按 5。")

        elif command == "2":
            show_status(session)

        elif command == "3":
            if state in (STATE_RUNNING, STATE_PAUSED):
                do_finish(session)
                print_today_summary()      # 存完立刻显示今天的最新累计
            elif state == STATE_READY:
                print("还没开始呢，先按 1。")
            else:
                print("这段已经结束了。")

        elif command == "5":
            if state != STATE_FINISHED:
                print("当前这段还没结束，先按 3 结束它，再开新的一段。")
            else:
                # 一天多次计时：新建一段，科目重新问一次
                subject = input("下一段学什么科目？：").strip()
                if subject == "":
                    subject = "未命名科目"
                session = new_session(subject)
                print(f"\n科目「{subject}」已选好，按 1 开始。")

        elif command == "4":
            if state in (STATE_RUNNING, STATE_PAUSED):
                print("\n提醒：你还在计时中，我先帮你把这段结束并存进数据库。")
                do_finish(session)
            print(f"\n已退出。数据库里现在共有 {db.count_all()} 条记录。再见！")
            break

        else:
            print("这个按键我不认识，请按提示的选项来。")


if __name__ == "__main__":
    main()
