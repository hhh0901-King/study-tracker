# -*- coding: utf-8 -*-
"""
study-tracker  设置存储
========================

把用户设置存在 data/settings.json 里，程序重启后依然生效。

设置项：
    theme            配色方案：mint(薄荷) / sky(天青) / lotus(藕荷) / apricot(杏橙) / matcha(抹茶)
    heartbeat        自动保存心跳间隔（秒）：5 / 300 / 600
    diagnosis_days   AI 诊断默认看几天：7 / 14 / 30
    time_format      计时器显示格式：sec(到秒) / min(只到分)
    model            AI 模型名（空字符串 = 自动选择可用的）
"""

import json
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")

DEFAULTS = {
    "theme": "mint",
    "heartbeat": 300,
    "diagnosis_days": 7,
    "time_format": "sec",
    "model": "",
}

# 允许的取值范围（防止前端传来奇怪的值把程序搞坏）
ALLOWED = {
    "theme": {"mint", "sky", "lotus", "apricot", "matcha"},
    "heartbeat": {5, 300, 600},
    "diagnosis_days": {7, 14, 30},
    "time_format": {"sec", "min"},
}


def load():
    """
    读设置。
    文件不存在、读不动、或内容损坏时，一律返回默认值（不能让程序因为设置文件崩掉）。
    """
    if not os.path.exists(SETTINGS_FILE):
        return dict(DEFAULTS)

    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return dict(DEFAULTS)

    result = dict(DEFAULTS)
    if isinstance(data, dict):
        for key, value in data.items():
            if key in DEFAULTS:
                result[key] = value
    return result


def save(new_settings):
    """
    保存设置。
    只接受已知的键，并对有取值范围的键做校验 —— 非法值直接忽略（保留原值）。
    """
    current = load()

    for key, value in (new_settings or {}).items():
        if key not in DEFAULTS:
            continue
        if key in ALLOWED and value not in ALLOWED[key]:
            continue
        current[key] = value

    os.makedirs(DATA_DIR, exist_ok=True)
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(current, f, ensure_ascii=False, indent=2)
    return current


if __name__ == "__main__":
    print("当前设置（文件：%s）" % SETTINGS_FILE)
    print(json.dumps(load(), ensure_ascii=False, indent=2))
