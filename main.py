# -*- coding: utf-8 -*-
"""
study-tracker  M3：程序入口
============================

运行这个文件，就会在你的电脑上启动一个"网站服务器"。
然后用浏览器（电脑或手机）打开它给的网址，就能看到计时界面。

它做了三件事：
    1. 创建 FastAPI 应用（这就是我们用的 Python 后端框架）
    2. 把 api.py 里的那些接口挂上去
    3. 把 static/index.html 作为首页提供给浏览器

启动命令（在项目目录下）：
    .venv\\Scripts\\python.exe main.py
"""

import os
import socket
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

import api
import db

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
PORT = 8000


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    应用的生命周期钩子。
    yield 之前 = 启动时要干的事；yield 之后 = 关闭时要干的事。
    这是 FastAPI 现在的推荐写法（旧的 @app.on_event 已经标记为过时）。
    """
    db.init_db()          # 启动时确保数据库和表都建好
    yield
    # 这里暂时不需要做关闭清理


app = FastAPI(title="study-tracker", description="学习计时器后端", lifespan=lifespan)

# 把 api.py 里定义的接口注册进应用
app.include_router(api.router)


@app.get("/")
def index():
    """访问首页，返回那个 HTML 文件"""
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


# 其他静态文件（目前只有首页，将来加 CSS/JS 文件也能直接用）
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def local_ip():
    """
    查出这台电脑在局域网里的 IP，用来告诉你怎么用手机打开。
    原理：连一个外部地址（不会真的发数据），系统会自动选用本机对外的网卡，
    再读一下这个连接的本地地址，就拿到局域网 IP 了。
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return None
    finally:
        s.close()


if __name__ == "__main__":
    print("=" * 56)
    print("  study-tracker 学习计时器  ——  服务启动中")
    print("=" * 56)
    print(f"  电脑上打开：http://127.0.0.1:{PORT}")
    ip = local_ip()
    if ip:
        print(f"  手机上打开：http://{ip}:{PORT}   （需要和电脑连同一个 WiFi）")
    print("  接口文档　：http://127.0.0.1:%d/docs" % PORT)
    print("  想停止服务：在这个窗口按 Ctrl + C")
    print("=" * 56)

    # reload=False：改代码后需要手动重启（对新手来说更简单、更不容易出错）
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="info")
