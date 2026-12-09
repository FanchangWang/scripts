# lanepick · 曙光英雄 分路点将

按「争锋 / 中路 / 赏金 / 打野 / 辅助」五路给英雄分组，抽签时先定范围，再从该路点出 5 名英雄：
第 1 名为**本轮主将**，其余 4 名为**顺位替补**（主将不可用时依次往后取）。

产物是**一个 HTML 文件**（`page/index.html` / `dist/index.html`，约 2.6 MB），双击就能用浏览器打开：
页面结构、样式、英雄数据、分路图标、Three.js / GSAP 依赖、favicon 全部内联，**不请求任何外部脚本**；
只有英雄海报与登场语音走官方远程地址（约 300 张图 + 语音），这部分需要联网。

## 当前数据

| 分路 | 人数 |
| --- | --- |
| 争锋 | 34 |
| 中路 | 38 |
| 赏金 | 23 |
| 打野 | 25 |
| 辅助 | 20 |

合计 **140 人次 / 103 位英雄**（一人可占多路，所以人次大于人数）。首页显示的「已连接 5 条命途 · N 位英雄」按英雄名去重计数，不会把跨路重复算成人头。

两处数据侧缺口（源头没有素材，页面自动降级，不影响使用）：

- 6 位英雄没有登场语音：孙悟空、梅林、岚、白泽、忘川、敖璃 —— 结果页隐藏喇叭按钮。
- 图坦卡蒙没有大图 `cover`，只有 128px 头像 —— 走立绘兜底，放大后偏糊。

## 快速开始

```bash
uv sync                                         # 建 .venv 并装依赖（Pillow）
uv run lanepick fetch                           # 拉官方数据：data/raw.json + data/champions.json
python tools/build_page_data.py --compose        # 生成 page/page_data.json 并合成 page/index.html
python tools/build_cards.py                     # 名录卡片图 300×324 WebP（缓存 data/cards/，网页版用）
uv run lanepick serve --page --port 8300         # 预览 http://127.0.0.1:8300/index.html
python tools/build_page.py --dist                # 对外分发的正式产物 dist/index.html
```

只改分路（最常用）：

```bash
# 1. 编辑 config/lanes.json
uv run lanepick lanes --check           # 核对五路名单、与官方 route 的差异
python tools/sync_lanes.py --dry-run     # 预览会怎么重排
python tools/sync_lanes.py               # 写回数据并重新合成 page/index.html
```

下载页（固定入口，不用本地环境）：

<https://github.com/FanchangWang/scripts/releases/download/lanepick-latest/lanepick-latest.html>

这个 Release 的 tag `lanepick-latest` 每次都删掉在新提交上重建，附件同名替换，所以链接恒定。
发新版：

```bash
python tools/release_latest.py --build    # 重建 dist 并替换 Release 附件
python tools/release_latest.py            # 用现有 dist 直接重发
python tools/release_latest.py --dry-run  # 只打印说明，不发布
```

## 网页版（线上）

同一个页面有两种产物，共用一份模板和数据：

| 产物 | 命令 | 体积 | 用途 |
| --- | --- | --- | --- |
| 单文件 | `build_page.py --dist` | 2.7 MB 一个 HTML | 双击离线打开、发朋友、Release 附件 |
| 网页版 | `build_page.py --web` | 骨架 40 KB + 数据 250 KB + vendor 819 KB + 名录卡片 2.1 MB + 立绘按需 | 部署到 Cloudflare |

线上地址：<https://vs.guyuexuan.dpdns.org>

网页版与单文件版的差别只在「数据怎么来」：

- 单文件把数据、立绘、依赖全部内联，打开即用，代价是首屏要先下载 2.7 MB。
- 网页版把 `page_data.json` 拆成 `data/lanes.json`（只留名字、皮肤地址和立绘路径）、`art/<gid>.webp`（103 张，抽到谁取谁）、`cards/<gid>.webp`（名录卡片 300×324，2.1 MB，弹窗打开才按需加载）、`icons/<lane>.png`，`vendor.js` 与 `app.js` 变成独立文件，`index.html` 只剩骨架，首屏不再被图片和依赖堵住。

名录卡片图由 `tools/build_cards.py` 从官方 wiki 名录接口的 `h_si`（410×442 竖版立绘）下载后缩成 300×324 WebP，平均 20 KB；
网页版写进数据字段 `card`，单文件版没有本地图，退回该接口 `thumb` 远程地址（懒加载，不进首屏）。
`/cards/*` 在 `_headers` 里给了 7 天缓存。

构建与发布：

```bash
python tools/build_page.py --web        # 输出到 cloudflare/lanepick/dist
cd ../../cloudflare/lanepick
cf deploy ./dist                        # 先 cf auth login
```

模板改动两种产物都生效，`build_page.py --web` 与 `build_page.py --dist` 会各自把占位符换掉：
`__PAGE_DATA__` 在网页版里换成空对象 + `data/lanes.json` 地址，`/*__VENDOR__*/` 换成 `<script src="/vendor.js" defer>`，
app 脚本从内联改成 `/app.js`，favicon 从 data URI 改成 `/icon-32.png`、`/icon-180.png`。

## 英雄名录

首页计数行右侧有入口「查看英雄名录 →」，点开是暗金质感弹窗（垂直居中、宽度上限 1240px、高度上限 980px）：

- 左栏固定五路菜单（图标 + 路名 + 人数），**不随右侧滚动**；右侧滚动时按分路分节高亮左侧对应项，点左侧某项则平滑定位到该分路第一节。
- 右侧卡片 6 列（≤1200px 5 列、≤980px 4 列、≤720px 3 列且弹窗近全屏），每张是竖版立绘 + 角色名 + 称号同一行。
- 卡片图懒加载，未加载完成前显示该分路的图标占位，加载完成淡入；图挂了回落 `data-art`。
- 滚动条是弹窗内部自定义的 9px 暗金滚动条，`overscroll-behavior:contain`，不会带动整页滚动。
- 关闭方式：右上「关闭 ESC」、点遮罩、按 ESC。`#roster` 可直接深链打开。

## 结果页皮肤条

每次抽到的主将都会列出皮肤，最前面固定是「原始皮肤」（头像用英雄原始头像，点击后整屏换成该英雄的 `poster` 原始海报，图坦卡蒙这类零皮肤英雄也能看）；
默认选中**最后一件**皮肤——皮肤列表顺序基本等于出品顺序，越靠后语音与特效越新。

## 目录

| 路径 | 说明 |
| --- | --- |
| `config/lanes.json` | **手动维护的分路名单，唯一分路依据**（写什么就是什么，顺序即抽卡池顺序） |
| `page/template.html` | **页面骨架**：结构 / 样式 / 交互，数据位置留 `__PAGE_DATA__` 占位（改页面只改这里） |
| `page/page_data.json` | **页面数据**：五路英雄、皮肤、原始皮肤、定位标签、图标、语音地址（生成物，可读可手改） |
| `page/vendor.js` | Three.js 0.187 + postprocessing + GSAP 3.15 的打包结果（IIFE，挂在 `window` 上），构建时内联 |
| `page/icon-32.png` / `icon-180.png` | favicon 与 apple-touch-icon 源图，构建时转 base64 内联 |
| `page/index.html` | **预览成品**，模板＋数据合成而来，直接双击预览（勿手改） |
| `dist/index.html` | **对外分发的正式产物**，`build_page.py --dist` 生成（git 忽略，可随时重建） |
| `tools/build_page_data.py` | 源数据 ＋ 分路配置 → `page_data.json`（补拉立绘、压 WebP、内联语音、并入 wiki 名录素材），`--compose` 顺带合成 |
| `tools/build_cards.py` | 名录卡片图：官方 wiki `h_si` → `data/cards/<gid>.webp`（300×324，git 忽略），`--refresh` 重下 |
| `tools/build_page.py` | `template.html` ＋ `page_data.json` ＋ `vendor.js` ＋ 图标 → `index.html`，`--web` 另把 `data/cards/` 复制到 `dist/cards/`，`--check` 只校验 |
| `tools/build_vendor.mjs` | 升级 three / gsap 时重打 `page/vendor.js`（esbuild，需临时装 node 依赖） |
| `tools/sync_lanes.py` | 按 `config/lanes.json` 重排 `page_data.json` 再合成页面，`--dry-run` 只打印 |
| `tools/release_latest.py` | 把 `dist/index.html` 发成固定入口 Release（tag `lanepick-latest`），`--build` 先重建、`--dry-run` 只打印 |
| `../../cloudflare/lanepick/` | **网页版部署**：assets-only Worker，`dist/` 由 `build_page.py --web` 生成，`cf deploy ./dist` 发布 |
| `src/lanepick/fetch.py` | 下载接口原文到 `data/raw.json`、`data/champions.json`（均 git 忽略） |
| `src/lanepick/parse.py` | 解析两跳引用结构，规范化成 `Hero`；`load_voices` 取登场语音 |
| `src/lanepick/lanes.py` | 分路配置读取（配置优先＋官方 route 兜底）、种子生成、`audit()` 校验 |
| `src/lanepick/imageops.py` | 立绘 / 头像下载、裁方、压 WebP、base64 内联（缓存在 `data/avatars/`） |
| `src/lanepick/build.py` ＋ `templates/page.html` | 旧版「飞星过场」构建（`lanepick build`，产物 `dist/index-legacy.html`），与现在的页面无关，仅留代码 |
| `src/lanepick/cli.py` | 命令行：`fetch` / `config` / `lanes` / `build` / `serve` |
| `.vscode/` | 本项目的任务、调试、解释器配置（见下文「VSCode」） |

`page/` 是**页面源码目录**，不是纯产物区：模板（改样式交互）、数据（改英雄/皮肤）、依赖包、图标、预览成品都在这里。
早期自研的「飞星过场」版只剩代码入口（`lanepick build`，产物落到 `dist/index-legacy.html`），页面文件与配图已经清理。

## 配置说明

`config/lanes.json` 每个分路一个 `heroes` 数组，写英雄**名字**（也可写 `gid`）：

```json
{
  "lanes": [
    { "key": "top", "label": "争锋", "color": "#ff5b5b", "route": "争锋",
      "heroes": ["欧冶子", "鲁智深", "..."] }
  ]
}
```

- 分路名直接用官方 `route` 原文，不改成「上单 / 中单」。
- **配置优先**：写进 `heroes` 的英雄完全按配置走，顺序就是抽卡池顺序，**写多少就是多少，不会截断**。
- **官方兜底**：一个英雄如果没出现在任何分路里，按 `data/heroes.json` 的官方 `route` 自动补进对应分路末尾，构建时打印补位名单。
- 一个英雄可以同时出现在多个分路（现在有 33 个英雄被配置成跨路，例如雷震子占争锋/中路/打野）。
- 每个分路至少 5 名才能抽，不足会告警并在页面上跳过。
- 名字写错会在构建时列出，不会中断构建。

## 页面是怎么生成的

```
data/raw.json ─┐
data/champions.json ─┼─→ tools/build_page_data.py ─→ page/page_data.json ─┐
config/lanes.json ─┘     （补拉立绘 / 内联语音）                            │
                                                            page/vendor.js ─┼─→ tools/build_page.py ─→ page/index.html
                                                          page/icon-*.png ─┤                            └→ dist/index.html
                                                          page/template.html ┘
```

- 改**分路归属** → 编辑 `config/lanes.json` → `sync_lanes.py`（只更新 `page/index.html`）。
- 改**样式 / 结构 / 交互** → 编辑 `page/template.html`（保留 `__PAGE_DATA__`、`/*__VENDOR__*/`、`__FAVICON32__`、`__FAVICON180__` 四个占位）→ `build_page.py`。
- 改**英雄 / 皮肤 / 素材** → `uv run lanepick fetch` 后 `build_page_data.py --compose`；只想微调可手改 `page_data.json` 再 `build_page.py`。
- 换 **favicon** → 替换 `page/icon-32.png` / `icon-180.png`（同图两尺寸）→ `build_page.py`。
- 升级 **Three.js / GSAP** → 改 `tools/build_vendor.mjs` 里的版本号，按文件头注释重打包 `page/vendor.js`。
- 合成加 `--check` 只校验不落盘（会打印五路人数、总人次、去重人数、依赖与图标是否就位）。
- **要对外发的那份**：确认预览没问题后跑 `python tools/build_page.py --dist`，输出 `dist/index.html`，内容与预览页一致。
- **不要直接改 `index.html`**：它每次合成都被覆盖。

## 页面玩法

**首页**：中央是星盘召唤阵，右下角五张分路卡（默认全选，点一张就把它排除/加回），左下角显示「已连接 5 条命途 · N 位英雄」，右侧「开启命运召唤」与「开场语音」开关，右上角全屏。点召唤前会在真实手势里预热音频，绕过浏览器自动播放限制。

**过场**（约 3.3 秒）：整页坍缩成光团 → 符文环加速旋转、星屑向心汇聚 → 闪白 → 结果页从光里浮出。过场期间就开始预加载海报和语音，不留白。

**结果页**：

- 左上「‹ 返回」；顶栏四项：开场语音开关、分路召唤范围（5 个分路图标，点一下把「再次召唤」限定在该路）、「再次召唤」、全屏。
- 信息区自上而下：分路徽章（图标＋分路名）→ 英雄名 ＋ 喇叭按钮 → `称号 · 定位`／`本轮主将` → 皮肤名 → 皮肤头像条。
- 底部：`本次召唤阵容（顺位替补）`，5 张横排卡，当前展示的那张带「当前展示」角标；点任意卡切换主视图。
- 换皮肤只换海报与皮肤名，**不打断**当前语音；只有皮肤自带语音时才切成皮肤语音。

**语音**：全局只有一个常驻 `<audio>`。点召唤时以静音起播（静音播放永远被允许），揭晓时只解除静音并把进度归零，所以不会再被浏览器拦。点喇叭按钮会重新播放；播放中喇叭有扩散波纹动效，播放结束或被中断后动画停止。首屏开关默认开。

**顶栏三件**（返回 / 语音开关 / 分路召唤范围）统一 46px 高、5px 圆角、`rgba(5,10,23,.42)` 半透明底、`rgba(218,215,202,.13)` 描边、12px 背景模糊；英雄名上方的分路徽章与喇叭按钮沿用同一套底色与透明度。

**背景**：整幅海报做背景，按窗口比例在 `100% auto` 与 `auto 100%` 之间自动切换（`fitPoster()`），方形或极端比例窗口也不会出现黑边；海报加载失败依次退到立绘、头像。

**首屏遮罩**：`正在凝聚星辉` 是等 3D 场景初始化的过渡层。依赖已内联，正常情况下几十毫秒就淡出；若 WebGL 不可用，遮罩会被移除、切到静态底图并提示检查图形加速。

## 数据来源

`https://www.vs.cn/cloudplt/api/space-wiki/wiki/client/scene/6/10?sname=officialWebsitePC&gameId=100016`

`data.c_40` 是英雄主表，每行只存一个 `k` 引用，真实字段在 `dict[k]` 的 JSON 字符串里（`zh_CN` 下）。
`route` 是官方分路（争锋 / 中路 / 赏金 / 打野 / 辅助），`role` 是职业，两者不要混用。
头像取 `head`（170×170 PNG），皮肤海报 `skin[].img` 尺寸极大，不内联，直接引用远程地址。

登场语音来自 `category/4/14`（按 `ghid` 与主表对齐，`h_a` 里的「登场」条目），由 `build_page_data.py` 按 `gid` 合并进 `page_data.json`。
站点图标取自官网 `picture/55df56f13902b194_90866_512x512.png`，缩放成 32 / 180 两种尺寸入库。

## 忽略与提交

`page/index.html`、`page/page_data.json`、`page/vendor.js` 都是生成物但**入库**：clone 下来不用联网抓图、不用装 node 就能直接打开页面。
不入库的是原始数据、缓存和对外产物：

| 路径 | 原因 |
| --- | --- |
| `data/raw.json` | 原始接口原文，`lanepick fetch` 可重建 |
| `data/champions.json` | 语音分类原始接口（2.2 MB），同样可重建 |
| `data/heroes.json` | 解析中间产物 |
| `data/avatars/` | 立绘压缩缓存（约 1.1 MB，143 个文件） |
| `node_modules/` | 只在重打 `vendor.js` 时临时安装（esbuild / three / gsap） |
| `.venv/` `__pycache__/` `dist/` | 环境、字节码、对外产物目录（`dist/index.html` 由 `--dist` 生成） |

换机器复现：

```bash
uv sync
uv run lanepick fetch
python tools/build_page_data.py --compose
```

## VSCode

用 `scripts.code-workspace` 打开仓库时，本目录已注册为独立根目录，并登记到 `python-envs`（venv + uv）。

- `settings.json`：解释器指向 `.venv/Scripts/python.exe`，`src` 与 `tools` 加入分析路径，统一 LF / UTF-8 / 末尾空行；搜索里排除 `.venv`、`index.html`、`page_data.json`。
- `tasks.json`（`Ctrl+Shift+B` 默认任务＝「同步分路并合成页面」）：

| 任务 | 作用 |
| --- | --- |
| lanepick: 同步分路并合成页面 | `sync_lanes.py`，日常改分路用 |
| lanepick: 预览同步结果（dry-run） | 只看重排结果，不写文件 |
| lanepick: 从源数据全量重建页面 | `build_page_data.py --compose` |
| lanepick: 重新合成页面 | `build_page.py`，只改模板时用 |
| lanepick: 生成正式产物 dist/index.html | `build_page.py --dist`，对外分发前跑一次 |
| lanepick: 发布 latest Release（lanepick-latest） | `release_latest.py --build`，重建并替换 Release 附件 |
| lanepick: 校验页面数据 | `build_page.py --check` |
| lanepick: 核对五路名单 | `lanepick lanes --check` |
| lanepick: 本地预览（8300） | 静态服务 `page/`，访问 `/index.html` |

- `launch.json`：F5 可选「预览 index.html（8300）」或直接调试三个生成脚本。
- `extensions.json`：推荐 Python / debugpy / Ruff / EditorConfig。

## 修订记录

| 日期 | 变更 |
| --- | --- |
| 2026-12-08 | 页面拆成「模板＋数据」并用脚本合成；分路改为配置驱动（配置优先＋官方兜底）；数据补到全量 103 位英雄 / 140 人次；语音改为常驻 audio 静音预热；补 README 与 VSCode 配置 |
| 2026-12-08 | 生成物统一命名 `index.html`；`--dist` 输出对外分发的 `dist/index.html` |
| 2026-12-08 | 整理页面目录：清掉旧版产物与无用配图，只留模板 / 数据 / 预览成品 |
| 2026-12-08 | `demo/` 改名 `page/`；Three.js / GSAP / 图标全部内联，成品不再请求 CDN；新增站点图标与 `tools/build_vendor.mjs` |
| 2026-12-08 | 新增 `tools/release_latest.py`，`dist/index.html` 发成固定入口 Release `lanepick-latest` |