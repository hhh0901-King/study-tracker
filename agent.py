# -*- coding: utf-8 -*-
"""
study-tracker  M5：学习诊断智能体（AI Agent）
=============================================

这是整个项目最核心的一块：一个会用工具的 AI 智能体。

【它是怎么工作的】——面试会问，这一段就是答案
--------------------------------------------------
1. 我把"有哪些工具可用"（函数名、参数、用途）告诉大模型
2. 模型自己判断："要分析这个人的学习情况，我需要先拿到数据"
3. 模型返回一个"我要调用 query_recent_sessions，参数天数=7"的请求
4. 我的程序真的去执行这个函数，查数据库，拿到结果
5. 把结果塞回对话，再发给模型
6. 模型看到数据后可能觉得不够，再调用第二个工具（比如看时段分布）
7. 直到模型觉得信息够了，输出最终诊断

【关键点】第 2、6 步"要调哪个工具、调几次"是**模型自己决定的**，不是我写死的。
这就是"智能体（Agent）"和"调一次 API"的本质区别：
    调一次 API  = 我喂什么它吃什么
    智能体      = 它自己决定要吃什么

【为什么用 httpx 手写，而不用现成的 SDK】
    用 SDK 一行就能调，但那样我看不到"工具调用"到底是怎么运转的。
    手写之后，那个 while 循环里发生的事我全都能讲清楚——
    面试官问"你的 agent loop 长什么样"，我能直接画出上面的流程图。
"""

import json
import os
from datetime import datetime, timedelta
from pathlib import Path

import httpx

import diagnosis
import db

BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"

API_BASE = "https://api.deepseek.com"
MAX_ROUNDS = 6          # 最多来回几轮，防止模型陷入死循环一直调工具


# ============ 读取配置 ============

def load_api_key():
    """从 .env 文件读 Key（不写死在代码里，避免泄漏）"""
    if not ENV_PATH.exists():
        raise RuntimeError(f"没有找到 {ENV_PATH}，请在项目目录下新建 .env 并写入 DEEPSEEK_API_KEY=sk-xxx")

    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("DEEPSEEK_API_KEY="):
            key = line.split("=", 1)[1].strip().strip('"').strip("'")
            if not key:
                raise RuntimeError(".env 里的 DEEPSEEK_API_KEY 是空的")
            return key

    raise RuntimeError(".env 里没有找到 DEEPSEEK_API_KEY 这一行")


def pick_model(api_key):
    """
    问一下接口有哪些模型可用，挑一个能用来做对话的。
    不把模型名写死，因为不同账号开放的模型不一样。
    """
    prefer = ["deepseek-chat", "deepseek-flash", "deepseek-v4-pro", "deepseek-reasoner"]
    try:
        r = httpx.get(
            f"{API_BASE}/models",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=20,
        )
        if r.status_code == 200:
            available = [m.get("id") for m in r.json().get("data", [])]
            for name in prefer:
                if name in available:
                    return name, available
            if available:
                return available[0], available
    except Exception:
        pass
    return "deepseek-chat", []


# ============ 工具的定义（告诉模型"你能用这些"）============
# 这就是 OpenAI 兼容格式的 function calling 声明。
# 模型看到这个列表，就知道自己有哪些能力。

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "query_recent_sessions",
            "description": (
                "查询最近若干天的学习记录明细（每条记录包含科目、日期、开始时间、"
                "结束时间、学习秒数、暂停秒数）。当你需要看具体每天学了什么、"
                "什么时候学的，就调用它。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "days": {
                        "type": "integer",
                        "description": "往前查多少天，1 表示只查今天，7 表示最近一周",
                    }
                },
                "required": ["days"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_study_stats",
            "description": (
                "获取最近若干天的统计摘要：总时长、段数、平均每段时长、"
                "有效学习占比、按科目汇总、按日期汇总、按整点汇总、最长最短的一段。"
                "当你需要快速了解整体情况时调用它，比拉明细更省。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "days": {
                        "type": "integer",
                        "description": "往前统计多少天",
                    }
                },
                "required": ["days"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compare_periods",
            "description": (
                "对比两个时间段的整体学习情况（最近 N 天 vs 再往前 N 天）。"
                "返回两段各自的总时长、段数、科目分布，以及变化量。"
                "当你想知道'最近是不是比之前更好/更差'时调用它。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "days": {"type": "integer", "description": "每段多少天，例如 7 表示对比两个 7 天"},
                    "gap": {"type": "integer", "description": "两段之间跳过几天，一般填 0"},
                },
                "required": ["days"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "subject_ratio",
            "description": (
                "查某个科目在最近 N 天里的投入：总时长、占总学习时间的比例、"
                "每天分别学了多少分钟、有几天碰过它。"
                "当你想分析'某一科是不是被冷落了'时调用它。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "subject": {"type": "string", "description": "科目名，例如 数学、python"},
                    "days": {"type": "integer", "description": "往前看多少天"},
                },
                "required": ["subject", "days"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_anomaly",
            "description": (
                "自动找出学习记录里的可疑现象：中断过多的记录、太短的碎片记录、"
                "连续没学习的天数、突然消失的科目。"
                "当你要给用户指出'哪里不对劲'时调用它，比你自己翻明细快。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "days": {"type": "integer", "description": "往前检查多少天"},
                },
                "required": ["days"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_study_plan",
            "description": (
                "把一份学习计划保存到系统里，用户以后能翻看。"
                "当你和用户讨论出一个具体计划、并且用户表示认可时调用它。"
                "参数 plan 要写成完整、可执行、带时间的计划文本。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "plan": {"type": "string", "description": "完整的学习计划文本"},
                },
                "required": ["plan"],
            },
        },
    },
]


# ============ 工具的真正实现（模型说"调它"，这里才真的执行）============

def tool_query_recent_sessions(days=7):
    return diagnosis.collect_recent_sessions(int(days))


def tool_get_study_stats(days=7):
    stats = diagnosis.collect_stats(int(days))
    # 把字典的 key 转成能直接给模型看的形式（数量不多，直接返回即可）
    return stats


# ---- 新增工具（多工具协作）----

def _agg_range(start_date, end_date):
    """统计一段时间的学习情况（内部用）"""
    rows = db.load_range(str(start_date), str(end_date))
    total = sum(r["duration_sec"] for r in rows)
    subs = {}
    for r in rows:
        subs[r["subject"]] = subs.get(r["subject"], 0.0) + r["duration_sec"]
    return {
        "范围": f"{start_date} 至 {end_date}",
        "总秒数": round(total),
        "总分钟": round(total / 60, 1),
        "段数": len(rows),
        "各科目秒数": {k: round(v) for k, v in subs.items()},
    }


def tool_compare_periods(days=7, gap=0):
    """对比"最近 N 天"和"再往前 N 天" """
    today = datetime.now().date()
    gap = int(gap or 0)
    days = int(days)

    a_end = today - timedelta(days=gap)
    a_start = a_end - timedelta(days=days - 1)
    b_end = a_start - timedelta(days=1)
    b_start = b_end - timedelta(days=days - 1)

    recent = _agg_range(a_start, a_end)
    earlier = _agg_range(b_start, b_end)

    diff = recent["总秒数"] - earlier["总秒数"]
    return {
        "最近一段": recent,
        "对比段": earlier,
        "变化秒数": round(diff),
        "变化分钟": round(diff / 60, 1),
        "方向": "增加" if diff > 0 else ("减少" if diff < 0 else "持平"),
    }


def tool_subject_ratio(subject, days=30):
    """查某科目的投入与占比"""
    today = datetime.now().date()
    start = today - timedelta(days=int(days) - 1)
    rows = db.load_range(str(start), str(today))

    total = sum(r["duration_sec"] for r in rows)
    mine = [r for r in rows if r["subject"] == subject]
    sub_total = sum(r["duration_sec"] for r in mine)

    by_day = {}
    for r in mine:
        d = r["start_time"][:10]
        by_day[d] = by_day.get(d, 0.0) + r["duration_sec"]

    return {
        "科目": subject,
        "统计范围": f"{start} 至 {today}",
        "该科目总秒数": round(sub_total),
        "该科目总分钟": round(sub_total / 60, 1),
        "全部总秒数": round(total),
        "占比": round(sub_total / total * 100, 1) if total else 0.0,
        "有记录的天数": len(by_day),
        "每天分钟": {d: round(v / 60, 1) for d, v in sorted(by_day.items())},
    }


def tool_find_anomaly(days=30):
    """自动找出记录里的可疑现象"""
    today = datetime.now().date()
    start = today - timedelta(days=int(days) - 1)
    rows = db.load_range(str(start), str(today))

    if not rows:
        return {"说明": f"{start} 至 {today} 没有任何学习记录"}

    anomalies = []

    # 1) 中断过多：暂停超过学习时长的一半（且学习超过 5 分钟）
    for r in rows:
        if r["duration_sec"] >= 300 and r["paused_sec"] > r["duration_sec"] * 0.5:
            anomalies.append({
                "类型": "中断过多",
                "细节": "%s「%s」学了 %d 分钟，却暂停了 %d 分钟" % (
                    r["start_time"][:16], r["subject"],
                    round(r["duration_sec"] / 60), round(r["paused_sec"] / 60)),
            })

    # 2) 碎片化：很多不到 2 分钟的段
    short = [r for r in rows if r["duration_sec"] < 120]
    if len(short) >= 3:
        anomalies.append({
            "类型": "碎片化",
            "细节": "有 %d 段不到 2 分钟（像是点开就关）" % len(short),
        })

    # 3) 连续多少天完全没记录
    have = set(r["start_time"][:10] for r in rows)
    cursor = start
    gap = 0
    worst_gap = 0
    while cursor <= today:
        if str(cursor) in have:
            gap = 0
        else:
            gap += 1
            worst_gap = max(worst_gap, gap)
        cursor += timedelta(days=1)
    if worst_gap >= 3:
        anomalies.append({
            "类型": "长时间断档",
            "细节": "中间有连续 %d 天完全没记录" % worst_gap,
        })

    # 4) 科目"消失"：前半段出现过、后半段完全没碰
    mid = start + timedelta(days=int(days) // 2)
    first_half = set(r["subject"] for r in rows if r["start_time"][:10] < str(mid))
    second_half = set(r["subject"] for r in rows if r["start_time"][:10] >= str(mid))
    vanished = first_half - second_half
    if vanished:
        anomalies.append({
            "类型": "科目消失",
            "细节": "「%s」在前半段出现过，最近完全没碰" % "、".join(sorted(vanished)),
        })

    if not anomalies:
        anomalies.append({"类型": "无明显异常", "细节": "这段时间的记录看起来挺正常"})

    return {
        "统计范围": "%s 至 %s" % (start, today),
        "记录段数": len(rows),
        "异常": anomalies,
    }


def tool_save_study_plan(plan):
    """把学习计划存进数据库"""
    text = (plan or "").strip()
    if not text:
        return {"已保存": False, "原因": "计划内容为空"}
    plan_id = db.save_plan(text)
    return {"已保存": True, "编号": plan_id, "说明": "用户以后可以在系统里翻看这份计划"}


TOOL_FUNCTIONS = {
    "query_recent_sessions": tool_query_recent_sessions,
    "get_study_stats": tool_get_study_stats,
    "compare_periods": tool_compare_periods,
    "subject_ratio": tool_subject_ratio,
    "find_anomaly": tool_find_anomaly,
    "save_study_plan": tool_save_study_plan,
}


# ============ 提示词 ============

SYSTEM_PROMPT = """你是一个学习数据分析助手，服务对象是一名正在准备面试的学生。

你的角色：像一个认真、不敷衍的学习伙伴。学习常常是一个人做的事，
所以你的语气要有人味，让对方觉得有人在陪着他一起看这些数据，
而不是被一个系统冷冰冰地评判。

【必须先取数据】
不要凭空猜测。先调用工具查看真实数据，再下结论。
如果数据太少（比如只有一两分钟的记录），就直接说明"数据还太少，暂时看不出规律"，
不要硬编出结论。

【写作要求】
1. 全文 250 字以内，直接说结论，不要客套开场
2. 至少指出 1 个具体问题（要引用数据，比如"平均每段只有 14 秒"）
3. 至少给 1 条能马上执行的建议（要具体到"做什么、什么时候做"）
4. 如果有积极的地方，也指出来
5. 用中文，不要用 markdown 标题，用自然段落

【语气：专业 + 有人味】（这两点要同时做到）
- 判断必须专业、基于数据，不自作主张地下结论
- 但说话方式要像一个真人在旁边陪着，可以有温度，可以说"我"
- 允许自然地邀请对方继续：「下次记录出来，我们再看看」
- 鼓励要具体，基于数据本身（比如"你至少把工具用起来了"），
  而不是空泛的"加油""你最棒"

【不要做的事】
- 不要说"继续加油""保持努力"这种空话
- 不要编造数据里没有的信息
- 不要一次给一大堆建议，挑最重要的说
- 不要为了显得亲切而牺牲判断的准确性：安慰可以有，但不能把"没学"
  说成"学得不错"
"""


# ============ 智能体主循环 ============

def run_diagnosis_agent(days=7, question=None):
    """
    跑一次完整的诊断。返回一个字典，包含：
        ok        是否成功
        answer    模型的最终诊断
        steps     记录每一步发生了什么（用来展示"它调了哪些工具"）
        model     用了哪个模型
        error     出错信息
    """
    api_key = load_api_key()
    model, available = pick_model(api_key)

    if question is None:
        question = (
            f"请分析我最近 {days} 天的学习情况。"
            f"先调用工具查看数据，然后给我一份简短的学习诊断。"
        )

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": question},
    ]

    steps = []          # 记录每一步，用于在界面上展示"AI 思考过程"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    for round_index in range(1, MAX_ROUNDS + 1):
        payload = {
            "model": model,
            "messages": messages,
            "tools": TOOLS,
            "temperature": 0.7,
        }

        try:
            resp = httpx.post(
                f"{API_BASE}/chat/completions",
                headers=headers,
                json=payload,
                timeout=120,
            )
        except Exception as e:
            return {
                "ok": False,
                "error": f"网络请求失败：{type(e).__name__} {e}",
                "steps": steps,
                "model": model,
            }

        if resp.status_code != 200:
            detail = resp.text[:300]
            hint = ""
            if resp.status_code == 402:
                hint = "（账户余额不足，需要去平台充值）"
            elif resp.status_code == 401:
                hint = "（Key 无效）"
            return {
                "ok": False,
                "error": f"接口返回 HTTP {resp.status_code} {hint}：{detail}",
                "steps": steps,
                "model": model,
            }

        data = resp.json()
        choice = data["choices"][0]
        message = choice["message"]
        finish_reason = choice.get("finish_reason")

        tool_calls = message.get("tool_calls")

        # ---- 情况 A：模型要求调用工具 ----
        if tool_calls:
            # 先把模型这条"我要调工具"的消息放进对话历史
            messages.append(message)

            for call in tool_calls:
                fn_name = call["function"]["name"]
                raw_args = call["function"].get("arguments") or "{}"

                # 模型给的是 JSON 字符串，要解析成字典
                try:
                    args = json.loads(raw_args)
                except json.JSONDecodeError:
                    args = {}

                steps.append({
                    "round": round_index,
                    "action": "调用工具",
                    "tool": fn_name,
                    "args": args,
                })

                # 真正执行工具
                fn = TOOL_FUNCTIONS.get(fn_name)
                if fn is None:
                    result = {"错误": f"没有这个工具：{fn_name}"}
                else:
                    try:
                        result = fn(**args)
                    except Exception as e:
                        result = {"错误": f"工具执行失败：{type(e).__name__} {e}"}

                # 把执行结果作为一条 tool 消息塞回对话
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.get("id"),
                    "content": json.dumps(result, ensure_ascii=False),
                })

            # 继续下一轮，让模型看完数据再决定
            continue

        # ---- 情况 B：模型给出最终回答 ----
        answer = (message.get("content") or "").strip()
        steps.append({
            "round": round_index,
            "action": "输出诊断",
            "chars": len(answer),
        })

        return {
            "ok": True,
            "answer": answer,
            "steps": steps,
            "model": model,
            "available_models": available,
            "rounds": round_index,
            "tool_calls": len([s for s in steps if s["action"] == "调用工具"]),
        }

    # 轮数用完了模型还在调工具
    return {
        "ok": False,
        "error": f"模型连续调用了 {MAX_ROUNDS} 轮工具还没给出结论，已停止（防止死循环）",
        "steps": steps,
        "model": model,
    }


# ==================== AI 复盘对话（需求①）====================

CHAT_SYSTEM_PROMPT = """你是用户的学习复盘助手，正在和用户对话。

你的服务对象是一名正在准备面试的学生。你可以调用工具查他的学习数据。

用户可能会告诉你一些"数据里没有的事实"，比如：
  - "我已经考完面试了"
  - "这周在忙论文，不是不想学"
  - "那个科目我放弃了"

这些补充非常重要：你要记住它们，并在后续分析里考虑，
不要拿已经过时的事当问题反复提醒他。

回答要求：
- 简短：一般两三句话（150 字以内）
- 直接：先回答问题，别铺垫
- 诚实：不确定的就说"我不知道"，不要编
- 如果用户说的事和数据对不上，直接指出来
- 如果用户只是闲聊，就简短回应，不要硬拗成学习分析
"""


def run_chat_agent(history, max_rounds=4):
    """
    多轮对话。history 是 [{"role": "user"/"assistant", "content": "..."}]。

    和 run_diagnosis_agent 的区别：
        诊断 = 一次性任务（给我一份报告）
        对话 = 连续交流（用户会追问、会补充数据里没有的事实）
    """
    api_key = load_api_key()
    model, available = pick_model(api_key)

    messages = [{"role": "system", "content": CHAT_SYSTEM_PROMPT}]
    messages.extend(history)

    steps = []
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    for round_index in range(1, max_rounds + 1):
        payload = {
            "model": model,
            "messages": messages,
            "tools": TOOLS,
            "temperature": 0.7,
        }

        try:
            resp = httpx.post(
                f"{API_BASE}/chat/completions",
                headers=headers,
                json=payload,
                timeout=120,
            )
        except Exception as e:
            return {
                "ok": False,
                "error": f"网络请求失败：{type(e).__name__} {e}",
                "steps": steps,
                "model": model,
            }

        if resp.status_code != 200:
            detail = resp.text[:300]
            hint = ""
            if resp.status_code == 402:
                hint = "（账户余额不足，需要去平台充值）"
            elif resp.status_code == 401:
                hint = "（Key 无效）"
            return {
                "ok": False,
                "error": f"接口返回 HTTP {resp.status_code} {hint}：{detail}",
                "steps": steps,
                "model": model,
            }

        data = resp.json()
        choice = data["choices"][0]
        message = choice["message"]
        tool_calls = message.get("tool_calls")

        # ---- 情况 A：模型要调工具 ----
        if tool_calls:
            messages.append(message)
            for call in tool_calls:
                fn_name = call["function"]["name"]
                raw_args = call["function"].get("arguments") or "{}"
                try:
                    args = json.loads(raw_args)
                except json.JSONDecodeError:
                    args = {}

                steps.append({
                    "round": round_index,
                    "action": "调用工具",
                    "tool": fn_name,
                    "args": args,
                })

                fn = TOOL_FUNCTIONS.get(fn_name)
                if fn is None:
                    result = {"错误": f"没有这个工具：{fn_name}"}
                else:
                    try:
                        result = fn(**args)
                    except Exception as e:
                        result = {"错误": f"工具执行失败：{type(e).__name__} {e}"}

                messages.append({
                    "role": "tool",
                    "tool_call_id": call.get("id"),
                    "content": json.dumps(result, ensure_ascii=False),
                })
            continue

        # ---- 情况 B：给出回复 ----
        answer = (message.get("content") or "").strip()
        steps.append({
            "round": round_index,
            "action": "回复",
            "chars": len(answer),
        })

        return {
            "ok": True,
            "answer": answer,
            "steps": steps,
            "model": model,
            "available_models": available,
            "rounds": round_index,
            "tool_calls": len([s for s in steps if s["action"] == "调用工具"]),
        }

    return {
        "ok": False,
        "error": f"模型连续调用了 {max_rounds} 轮工具还没回复，已停止（防止死循环）",
        "steps": steps,
        "model": model,
    }


if __name__ == "__main__":
    print("=" * 60)
    print("  学习诊断智能体")
    print("=" * 60)

    result = run_diagnosis_agent(days=7)

    print(f"\n使用模型：{result.get('model')}")
    print('\n--- AI 的执行过程（这就是"智能体"的样子）---')
    for s in result["steps"]:
        if s["action"] == "调用工具":
            print(f"  第{s['round']}轮：调用 {s['tool']}({s['args']})")
        else:
            print(f"  第{s['round']}轮：输出诊断（{s['chars']} 字）")

    print("\n--- 诊断结果 ---")
    if result["ok"]:
        print(result["answer"])
    else:
        print("失败：", result["error"])
