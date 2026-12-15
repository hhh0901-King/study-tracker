# -*- coding: utf-8 -*-
"""
study-tracker  计时状态的持久化（自动保存 / 心跳 / 恢复）
=========================================================

【为什么需要它】
    以前计时状态只存在内存里（api.py 的 current 字典），
    只有点"结束并保存"时才写数据库。
    结果真的丢过一次数据：服务被重启，一段 1 小时 22 分的计时没了。

【现在怎么做】
    每次"开始 / 暂停 / 继续"都把状态写进 data/current_session.json；
    另外程序会按设置的间隔（默认 300 秒）更新一次 last_seen（心跳）。

【恢复时怎么判断"程序是什么时候关的"】
    last_seen 是最后一次心跳的时间。如果程序是意外关闭的，
    那 last_seen 就约等于关闭时间 —— 比"当前时间"更接近真实。

    所以恢复时给用户两个选择：
        结束并保存 -> 结束时间 = last_seen（程序关闭时间）
        继续计时   -> 从当前时间接着算
"""

import json
import os
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
STATE_FILE = os.path.join(DATA_DIR, "current_session.json")

FMT = "%Y-%m-%d %H:%M:%S"


def _to_text(dt):
    return dt.strftime(FMT) if isinstance(dt, datetime) else None


def _to_dt(text):
    if not text:
        return None
    try:
        return datetime.strptime(text, FMT)
    except Exception:
        return None


def save(state):
    """
    把当前计时状态写进文件。
    state 里可能含 datetime 对象，统一转成字符串存。
    last_seen 每次都会更新（这就是心跳）。
    """
    os.makedirs(DATA_DIR, exist_ok=True)

    payload = {
        "state": state.get("state"),
        "subject": state.get("subject"),
        "start": _to_text(state.get("start")),
        "pause_at": _to_text(state.get("pause_at")),
        "paused_total": float(state.get("paused_total") or 0.0),
        "begun_at": _to_text(state.get("begun_at")),
        "last_seen": datetime.now().strftime(FMT),
    }

    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
    except Exception:
        # 存盘失败不该让计时中断（比如磁盘满、权限问题）
        pass

    return payload


def load():
    """
    读回上次的状态。
    返回 (state_dict, last_seen_datetime)；没有存档时返回 (None, None)。
    时间字段会转回 datetime 对象。
    """
    if not os.path.exists(STATE_FILE):
        return None, None

    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None, None

    if not isinstance(data, dict) or not data.get("state"):
        return None, None

    state = {
        "state": data.get("state"),
        "subject": data.get("subject"),
        "start": _to_dt(data.get("start")),
        "pause_at": _to_dt(data.get("pause_at")),
        "paused_total": float(data.get("paused_total") or 0.0),
        "begun_at": _to_dt(data.get("begun_at")),
    }
    return state, _to_dt(data.get("last_seen"))


def clear():
    """计时结束（保存或放弃）后，把存档删掉"""
    try:
        if os.path.exists(STATE_FILE):
            os.remove(STATE_FILE)
    except Exception:
        pass


if __name__ == "__main__":
    state, last_seen = load()
    print("存档文件：%s" % STATE_FILE)
    if state is None:
        print("没有未结束的计时")
    else:
        print("发现未结束的计时：")
        print("  状态    :", state["state"])
        print("  科目    :", state["subject"])
        print("  开始    :", state["begun_at"])
        print("  上次心跳:", last_seen)
