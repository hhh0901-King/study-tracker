# -*- coding: utf-8 -*-
"""
M5 第一步验收：检查 AI 接口能不能用
=====================================

这个脚本会回答三个问题：
    1. Key 读到了吗？（只显示前后几位，不打印全文）
    2. 这个 Key 能用吗？
    3. 能调用哪些模型？

它只读 .env，不会写任何东西，也不会打印你的完整 Key。
"""

import os
import sys
from pathlib import Path

try:
    import httpx
except ImportError:
    print("缺少 httpx 库，请先运行：python -m pip install httpx")
    sys.exit(1)

BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"


def mask(key):
    """把 Key 打码显示，只留前后几位"""
    if len(key) <= 12:
        return key[:3] + "*" * max(0, len(key) - 3)
    return f"{key[:7]}...{key[-4:]}（共 {len(key)} 个字符）"


def load_env():
    """从 .env 文件里读配置（不用装额外库，手写几行就够了）"""
    if not ENV_PATH.exists():
        print(f"[X] 没有找到文件：{ENV_PATH}")
        print("    请在这个目录下新建 .env 文件，里面写：")
        print("    DEEPSEEK_API_KEY=sk-你的完整key")
        return None

    values = {}
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip().strip('"').strip("'")
    return values


def main():
    print("=" * 60)
    print("  AI 接口验收")
    print("=" * 60)

    # ---- 1. 读 .env ----
    values = load_env()
    if not values:
        return

    key = values.get("DEEPSEEK_API_KEY", "")

    if not key:
        print("[X] .env 里没有找到 DEEPSEEK_API_KEY 这一行")
        print("    文件里应该有一行：DEEPSEEK_API_KEY=sk-xxxxxx")
        return

    if "*" in key:
        print(f"[X] Key 里含有星号（*），说明你复制的是打码后的显示值")
        print(f"    当前读到的是：{mask(key)}")
        print("    请到平台上【新建密钥】，复制弹出的完整那一串")
        return

    if not key.startswith("sk-"):
        print(f"[!] 注意：这个 Key 不是以 sk- 开头（当前：{mask(key)}）")
        print("    不一定是 DeepSeek 官方的 Key，但也可能有别的平台用这种格式。")

    print(f"\n[1/3] 读取 Key：成功")
    print(f"      {mask(key)}")

    # ---- 2. 调一次最小请求，看 Key 能不能用 ----
    base = "https://api.deepseek.com"
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }

    print(f"\n[2/3] 测试连接：{base}")

    # 先试模型列表
    models = None
    try:
        r = httpx.get(f"{base}/models", headers=headers, timeout=20)
        print(f"      GET /models -> HTTP {r.status_code}")
        if r.status_code == 200:
            data = r.json()
            models = [m.get("id") for m in data.get("data", [])]
            print(f"      可用模型：{models}")
        elif r.status_code == 401:
            print("      401 = Key 无效，或者不是 DeepSeek 官方的 Key")
        elif r.status_code == 403:
            print("      403 = Key 被拒绝（可能已删除、或权限不足）")
        else:
            print(f"      返回内容：{r.text[:200]}")
    except Exception as e:
        print(f"      连接失败：{type(e).__name__} {e}")
        print("      （检查网络，或者这个 Key 属于别的平台）")
        return

    # ---- 3. 真正发一条消息，验证能对话 + 顺便看额度 ----
    print(f"\n[3/3] 发一条测试消息（这会消耗极少量额度）")
    payload = {
        "model": "deepseek-chat",
        "messages": [
            {"role": "user", "content": "只回复四个字：连接正常"}
        ],
        "max_tokens": 20,
    }

    try:
        r = httpx.post(f"{base}/chat/completions", headers=headers,
                       json=payload, timeout=60)
        print(f"      POST /chat/completions -> HTTP {r.status_code}")

        if r.status_code == 200:
            data = r.json()
            reply = data["choices"][0]["message"]["content"]
            usage = data.get("usage", {})
            print(f"      模型回复：{reply.strip()}")
            print(f"      本次消耗：输入 {usage.get('prompt_tokens')} tokens，"
                  f"输出 {usage.get('completion_tokens')} tokens")
            print("\n" + "=" * 60)
            print("结论：Key 可用，AI 接口通了，可以开始写智能体了")
            print("=" * 60)

        elif r.status_code == 402:
            print("      402 = 余额不足。需要去平台充值（充 10 元就够这个项目用很久）")
            print(f"      返回内容：{r.text[:300]}")

        elif r.status_code == 401:
            print("      401 = Key 无效")
            print(f"      返回内容：{r.text[:300]}")

        elif r.status_code == 400:
            print("      400 = 请求格式有问题，把下面内容发给对方看")
            print(f"      返回内容：{r.text[:300]}")

        else:
            print(f"      返回内容：{r.text[:300]}")

    except Exception as e:
        print(f"      请求失败：{type(e).__name__} {e}")

    print("\n提示：账户余额请到平台控制台的「费用/用量」页面查看，")
    print("      接口本身通常查不到余额。")


if __name__ == "__main__":
    main()
