# 干就完了 · 学习计时器

> 原名 study-tracker。一个给备考学生用的学习计时工具 + AI 复盘助手。

输入科目就开始计时，可以暂停，学完自动存进本地数据库；
能按天看学习分布，也能按周/月看趋势；
还能让 AI **自己调用多个工具**读你的记录、找出问题、给建议，
并且能跟 AI **对话**，补充那些"数据里看不到"的事实。

---

## 它能做什么

### 计时
- **自由计时**：正计时，不是番茄钟，想学多久学多久
- **暂停 / 继续**：暂停期间的时间不计入学习时长
- **跨零点自动按天切分**：23:50 学到次日 00:30，自动拆成两天各一条
- **自动保存（心跳）**：每次开始/暂停/继续都写存档，并按设置的间隔更新心跳；
  程序意外关闭后重启，会提示你 **继续计时 / 结束并保存 / 放弃这段**
- **科目历史下拉**：输入框会列出你用过的科目，避免 `python` / `Python` / `py` 变成三个科目

### 提醒
- **暂停超过 10 分钟** → 系统通知 + 页面横幅（一键「继续计时」）
- **单段超过 2 小时还没结束** → 系统通知 + 页面横幅（一键「结束并保存」）
- 两种提醒都是**双保险**：能弹系统通知就弹，同时页面顶部显示横幅

### 历史查询（按天）
- 按日期查看任意一天（下拉选择）
- 各科占比**饼图** + 学习时段**柱状图**
  - 柱状图**按实际时间切分**：14:00 学 114 分钟 → 14 点 60 分 + 15 点 54 分（每小时最多 60 分钟）
- 记录可**修改 / 删除**（点铅笔行内展开编辑；删除有二次确认）
- **时间校验**：结束时间早于开始时间会被前端弹窗拦住，后端也会拒绝（HTTP 400）
- 可**手动新增记录**（完全忘了开计时器时的补录）

### 学习分析（按时间段）
- 可选最近 **7 / 14 / 30 / 90 天**
- 三种图表切换：**折线图**（每天时长）/ **柱状图** / **科目占比饼图**
- 顶部摘要卡：总学习时长、日均、有记录天数、最多的一天

### AI 复盘（诊断 + 对话）
- **学习诊断**：自己选分析几天（1-365 天，带 7/14/30/90 快捷按钮），
  模型自主决定调哪些工具、调几次
- **对话**：告诉 AI 数据里看不到的事，比如「面试已经考完了」「这周在忙论文」，
  它会记住并调整判断，不再拿过时的事反复提醒你
  - 对话存数据库，**只保留最近 20 条**（避免上下文无限膨胀、也省钱）

### AI 工具（多工具协作）
模型不是被动总结，而是**自己决定调哪些工具、调几次**：

| 工具 | 作用 |
|---|---|
| `query_recent_sessions` | 查学习记录明细 |
| `get_study_stats` | 查统计摘要 |
| `compare_periods` | 对比两个时间段（最近 7 天 vs 再往前 7 天） |
| `subject_ratio` | 查某科目的投入、占比、每天分布 |
| `find_anomaly` | 自动找异常：中断过多、碎片化、长时间断档、科目消失 |
| `save_study_plan` | 把讨论出的学习计划存进数据库 |

（还有不花钱的**规则版诊断**，见 `diagnosis.py`，作为 AI 不可用时的降级方案。）

### 设置
- **5 套淡雅配色**：薄荷 / 天青 / 藕荷 / 杏橙 / 抹茶
- **自动保存间隔**：每 5 秒 / 5 分钟 / 10 分钟（越短越安全，越费电）
- **AI 诊断默认天数**：7 / 14 / 30 天
- **计时器显示格式**：显示到秒 / 只显示到分
- **AI 模型**：自动（推荐）/ deepseek-flash / deepseek-v4-pro

### 数据
- **导出 CSV**（带 BOM，Excel 打开中文不乱码）
- **一键备份数据库**（存到 `data/backups/`，文件名带时间戳）

---

## 怎么运行

### 准备（只需做一次）

1. 装好 Python 3.10 以上版本
2. 在项目目录下建虚拟环境并装依赖：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install fastapi "uvicorn[standard]" httpx
```

### 配置 AI（想用「AI 复盘」才需要）

在项目目录下新建名为 **`.env`** 的文件，写入一行：

```
DEEPSEEK_API_KEY=sk-你的key
```

Key 到 https://platform.deepseek.com 注册后在「API keys」里新建获取。

**注意**：`.env` 只显示一次完整 Key，创建后立刻复制；不要把 Key 写进代码或提交到 GitHub。

### 启动

```powershell
python main.py
```

- **电脑上打开**：http://127.0.0.1:8000
- **手机上打开**：http://电脑的局域网IP:8000 （手机要和电脑连同一个 WiFi）
- **接口文档**：http://127.0.0.1:8000/docs
- **停止服务**：运行窗口按 `Ctrl + C`，或点 PyCharm 的红色方块

> ⚠️ **改完代码要重启服务**，否则浏览器里还是旧版本。

### 自检脚本

```powershell
python _check_db.py      # 数据库层
python _check_web.py     # 所有后端接口（含 AI 接口，会真实调用一次）
python _check_ai.py      # 只检查 AI 的 Key 能不能用
python runtime.py        # 看看有没有"未结束的计时"存档
python config.py         # 打印当前设置
```

---

## 文件说明

| 文件 | 作用 |
|---|---|
| `main.py` | 程序入口：启动网页服务 |
| `api.py` | 后端接口：计时状态、历史增删改、设置、导出、AI 诊断、AI 对话、趋势 |
| `db.py` | 数据库层：**唯一直接碰数据库的文件**；含跨零点切分 |
| `runtime.py` | 计时状态持久化：自动保存、心跳、恢复 |
| `config.py` | 用户设置读写（`data/settings.json`） |
| `agent.py` | AI 智能体：工具声明、诊断循环、对话循环、失控保护 |
| `diagnosis.py` | 规则版诊断（不花钱的降级方案） |
| `static/index.html` | 前端：左侧边栏 + 四个视图 + 五套配色（单文件） |
| `timer_v1/v2/v3.py` | 命令行版三代（保留下来看迭代过程） |
| `_check_*.py` | 自检脚本 |
| `.env` | AI 的 Key（**不要提交**） |
| `data/study.db` | SQLite 数据库 |
| `data/settings.json` | 用户设置 |
| `data/current_session.json` | 计时存档（用于意外关闭后恢复） |
| `data/backups/` | 数据库备份 |

---

## 后端接口一览

### 计时
| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/api/state` | 当前状态 + 今日统计 + 时段分布 + 设置 + 恢复提示（前端每 3 秒调） |
| POST | `/api/start` | 开始一段学习（body: `{"subject":"数学"}`） |
| POST | `/api/pause` | 暂停 |
| POST | `/api/resume` | 继续 |
| POST | `/api/finish` | 结束并保存（跨零点自动拆） |

### 意外关闭恢复
| 方法 | 路径 | 作用 |
|---|---|---|
| POST | `/api/recover/continue` | 继续计时（保留已学时间，关闭期间算暂停） |
| POST | `/api/recover/finish` | 结束并保存（结束时间 = 最后心跳） |
| POST | `/api/recover/discard` | 放弃这段 |

### 历史 / 分析
| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/api/dates` | 所有有记录的日期 |
| GET | `/api/day?date=YYYY-MM-DD` | 某天的记录 + 占比 + 时段分布 |
| GET | `/api/trend?start=&end=` | 日期范围内每天的学习时长（折线图数据，没记录的天补 0） |
| GET | `/api/history?limit=20` | 最近记录 |
| GET | `/api/stats/subjects?date=` | 按科目汇总（饼图数据） |
| GET | `/api/subjects` | 用过的科目（输入框下拉用） |
| POST | `/api/sessions` | 新增记录（结束早于开始 → 400） |
| PUT | `/api/sessions/{id}` | 修改记录（结束早于开始 → 400） |
| DELETE | `/api/sessions/{id}` | 删除记录 |

### AI 复盘
| 方法 | 路径 | 作用 |
|---|---|---|
| POST | `/api/diagnosis?days=7` | 学习诊断（慢，10-40 秒，会花钱） |
| GET | `/api/chat` | 读最近对话（最多 20 条） |
| POST | `/api/chat` | 发一条消息，AI 回复（body: `{"message":"..."}`） |
| DELETE | `/api/chat` | 清空对话 |

### 设置 / 数据
| 方法 | 路径 | 作用 |
|---|---|---|
| GET / POST | `/api/settings` | 读 / 写设置 |
| GET | `/api/export/csv` | 导出 CSV |
| POST | `/api/backup` | 立即备份数据库 |
| GET | `/api/backups` | 列出已有备份 |

---

## 数据库表

```sql
CREATE TABLE sessions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    subject       TEXT    NOT NULL,          -- 科目
    start_time    TEXT    NOT NULL,          -- '2026-10-12 15:30:00'
    end_time      TEXT    NOT NULL,
    duration_sec  REAL    NOT NULL,          -- 净学习秒数（已扣暂停）
    paused_sec    REAL    NOT NULL DEFAULT 0,
    created_at    TEXT    NOT NULL
);

CREATE TABLE study_plans (                   -- AI 生成的学习计划
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    plan        TEXT    NOT NULL,
    created_at  TEXT    NOT NULL
);

CREATE TABLE chat_messages (                 -- AI 复盘对话（只保留最近 20 条）
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    role        TEXT    NOT NULL,            -- 'user' 或 'assistant'
    content     TEXT    NOT NULL,
    created_at  TEXT    NOT NULL
);
```

---

## 已知局限

写在明处，比藏着好：

1. **单用户**：没有账号体系，局域网内谁访问都能看和改
2. **挡不住挂机**：不点暂停就挂着计时器去干别的，程序不知道
3. **忘记结束会记超长**：现在有「超 2 小时提醒」，但还是需要你点一下
4. **AI 诊断无缓存**：同样的数据重复问会重复花钱
5. **备份不能一键恢复**：只能手动把 `data/backups/` 里的文件复制回去
6. **只能在同一局域网访问**：用流量访问不了（家用宽带通常没有公网 IP）
7. **系统通知可能被系统静音**：Windows 专注助手 / 勿扰模式下通知不显示（横幅仍然会出现）
8. **智能计时（锁屏暂停/解锁继续）没做**：网页无法可靠检测 Windows 锁屏，只能退而求其次用"页面隐藏"近似，但会误判"切标签查资料"
9. **服务器重启会丢"进行中"的计时**：现在有存档恢复，但如果存档间隔是 10 分钟，最坏会丢 10 分钟

---

## 技术栈

Python 3.14 · FastAPI · Uvicorn · SQLite · 原生 HTML/CSS/JavaScript（手写 SVG 饼图/折线图/柱状图）· DeepSeek API（function calling 工具调用）
