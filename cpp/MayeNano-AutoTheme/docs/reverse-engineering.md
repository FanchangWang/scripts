# 逆向笔记（Maye Nano 7.0.1.261107 / 7.2.0.261205 / 7.3.0.261208）

## 目标结构

- `Maye Nano.exe`（1.7 MB）：UPX 加壳的 Arae 运行时。REA `binary_overview` 显示段 `UPX0` / `UPX1`，Ghidra 只识别到 61 个字符串——加壳状态下静态分析看不到应用逻辑。
- `app.arae`（580 KB）：资源容器。开头是 `OTTO`（MaterialIcons OTF 字体），后面是图片 / 语言 JSON，末尾有资源索引清单。
- `theme\*.json`：颜色表，值是 ARGB 整数。
- `cfg.json`：`theme` 字段指定当前主题文件名；留空 / `""` 表示默认主题。
- 插件 API 的 `GetCfgItem` / `SetCfgItem` 实际读写插件目录下的私有 `cfg.ini`，**不是** `cfg.json`；所以插件直接解析 `cfg.json` 取真实主题值。

## 插件 API opcode（运行时分发表 dump 结果）

| opcode | 功能 |
|---|---|
| 50 | GetVersion |
| 100 | GetSelfId |
| 110 | GetSelfDir |
| 210 | SetCfgItem |
| 211 | GetCfgItem |
| 99999 | 内部保留 |

没有主题切换 / 重载 API，因此必须调用内部函数。

## 定位内部主题函数

1. **解包 PE**：启动应用后，从进程内存读出模块镜像，按节表重建为可分析的 PE（约 4.4 MB），恢复出可读字符串。`.\theme\` 字符串只有一处引用（主题列表枚举），不是应用函数。
2. **IAT hook**：在插件里扫描主模块镜像找到 `CreateFileW` 的 IAT 槽并替换，记录文件名 + `RtlCaptureStackBackTrace`。
3. **触发真实切换**：在设置界面手动切换一次主题，抓到 `.\theme\Black-1.json` 被打开时的 16 层调用栈。
4. **反编译**：Ghidra 需要 8 GB heap 才能完成这个 4.4 MB 镜像的自动分析（`GHIDRA_HEADLESS_MAXMEM=8192m`）。调用栈第 8 帧落在 `FUN_7ff7f15d19d0`（dump 镜像基址 `0x7ff7f1450000`）。
5. **换算 RVA**：`0x7ff7f15d19d0 - 0x7ff7f1450000 = 0x1819D0`（第一次算错成 `0x15D19D0`，调用直接崩溃；用运行时字节核对后才确认）。

### 函数签名

```c
// RVA 0x1819D0，基于 7.0.1.261107
void ApplyTheme(const char* utf8ThemeFile);  // NULL = 默认主题
```

反编译显示它做的事：

1. 把全局颜色表（`DAT_7ff7f18313b0` 起）重置为默认值；
2. 若参数非空，用 `fmt` 拼出 `.\theme\{name}`；
3. `std::ifstream` 打开并解析 JSON；
4. 把解析出的颜色写回全局颜色表（`FUN_7ff7f15ce360`）。

这正是设置界面切换主题时调用的同一个函数，因此进程内调用即可立即生效，无需重启。

## 线程问题

ImGui 有线程亲和性，直接从监控线程调用会崩溃。插件在 `_MN_Notify(Load)`（主线程回调）中创建 message-only 窗口，监控线程把主题名 `PostMessage` 过去，在窗口过程里调用内部函数。

## 7.1+ 官方 LoadTheme API（替代逆向入口）

7.1.0.261127 的 SDK 新增 `Api::LoadTheme`（opcode 310，非线程安全）：

```cpp
void LoadTheme(const char* themeFileName = Null); // u8 文件名（含后缀），Null = 默认
```

REA 检查新版本解包镜像：`.\theme\{}` 字符串仍只有一处引用，位于 RVA `0x181BC0`（旧版 `0x1819D0`），函数大小同为 `0x57B`，字节码 79% 一致（差异均为地址重定位）。说明内部主题函数仍在，官方 API 就是它的封装。

7.1 还把插件类型拆成 `Search=100` / `Other=9999`，初始化事件也拆成
`Search_Init=5000` / `InitType_Other=5999`。插件在 `_MN_Info` 里先用 API
取宿主版本，动态选择类型：7.1+ 报 Other（无需假搜索注册），旧版报 Search
（7.2.0.261205 的 `GetVersion()` 返回 `7.2.0.261205`）。两个初始化事件都处理，
因此一份 DLL 兼容新旧宿主。

插件按版本分流：

- `>= 7.1`：主线程调用官方 `mn::Api::LoadTheme()`，**不再尝试定位或依赖逆向 RVA**；
  自动定位失败也不会把功能静默；
- `< 7.1`：继续使用版本 → RVA 表 + 自动定位（SEH 保护）。

两种路径都会写回 `cfg.json` 的 `theme`。边框颜色处理不同：7.1+ 的 `LoadTheme`
内部已经处理，旧版才需要插件手动补。

## 7.2.0.261205 SDK 变化

7.2 的 `plugin\SDK\SDK_MN.hpp` 与 7.1 相比：

- `MN_SDK_VERSION` 仍为 `2`，`_PLUGIN_INFO` / `_SEARCH_INFO` 布局不变，旧 DLL ABI 兼容；
- `PFN_Notify` 第一个参数从 `unsigned int` 改为 `mn::code::notify`（底层仍是 `unsigned int`，旧值不变）；
- 新增 `mn::VERSION`、`Api::GetVersion2`（数值版本号）、`InputBox` 和菜单事件 API；
- 新增主窗口 `WinMain_Show` 等事件；
- 修复 `Destroy` 事件未按约定回调的问题。

插件用到的新能力只有 `WinMain_Show`：

- **首次安装弹窗**：7.2+ 如果主窗口尚未显示，先挂起首次设置窗口，等
  `WinMain_Show` 或监控线程发现主窗口可见后再弹，避免启动时主窗口隐藏却突然出现插件窗口；
- **预览主题**：7.2+ 主窗口可见且未最小化时不再调用 `OpenWindow(Set)`，直接在主窗口预览；
  主窗口隐藏或最小化时才打开软件设置窗口。

`Destroy` 修复后宿主会按约定回调，因此插件把清理拆成两档：`Disable` 只停监控线程，
`Destroy` 额外销毁窗口、注销窗口类、释放 GDI 对象，避免 DLL 卸载后残留窗口过程。
InputBox、菜单事件等与自动主题无关，不接入。

## 7.3.0.261208 SDK 变化

7.3 的 `plugin\SDK\SDK_MN.hpp` 与 7.2 相比（头文件从 585 行增至 972 行）：

- `MN_SDK_VERSION` 仍为 `2`；`_PLUGIN_INFO`、`_SEARCH_INFO`、`PFN_Notify`、
  `mn::code::type`、`mn::code::openWin` 的布局与数值均未变，旧 DLL ABI 兼容；
- `mn::code::notify` 原有事件数值全部保留，新增 `WinMain_SetFocus = 7002` /
  `WinMain_KillFocus = 7003`；**删除**了旧别名 `Search_Init`，只保留
  `InitType_Search = 5000`（6.x / 7.0.1 宿主仍发送 5000）；
- `mn::code::api` 保持既有 opcode，并新增 `MemCreate` / `MemFree` /
  `GetHwndMain` 以及分类、项目编辑等一批 API；
- 修复 `MENU_ITEM.fn` 指针声明（`PFN_MENU_ITEM_CALLBACK*` → `PFN_MENU_ITEM_CALLBACK`），
  `INPUT_BOX.hwnd_parent` / `INPUT_BOXW.hwnd_parent` 由 `int` 改为 `void*`，
  `MENU_ITEM.id` 更名为 `idMenu`；
- 新增 `ITEM_FLAGS`、`CATE`、`mn::toPtr` / `mn::toUInt` 等类型与辅助函数。

插件只受 `Search_Init` 更名影响：源码改用 `InitType_Search`（同一数值），
其余新增能力与自动主题无关，未接入。实测 7.3 的 `GetVersion()` 返回
`7.3.0.261208`，`LoadTheme`、`OpenWindow(Set)`、`WinMain_Show` 行为与 7.2 一致，
因此不需要新增 `VersionAtLeast73()` 分支。

## 边框颜色（DWM）

主题 JSON 里有 `win_border` 字段。软件自己的设置界面切换主题时会调用
`DwmSetWindowAttribute(hwnd, 34 /*DWMWA_BORDER_COLOR*/, &color, 4)` 更新窗口最外层边框。

- **< 7.1**：内部主题函数只更新全局颜色表，不会更新 DWM 边框。因此插件在调用内部函数后，
  会读取目标主题的 `win_border`（取低 24 位）并补上这次 DWM 调用，避免窗口主体换了主题
  而边框仍是旧颜色。动态切换实测：切到深色主题后边框变为 `0x727272`，切回 BlueWhite
  后变为 `0xC88C50`。
- **>= 7.1**：官方 `LoadTheme` 已在内部完成边框颜色更新，插件只调用 API，不再重复设置。

## 设置窗口检测（v2）

ImGui docking 分支会为独立 ImGui 窗口创建原生平台窗口。实测设置窗口打开时，进程内出现：

```
class = 'ImGui Platform'
title = 'Settings'
vis   = True
```

因此插件只需 `EnumWindows` + `GetClassNameW` / `GetWindowTextW` + `IsWindowVisible`，并限定进程 PID，即可可靠判断设置窗口的打开 / 关闭，无需读 ImGui 内部结构。

## 版本自适应（仅旧版本，尽力而为）

`< 7.1` 且版本不一致时，插件在解压后的模块镜像里：

1. 搜索宽字符串 `.\theme\{}`；
2. 扫描代码里的 RIP 相对引用，找到引用该字符串的指令；
3. 向前回溯匹配的 prologue（`48 89 5C 24 10 48 89 7C 24 18 55`）定位函数入口，算出 RVA。

成功则继续提供功能；失败则功能静默，并在插件设置窗口显示版本不支持提示。该策略不保证对新版本有效，但不会造成崩溃。7.1+ 不走这条路径。

实测结果：

| 版本 | 结果 | RVA |
|---|---|---|
| 7.3.0.261208 | 官方 API 模式，不定位 RVA | — |
| 7.2.0.261205 | 官方 API 模式，不定位 RVA | — |
| 7.1.0.261127 | 官方 API 模式，不定位 RVA | — |
| 7.0.1.261107 | 内置表命中 | `0x1819D0` |
| 6.2.0.260501 | 自动定位成功（已加入内置表） | `0x17D970` |
| 6.1.0.260422 | 自动定位成功（已加入内置表） | `0x17D920` |
| 6.0.0.260417 | 自动定位成功（已加入内置表） | `0x17B150` |
| 5.9.0.260410 | 插件 SDK 版本不匹配，宿主不加载插件 | — |

## 版本风险

内置表只覆盖上表旧版本；`< 7.1` 的其它版本依赖自动定位，且只对代码布局相近的版本有效，定位失败时功能静默，不会崩溃。`>= 7.1` 只依赖官方 `LoadTheme` API，不受内部函数地址变化影响。
