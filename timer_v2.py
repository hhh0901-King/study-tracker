# -*- coding: utf-8 -*-
"""
study-tracker  M1 第二步：内存版自由计时器 v2
=============================================

相比 v1 改了两个地方（都是你在试用时发现的问题）：

【修正 1】输入科目后不会立刻开始计时
    v1：输入科目回车 = 立刻开始，你可能还在翻书，时间就被算进去了
    v2：输入科目后进入"待开始"状态，你想好了再按 1 开始

【修正 2】按钮文案跟着状态变，不用你记自己处在哪个状态
    v1：永远显示"1=暂停/继续"，你得自己记住刚才是暂停还是继续
    v2：待开始时显示"1=开始计时"；学习中显示"1=暂停"；暂停中显示"1=继续"

【核心概念：状态机】
    任何时刻，这个计时器只处于 4 种状态中的一种：
        ready     待开始    —— 知道科目了，但还没开始计时
        running   学习中    —— 计时正在走
        paused    暂停中    —— 暂停了，时间不算
        finished  已结束    —— 这段学习已经存下来了
    每次按键之前，程序先看"我现在是什么状态"，再决定这个键该干什么。
    这也是 AI 智能体最基础的设计思想：Agent 也有"思考中/调用工具/已完成"这些状态。
"""

from datetime import datetime


# ---------- 状态常量：用字符串表示状态 ----------
STATE_READY = "ready"          # 待开始
STATE_RUNNING = "running"      # 学习中
STATE_PAUSED = "paused"        # 暂停中
STATE_FINISHED = "finished"    # 已结束

# 已完成的记录都放这里。这一版还在内存里，关掉程序就没了 —— M2 会存进数据库
sessions = []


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

def new_session(subject):
    """建一段新的学习会话。注意：这里只是"建好"，还没有开始计时"""
    return {
        "state": STATE_READY,          # 当前状态
        "subject": subject,            # 科目
        "start": None,                 # 本次计时的起点（点"开始"的那一刻）
        "pause_at": None,              # 暂停的那一刻；None 表示没在暂停
        "paused_total": 0.0,           # 累计暂停了多少秒
        "begun_at": None,              # 第一次点"开始"的时刻（用于展示"开始时间"）
    }


def elapsed_of(session):
    """
    算出这段学习"真实学了多久"（已经扣掉暂停时间）。

    公式：某个时间点 - 开始时间 - 累计暂停
      正在学习时：用"现在"来减
      暂停中时  ：用"暂停那一刻"来减（因为从暂停到现在，时间不算数）
    """
    if session["start"] is None:
        return 0.0

    if session["state"] == STATE_PAUSED and session["pause_at"] is not None:
        endpoint = session["pause_at"]
    else:
        endpoint = datetime.now()

    return (endpoint - session["start"]).total_seconds() - session["paused_total"]


# ============ 各状态下的动作 ============

def do_start(session):
    """待开始 -> 学习中"""
    session["start"] = datetime.now()
    session["begun_at"] = session["start"]
    session["state"] = STATE_RUNNING
    print(f"\n[开始] {session['subject']} 计时开始，现在时间 {now_text()}，去学吧！")


def do_pause(session):
    """学习中 -> 暂停中"""
    session["pause_at"] = datetime.now()
    session["state"] = STATE_PAUSED
    print(f"\n[暂停] 已暂停，时间 {now_text()}。现在已学 {fmt_duration(elapsed_of(session))}，"
          f"这段时间不会被计入。")


def do_resume(session):
    """暂停中 -> 学习中"""
    gap = (datetime.now() - session["pause_at"]).total_seconds()
    session["paused_total"] += gap
    session["pause_at"] = None
    session["state"] = STATE_RUNNING
    print(f"\n[继续] 已继续计时，时间 {now_text()}。刚才暂停了 {fmt_duration(gap)}（已排除）。")


def do_finish(session):
    """学习中 / 暂停中 -> 已结束（把记录存下来）"""
    end = datetime.now()
    seconds = elapsed_of(session)

    record = {
        "subject": session["subject"],
        "start": session["begun_at"].strftime("%Y-%m-%d %H:%M:%S"),
        "end": end.strftime("%Y-%m-%d %H:%M:%S"),
        "seconds": seconds,
    }
    sessions.append(record)
    session["state"] = STATE_FINISHED

    print("\n" + "=" * 46)
    print(f"  科目：{record['subject']}")
    print(f"  开始：{record['start']}")
    print(f"  结束：{record['end']}")
    print(f"  真实学习时长：{fmt_duration(seconds)}")
    if session["paused_total"] > 0:
        print(f"  （其中暂停了 {fmt_duration(session['paused_total'])}，未计入）")
    print("=" * 46)


def show_status(session):
    """查看当前状态"""
    if session["state"] == STATE_READY:
        print("\n[状态] 还没开始计时。准备好了就选 1。")
    elif session["state"] == STATE_RUNNING:
        print(f"\n[状态] 正在学习 {session['subject']}，已学 {fmt_duration(elapsed_of(session))}")
    elif session["state"] == STATE_PAUSED:
        print(f"\n[状态] 暂停中，暂停时已学 {fmt_duration(elapsed_of(session))}")
    else:
        print("\n[状态] 这段学习已经结束了。")


# ============ 主程序 ============

def print_menu(session):
    """根据当前状态，打印对应的菜单 —— 这样你永远不用猜按键会干什么"""
    state = session["state"]

    if state == STATE_READY:
        first_item = "1 = 开始计时"
    elif state == STATE_RUNNING:
        first_item = "1 = 暂停"
    elif state == STATE_PAUSED:
        first_item = "1 = 继续"
    else:
        first_item = None

    print(f"\n当前状态：{state}")
    if first_item:
        print(f"  {first_item}   |   2 = 查看状态   |   4 = 退出程序")
        if state in (STATE_RUNNING, STATE_PAUSED):
            print("  3 = 结束这段学习")
    else:
        print("  4 = 退出程序")


def main():
    print("=" * 46)
    print("      study-tracker 学习计时器 v2")
    print("=" * 46)

    subject = input("请输入你现在要学的科目（例如：数学）：").strip()
    if subject == "":
        subject = "未命名科目"

    session = new_session(subject)
    print(f"\n好的，科目是「{session['subject']}」。" 
          f"准备好了再按 1 开始，中间可以随便翻书、查资料，不会算进时长。")

    while True:
        print_menu(session)
        command = input("请选择：").strip()
        state = session["state"]

        # ---- 按 1：具体干什么，由当前状态决定 ----
        if command == "1":
            if state == STATE_READY:
                do_start(session)
            elif state == STATE_RUNNING:
                do_pause(session)
            elif state == STATE_PAUSED:
                do_resume(session)
            else:
                print("这段学习已经结束了，按 4 退出吧。")

        # ---- 按 2：查看状态 ----
        elif command == "2":
            show_status(session)

        # ---- 按 3：结束这段学习 ----
        elif command == "3":
            if state in (STATE_RUNNING, STATE_PAUSED):
                do_finish(session)
            elif state == STATE_READY:
                print("还没开始呢，先按 1 开始计时。")
            else:
                print("这段学习已经结束了。")

        # ---- 按 4：退出 ----
        elif command == "4":
            if state in (STATE_RUNNING, STATE_PAUSED):
                print("\n提醒：你还在计时中，我先帮你把这段学习记下来，别白学。")
                do_finish(session)
            print("\n已退出。再见！")
            break

        else:
            print("这个按键我不认识，请输入 1 / 2 / 3 / 4")

    # 打印本次所有记录
    if sessions:
        print(f"\n本次运行共记录 {len(sessions)} 段学习：")
        total = 0
        for i, r in enumerate(sessions, start=1):
            print(f"  {i}. {r['subject']}  {r['start']} -> {r['end']}  {fmt_duration(r['seconds'])}")
            total += r["seconds"]
        print(f"  合计：{fmt_duration(total)}")


if __name__ == "__main__":
    main()
