# stock_save

雪球个股分钟线数据保存 + Web 图表展示服务：定时抓取分钟线按日期落盘，FastAPI 提供网页图表与 Cookie 配置，保存 / 失败时通过 wxPusher 通知。

## 环境要求

- Python ≥ 3.12
- 依赖：`fastapi>=0.143.0`、`uvicorn>=0.54.0`、`httpx>=0.28.1`、`jinja2>=3.1.6`、`python-dotenv>=1.2.4`
- 使用 uv 管理虚拟环境；Web 图表使用本地 Chart.js（`static/`），无需联网 CDN。

## 快速开始

### 本地运行

```bash
uv sync

# 抓取一次分钟线并落盘（CLI 任务）
uv run cli

# 启动 Web 服务（0.0.0.0:8000）
uv run web
```

### Docker Compose 部署

```powershell
# Windows（PowerShell）
.\run.ps1

# Linux / macOS
./run.sh
```

脚本会按需编译镜像并 `docker compose up -d`；容器内 Web 端口 8000，Compose 映射到宿主机 `8810`。

## 配置

`.env`（模板见 `.env.example`）：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `STOCK_SYMBOL` | `SH603533` | 股票代码 |
| `WXPUSHER_APP_TOKEN` | 空 | wxPusher appToken |
| `WXPUSHER_UIDS` | 空 | wxPusher 接收人 uids |

Cookie 存放在 `config/cookie.json`：`xq_a_token`、`u`，可在网页「Cookie」页填写 / 测试，或手动放置。

## 用法 / 参数

### CLI（`uv run cli`）

读取 `config/cookie.json` → 调雪球接口取分钟线 → 按日期存 `data/YYYY-MM-DD.json` → wxPusher 通知：

- 文件已存在且内容相同：跳过保存并通知「已存在」。
- 文件已存在但内容不同：覆盖保存并通知「已覆盖」。
- Cookie 未配置 / 获取失败：记录日志并推送失败通知。

### Web 页面与接口

| 路径 | 方法 | 说明 |
|---|---|---|
| `/` | GET | 首页，四个入口（Cookie 管理 / 今日实时 / 连续趋势 / 多轴对比）+ 最近 5 个数据文件 |
| `/cookie` | GET | Cookie 配置 / 测试页 |
| `/chart` | GET | 分钟线图表页，`?mode=today\|trend\|compare`，`?weeks=1~4`（trend 默认 2） |
| `/api/stock-data` | GET | 返回周 / 日维度分钟线 JSON，附带 `today` 今日快照 |
| `/api/files/recent` | GET | 最近文件列表 |
| `/api/cookie` | PUT | 保存 Cookie 到 `config/cookie.json` |
| `/api/cookie/test` | POST | 用填写的 Cookie 测试取数，有效时按规则落盘当天数据 |

## 功能 / 行为说明

- 数据按交易日存为 `data/YYYY-MM-DD.json`；图表按本周 / 上周 / 前几周聚合工作日（周一至周五）。
- 定时落盘：Docker 容器内 crontab 为 `20 15 * * 1-5`（工作日 15:20）执行 `uv run cli`；本地需自行安排定时调用 `cli`。
- 部署方式：Docker Compose（`docker-compose.yml`）或 supervisord（`supervisord.conf`，同时拉起 crond 与 web）。
- 日志写入 `log/`；`data/`、`config/`、`log/` 在 Compose 中挂载为卷。

### 三种图表视图

| 模式 | 说明 |
|---|---|
| `mode=today` | 只看当天分时。交易时段内每 60 秒静默刷新；非交易日 / 未开盘只给提示，不画线。 |
| `mode=trend` | 把所选周数按时间串成一条折线。历史段为蓝色，当天实时段为青绿色，两段首尾相接。默认 2 周。 |
| `mode=compare` | 本周 / 上周 / 前几周各一条线，按「周X HH:MM」时段对齐比较，图例可逐条开关。 |

### 今日实时曲线与落盘的关系（重要）

盘中浏览是只读的，**不会写归档**，15:20 的定时任务仍是当天唯一的正常落盘入口：

- 交易日 09:30–15:00（含午休）：实时请求雪球接口，数据只放在内存里返回给页面（进程内缓存 20 秒），`data/` 下不产生任何文件。
- 交易日判定：周六周日绝对不开盘，直接判定、不请求接口；周一至周五**完全以接口返回的数据日期为准**——工作日可能是节假日，接口会给上一交易日的分钟线，此时判定为非交易日，不需要维护节假日表。
- 09:30 前接口还只有上一交易日的线，判断不了今天是否开市，因此只提示「尚未开盘」，不发请求也不硬说今天是交易日。
- 收盘后（15:05 之后，留 5 分钟等最后一根 15:00 分钟线稳定）再打开页面，会顺手把当天数据落盘；此时数据已完整，与定时任务写出的结果一致。若当天文件已存在，则直接读文件、不再请求接口。
- 页面侧落盘走 `save_data_to_file(..., notify=False)`，不推 wxPusher，避免和定时任务重复打扰。
- 写文件改为「临时文件 + `os.replace`」原子替换，页面与定时任务同时写也不会写坏 JSON。

## 开发

- 源码在 `src/stock_save/`：`cli.py`（落盘任务）、`market.py`（今日行情与交易时段判定）、`web/`（FastAPI 路由与模板）、`xueqiu.py`（雪球客户端）、`config.py` / `models.py` / `notification.py` / `logger.py`。
- 入口脚本：`cli = stock_save.cli:main`，`web = stock_save.web.app:run`（见 `pyproject.toml`）。
