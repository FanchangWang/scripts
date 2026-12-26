# 安装与配置

## 安装

推荐用 `scripts\install.ps1`（需先完全退出 Maye Nano）：

```powershell
pwsh.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\install.ps1
```

默认目标目录是 `C:\Users\guyue\AppData\Local\Programs\MayeNano`，可用 `-TargetDir` 覆盖。

**本插件 v3.0.0 及以上仅支持 Maye Nano 8.0 及以上**（SDK 5 插件架构）；Maye Nano 7.x 及以下请使用旧插件 v2.6.1（最后一个支持 7.x 的版本）。`install.ps1` 会检查目标目录中的内置插件是否使用 8.0 的 `_MN_PLUGIN_INFO` 接口，不是 8.0+ 会直接报错；缺少内置插件无法探测时可显式加 `-SkipCompatCheck`。

脚本会：

- 始终把 `dist\mn.cc.arae.autotheme.dll` 复制为 `plugin\mn.cc.arae.autotheme\mn.cc.arae.autotheme.dll`（升级主体）；
- **仅在 `autotheme.ini` 不存在时**写入 `config\autotheme.ini` 模板；已存在的用户配置在升级时原样保留（包括注释和自定义主题）；
- 在 `cfg.json` 的 `plugin` 数组中加入 `mn.cc.arae.autotheme`。

需要把配置重置为默认值时，显式加 `-Force`：

```powershell
pwsh.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\install.ps1 -Force
```

`-Force` 会覆盖现有 `autotheme.ini`，丢失用户配置。脚本不会交互式询问，可无人值守运行。

## 配置（autotheme.ini）

| 键 | 默认 | 说明 |
|---|---|---|
| `Enable` | 1 | 是否启用自动切换 |
| `Light` | 空 | 系统浅色时的主题；**留空 = 默认主题**（`cfg.json` 中 `"theme":""`） |
| `Dark` | `Black-1.json` | 系统深色时的主题；留空同上 |
| `OpenWithSettings` | 1 | 1=打开软件设置窗口时自动弹出插件设置窗口；0=不自动弹 |
| `DebugLog` | 0 | 1=写 `autotheme.log` 便于排查 |

插件目录下会自动生成 `first-run.done` 标记：首次安装后第一次启动会自动弹一次设置窗口，之后不再因为首次安装而弹出。首次弹窗会等主窗口第一次真正显示（`WinMain_Show` 事件或检测到主窗口可见）后再出现，主窗口保持隐藏时不会突兀弹出。

`autotheme.ini` 是可选的：文件或某个键不存在时，插件使用 DLL 内置的默认值。点击「保存」会把全部键（含 `DebugLog`）写回配置文件。布尔键只接受 `0/1`（也兼容 `true/false`），其他值会回退到默认值；`Light` / `Dark` 不会被自动改写，主题文件缺失时由插件弹出提示让用户重新选择。

下拉列表从 `theme\*.json` 动态读取，第一项固定为 `Default`。

## 行为

- 监听 `HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize\AppsUseLightTheme`，变化后立即切换主题。
- 在主线程调用 Maye Nano 8.0 官方 `mn::api::LoadTheme`（主题文件名含 `.json`，空表示默认主题），**不重启应用**，不重新注册热键。
- 同时写回 `cfg.json` 的 `theme`，保证下次启动一致。
- **设置窗口联动**：软件设置窗口打开时（原生窗口 class=`ImGui Platform`、title=`Settings`），插件设置窗口自动弹出；软件设置窗口关闭时，若插件窗口未被手动关闭则自动隐藏。可用 `OpenWithSettings` 关掉自动弹出。插件窗口也可手动关闭，或通过 `设置 → 插件 → AutoTheme → 右侧「···」→ 选项`（8.0 `Plugin_OpenOption` 事件）打开。应用设置窗口打开时**不暂停**自动切换。
- 窗口自动定位在软件设置窗口 / 主窗口附近，不再固定在屏幕左上角；标题为「Auto Theme 插件设置」；支持高 DPI 缩放；自身跟随 Windows 深浅色换肤（深色标题栏 / 背景 / 控件），版本号显示在窗口右下角。
- **窗口置顶**读取软件 `cfg.json` 的 `IsTopMost`。主题下拉展开期间暂停周期性置顶，避免窗口盖住自己的下拉列表。
- **主题预览**：插件设置窗口打开时暂停自动切换；点 Light / Dark 下拉右侧「预览主题」可临时套用该主题，按钮变「取消预览」。两个按钮互斥；点「取消预览」、点「保存」或关闭窗口后，恢复按当前 Windows 模式自动切换。主窗口可见且未最小化时直接在主窗口预览，主窗口隐藏或最小化时才调用 `OpenWindow(Window::Set)` 打开软件设置窗口。
- 窗口顶部说明兼容性与用途，并显示“使用官方 API（当前 宿主版本），功能可用”。宿主不提供 SDK 5 API 时插件不会被 8.0+ 加载。
- 启动时检查 `Light` / `Dark` 配置的主题文件是否存在；丢失则自动弹出插件设置窗口并提示“主题文件丢失”，可在下拉框重新选择并保存。
- 主题已正确时不做任何操作，无循环。
- 生命周期：`fnLoad` 初始化路径、订阅事件并启动监控；`Plugin_Disable` 仅停止监控线程、保留窗口；`Plugin_Enable` 幂等重启监控；应用退出时 `fnDestroy` 退订全部事件并销毁窗口、注销窗口类、释放 GDI 对象。

## 版本兼容

- **仅支持 Maye Nano 8.0 及以上**（SDK 5，DLL 导出 `_MN_PLUGIN_INFO`）。8.0 重构了插件架构和事件系统，旧版 `_MN_Info` 入口不再加载。
- **Maye Nano 7.x 及以下请继续使用旧插件 v2.6.1**（最后一个支持 7.x 及以下的版本，安装包保留在 `mayenano-autotheme-v2.6.1` release）。
- v3 直接使用 8.0 官方 API：`LoadTheme`（主题加载，内部同时更新 DWM 边框）、`GetVersionString`、`GetHwndMain`、`IsMainWindowVisible`、`OpenWindow(Window::Set)`，以及 `mn::event::Subscribe` 事件订阅；不再包含 7.x 及更早版本的 RVA 表、自动定位、DWM 边框补丁或版本分支。历史逆向资料见 [reverse-engineering.md](reverse-engineering.md)。
