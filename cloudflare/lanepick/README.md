# lanepick

曙光英雄「命运召唤」抽英雄页面的线上部署，对应 Worker `lanepick`，自定义域名 `vs.guyuexuan.dpdns.org`（官网是 `vs.cn`，所以用 `vs` 前缀）。

纯静态站：**没有 Worker 入口代码**，`dist/` 里的文件直接作为静态资源发布，不消耗 Worker 调用额度，也不需要绑定任何资源。

## 线上信息

| 项 | 值 |
| --- | --- |
| Worker 名 | `lanepick` |
| 自定义域名 | `https://vs.guyuexuan.dpdns.org` |
| 绑定 / Secrets | 无 |
| 形态 | assets-only（`cf deploy ./dist`） |

## 目录结构

| 路径 | 说明 |
| --- | --- |
| `cloudflare.config.ts` | `cf` 项目配置（Worker 名、兼容日期、自定义域名） |
| `package.json` | 只有 `cf` 一个开发依赖，脚本是部署与本地预览 |
| `tsconfig.json` | 让编辑器能解析 `cf/config` 的类型 |
| `dist/` | **生成物**（git 忽略）：页面与静态资源，由 Python 侧构建 |

`dist/` 的内容来自 `../../python/lanepick/tools/build_page.py --web`：

```
dist/
├── index.html      骨架（约 40 KB，直接可渲染）
├── app.js          交互逻辑（约 38 KB）
├── vendor.js       three + gsap，缓存一年（约 819 KB，brotli 后约 216 KB）
├── data/lanes.json 五路英雄、皮肤、原始皮肤与名录地址（约 250 KB，brotli 后约 45 KB）
├── art/<gid>.webp  103 张立绘，抽到谁取谁（单张约 8 KB）
├── cards/<gid>.webp 103 张名录卡片 300×324（单张约 20 KB，共 2.1 MB，打开名录才按需加载）
├── icons/<lane>.png 五个分路图标
├── icon-32.png / icon-180.png
└── _headers        缓存策略（静态资源长缓存，HTML 不缓存）
```

## 构建与部署

在 `python/lanepick` 里生成页面：

```bash
# 数据有更新时先重建数据，再出网页版
uv run lanepick fetch
python tools/build_page_data.py --compose
python tools/build_cards.py               # 名录卡片图缓存（data/cards/，103 张约 2 MB）
python tools/build_page.py --web          # 输出到 cloudflare/lanepick/dist（含 cards/）
```

回到本目录部署：

```bash
cf deploy ./dist --dry-run    # 只校验，不上传、不需要登录
cf deploy ./dist              # 真正发布
```

`cf deploy ./dist` 会跳过构建，把目录当 assets-only Worker 上传，Worker 名与自定义域名取自同目录的 `cloudflare.config.ts`。

本地预览（不部署）：

```bash
npm run serve                 # http://127.0.0.1:8301/
```

## 缓存策略

`_headers` 交给 Cloudflare 静态资源处理，规则是：

- `vendor.js`、`art/`、`cards/`、`icons/`、站点图标：长缓存（vendor 一年 immutable，图片一周）。
- `data/lanes.json`：5 分钟，改分路后很快生效。
- `index.html`、`app.js`：不缓存，浏览器每次回源校验（304 很便宜）。

改了模板或数据想立刻让所有人看到，直接重新 `cf deploy ./dist` 即可；`index.html` 没缓存，用户刷新就是新版。

## 与单文件版的关系

同一套模板两种产物：

- **网页版**（这里）：首屏约 40 KB，立绘按需加载，适合放公网。
- **单文件版**（`python tools/build_page.py --dist`）：把数据、立绘、依赖全部内联成一个 2.6 MB 的 HTML，双击就能开，挂在 Release `lanepick-latest` 上方便分享。

两者共用 `page/template.html` 和 `page/page_data.json`，不存在两套页面逻辑。