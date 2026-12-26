# Maye Nano Auto Theme

最新版本请通过 [mayenano-autotheme-latest](https://github.com/FanchangWang/scripts/releases/tag/mayenano-autotheme-latest) 获取；当前版本号定义在 `src/p_AutoTheme.cpp` 的 `PLUGIN_VERSION`，文档不写死当前版本号（仅引用固定的兼容性分界 v2.6.1 / v3.0.0）。

Maye Nano 快速启动器插件：跟随 Windows 浅色 / 深色模式**自动切换主题**。

调用官方 `LoadTheme` API，**不重启应用**，因此不会重新注册热键、不会打断使用。本插件 v3.0.0 及以上基于 Maye Nano 8.0 的 SDK 5 插件架构，**仅支持 Maye Nano 8.0 及以上**；Maye Nano 7.x 及以下请继续使用旧插件 **v2.6.1**（见 [兼容性](#兼容性)）。

## 功能

- 系统深浅色变化时立即切换主题（监听注册表 `AppsUseLightTheme`），走官方 `mn::api::LoadTheme`（空主题表示默认主题），同时写回 `cfg.json` 的 `theme`。
- 使用 Maye Nano 8.0 SDK 5 插件接口：DLL 仅导出 `_MN_PLUGIN_INFO`，在 `fnLoad` 中通过 `mn::event::Subscribe` 订阅 `Plugin_Enable` / `Plugin_Disable` / `Plugin_OpenOption` / `WinMain_Show` 事件，在 `fnDestroy` 中退订并清理资源。
- 软件设置窗口打开时自动弹出插件设置窗口；软件设置窗口关闭时自动隐藏（可手动关闭，也可用 `OpenWithSettings` 关掉自动弹出）。应用设置窗口本身不会暂停自动切换。
- 首次安装后第一次启动自动弹一次设置窗口（之后仅在主题丢失或打开软件设置时弹出）；会等主窗口第一次真正显示（`WinMain_Show` 或检测到主窗口可见）后再弹，主窗口保持隐藏时不会突兀弹出。
- 窗口标题「Auto Theme 插件设置」，定位在软件设置窗口附近，支持高 DPI，顶部有兼容性 / 用途说明与当前宿主版本状态；窗口自身跟随 Windows 深浅色换肤（深色标题栏、深色背景与控件）。
- 插件设置窗口：
  - 显示当前 Maye Nano 版本与官方 API 状态，右下角显示插件自身版本（版本号由源码 `PLUGIN_VERSION` 单一配置源决定）；
  - Light / Dark 下拉框从 `theme\*.json` 动态读取，含 `Default` 项；
  - **主题预览**：窗口打开时暂停自动切换，点下拉右侧「预览主题」即可临时套用该主题，按钮变「取消预览」；两个按钮互斥，取消或关闭窗口后恢复按系统模式自动切换；主窗口可见且未最小化时直接在主窗口预览，只有主窗口隐藏或最小化时才调用 `OpenWindow(Window::Set)` 打开软件设置窗口；
  - 可启用 / 禁用自动切换并保存，保存确认后窗口自动关闭；
  - 窗口置顶跟随软件 `cfg.json` 的 `IsTopMost`；下拉展开期间暂停周期性置顶，避免遮挡列表；
  - 主题文件丢失时自动弹出并提示重新选择。
- 生命周期：`fnLoad` 启动监控并订阅事件；`Plugin_Disable` 仅停止监控线程、保留窗口；`Plugin_Enable` 幂等重启监控；`fnDestroy` 退订事件并销毁窗口、注销窗口类、释放 GDI 对象。
- 默认 Dark = `Black-1.json`，Light = `Default`。
- 安装 / 升级脚本只替换 DLL，已有 `autotheme.ini` 保留；`-Force` 才重置配置。`install.ps1` 会先确认目标目录是 Maye Nano 8.0+（缺少内置插件无法探测时可加 `-SkipCompatCheck`）。配置可选，缺失键使用 DLL 内置默认值，布尔键非法值自动回退。

## 目录结构

```
MayeNano-AutoTheme/
├── README.md
├── .gitignore
├── src/
│   ├── p_AutoTheme.cpp
│   └── SDK_MN.hpp
├── config/
│   └── autotheme.ini
├── release-notes/
│   ├── README.md
│   └── vX.Y.Z.md            每个版本的更新说明（发版自动读取）
├── scripts/
│   ├── build.bat
│   ├── install.ps1
│   └── release.ps1          本地/CI 共用的发版脚本
├── docs/
│   ├── reverse-engineering.md
│   ├── install.md
│   └── release.md           GitHub 发版流程（版本、tag、zip、旧 release 处理）
├── build/                 中间产物（git 忽略）
└── dist/
    └── mn.cc.arae.autotheme.dll   交付物（入库）
```

## 快速开始

```bat
scripts\build.bat
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install.ps1
```

默认安装到 `C:\Users\guyue\AppData\Local\Programs\MayeNano`，可用 `-TargetDir` 覆盖。
安装脚本会检测目标宿主为 Maye Nano 8.0+；否则会提示改用旧插件 v2.6.1。
升级时只替换 DLL，已有的 `autotheme.ini` 会保留；需要重置配置时加 `-Force`。

## 发版

版本号只在 `src/p_AutoTheme.cpp` 的 `PLUGIN_VERSION` 一处配置；每个版本在 `release-notes/vX.Y.Z.md` 写更新说明。推送 `mayenano-autotheme-v*` tag 后，`.github/workflows/mayenano-autotheme-release.yml` 会自动校验 8.0 SDK 5 兼容性、打包、创建 release、移动 `latest` 入口并给旧版本加过期提示（v2.6.1 保留为最后支持 7.x 的版本）。

发新版需要同步文档、重新编译 DLL、提交 release notes、打 tag；手动兜底命令见 [docs/release.md](docs/release.md)。

## 兼容性

- **v3.0.0 及以上仅支持 Maye Nano 8.0 及以上**（SDK 5 插件架构）。Maye Nano 7.x（含 7.1 / 7.2 / 7.3）及以下不会加载本插件。
- **Maye Nano 7.x 及以下请继续使用旧插件 v2.6.1**（最后一个支持 7.x 及以下的版本，安装包保留在 [v2.6.1 release](https://github.com/FanchangWang/scripts/releases/tag/mayenano-autotheme-v2.6.1)）。
- 8.0 重构了插件架构和事件系统，SDK 升级到 `5`，旧版 DLL 的 `_MN_Info` / `_MN_Notify` 入口不再被加载；v3 已移除旧版内置函数 RVA 表、运行时 RVA 自动定位、DWM 边框补丁和 7.x 分支。历史逆向研究仍保留在 [docs/reverse-engineering.md](docs/reverse-engineering.md)。
