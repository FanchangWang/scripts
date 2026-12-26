# 逆向与 SDK 笔记（Maye Nano 8.0 SDK 5 / 历史 7.x）

## 兼容性分界

- **v3.0.0 及以上只支持 Maye Nano 8.0 及以上**（SDK 5，DLL 导出 `_MN_PLUGIN_INFO`）。
- **v2.6.1 是最后一个支持 Maye Nano 7.x 及以下的旧插件版本**（SDK 2，导出 `_MN_Info` / `_MN_Notify`，tag `mayenano-autotheme-v2.6.1`）。8.0 不再加载旧 `_MN_Info` 导出，因此 v3 不再保留 7.x 分支。
- 本文前半部分记录当前 v3 使用的 8.0 SDK 5 架构；7.x 及更早版本的逆向成果保留在后半部分，仅作历史与 v2.6.1 维护参考。

## 目标结构

- `Maye Nano.exe`（1.8 MB）：UPX 加壳的 Arae 运行时，插件由它加载。
- `app.arae`：资源容器。开头是 `OTTO`（MaterialIcons OTF 字体），后面是图片 / 语言 JSON，末尾有资源索引清单。
- `theme\*.json`：颜色表，值是 ARGB 整数。
- `cfg.json`：`theme` 字段指定当前主题文件名；留空 / `""` 表示默认主题。
- 插件 API 的 `GetCfgItem` / `SetCfgItem` 实际读写插件目录下的私有 `cfg.ini`，**不是** `cfg.json`；所以插件直接解析 `cfg.json` 取真实主题值，并在切换时自行写回 `cfg.json`。

## 8.0 SDK 5 插件架构

8.0.0.261226 的 `plugin\SDK\SDK_MN.hpp`（约 2491 行）定义了新的插件 ABI：

```cpp
#define MN_SDK_VERSION 5

struct PLUGIN_INFO {
    int          sdk_version;   // == 5
    const char*  name;
    const char*  description;
    const char*  version;
    const char*  author;
    const char*  email;
    const char*  homepage;
    void       (*fnLoad)();     // 必需，每次插件生命周期只调用一次
    void       (*fnDestroy)();  // 可选，仅应用退出时调用
};

void* _MN_PLUGIN_INFO(void* fn, void* ctx); // MN_PLUGIN_EXPORT
```

与旧版的关键差异：

- 导出口从 `_MN_Info`（`_PLUGIN_INFO`）变为 `_MN_PLUGIN_INFO`（`PLUGIN_INFO`）；没有 `type` 字段，也不再有 `fnNotify`。
- 通知从“宿主调用 `fnNotify` 枚举消息”改为事件订阅：插件在 `fnLoad` 中调用
  `mn::event::Subscribe(mn::event::type::..., callback)`，回调签名是普通的 `void()`。
- `fnLoad` 只在插件被加载时调用（启动时已启用，或在用户启用前加载）；若插件在启动时禁用，直到启用事件之前都不会 load。
- `fnDestroy` 只在应用退出时调用；`Plugin_Disable` 不会退订事件，也不会调用 `fnDestroy`。插件需要自己在 `Plugin_Disable` 停止监控、在 `Plugin_Enable` 幂等重启，在 `fnDestroy` 退订并销毁窗口 / 窗口类 / GDI 资源。
- 事件与 API 回调都在主线程执行；`LoadTheme` 等 UI / ImGui 相关 API 必须在主线程调用。

### v3 使用的官方 API

| API | 用途 |
|---|---|
| `mn::api::GetVersionString()` | 读取宿主版本字符串，显示在设置窗口 |
| `mn::api::LoadTheme(const char*)` | 加载主题，参数为文件名（含 `.json`），空指针 / 空串表示默认主题；只加载，不写 `cfg.json` |
| `mn::api::GetHwndMain()` | 获取主窗口句柄，用于 DPI / 定位 |
| `mn::api::IsMainWindowVisible()` | 判断主窗口是否可见 |
| `mn::api::OpenWindow(mn::api::Window::Set)` | 主窗口隐藏或最小化时打开软件设置窗口，用于预览 |
| `mn::event::Subscribe` / `UnsubscribeAll` | 订阅 / 清理生命周期与主窗口事件 |

`LoadTheme` 内部会同步更新 DWM 边框颜色，因此 v3 不再需要读取主题 JSON 的 `win_border` 或调用 `DwmSetWindowAttribute`。v3 也不再使用 RVA 表、运行时 RVA 自动定位或任何 7.x 版本分支。

### v3 实现映射

- `_MN_PLUGIN_INFO`：初始化 `mn::_MN_API_FN` / `mn::_MN_CTX`，返回 `.sdk_version = MN_SDK_VERSION`、`.fnLoad = _MN_Load`、`.fnDestroy = _MN_Destroy`。
- `_MN_Load`：初始化路径，订阅 `Plugin_Enable` / `Plugin_Disable` / `Plugin_OpenOption` / `WinMain_Show`，然后调用幂等的 `StartMonitor()`。
- `StartMonitor()`：用 `g_running.exchange(true)` 防重入；加载配置、创建 dispatcher + 设置窗口、初始化 UI 主题，按需启动监控线程。
- `OnPluginDisable` → `StopMonitor(false)`：停止监控线程与临界区，保留窗口（与 v2.6.1 语义一致）。
- `OnPluginEnable` → `StartMonitor()`：重新加载配置并重启监控，窗口已存在时 `CreateWindows()` 直接复用。
- `OnPluginOpenOption` → `Post(MN_SHOW_UI)`：响应 8.0 插件管理器的“选项”入口。
- `OnWinMainShow`：主窗口首次显示时弹出被延迟的首次设置窗口；监控线程同时以 `IsAppMainWindowVisible()` 兜底。
- `_MN_Destroy`：`mn::event::UnsubscribeAll()` 后 `StopMonitor(true)`，销毁窗口、注销窗口类并释放 GDI 对象。
- 监控线程把主题名通过 `PostMessage` 发给 dispatcher 窗口，在 UI 线程的窗口过程里调用 `mn::api::LoadTheme`，避免跨线程访问 ImGui。
- 设置窗口联动仍通过 `EnumWindows` 查找本进程 `class = ImGui Platform`、`title = Settings` 的可见窗口（8.0 未改变该 ImGui 平台窗口特征）。
- 预览主题时：主窗口可见且未最小化则跳过 `OpenWindow(Set)` 直接调用 `LoadTheme`；否则调用 `OpenWindow(Set)` 打开软件设置窗口再加载。

8.0.0.261226 实测：插件加载后日志显示 `version='8.0.0.261226' official LoadTheme API mode (SDK 5)`；首次弹窗延迟至 `WinMain_Show`；预览深色 / 浅色通过 `LoadTheme` 切换并写回 `cfg.json`，主窗口可见时不额外打开设置窗口；主窗口隐藏时触发 `OpenWindow(Set)`；系统浅色 / 深色注册表变化触发自动切换；退出时进程正常结束。

## 历史：官方 LoadTheme API（7.1+，v2.6.1 仍在使用）

7.1.0.261127 的 SDK 新增 `Api::LoadTheme`（opcode 310，非线程安全）：

```cpp
void LoadTheme(const char* themeFileName = Null); // u8 文件名（含后缀），Null = 默认
```

REA 检查 7.1 解包镜像：`.\theme\{}` 字符串仍只有一处引用，位于 RVA `0x181BC0`（7.0.1 为 `0x1819D0`），函数大小同为 `0x57B`，字节码 79% 一致（差异均为地址重定位）。官方 API 就是内部主题函数的封装，7.1+ 不再需要逆向定位，且 `LoadTheme` 内部会更新 DWM 边框颜色。

v2.6.1 因此在运行时按 `GetVersionString()` 分流：7.1+ 使用 `LoadTheme`；旧版本使用内置 RVA 表 + 自动定位（SEH 保护）。这些代码已在 v3 中全部删除。

### 7.x SDK 演进摘要（历史）

- **7.2.0.261205**：`MN_SDK_VERSION` 仍为 `2`，`_PLUGIN_INFO` / `_SEARCH_INFO` 布局不变；`PFN_Notify` 第一参数改为 `mn::code::notify`；新增 `mn::VERSION`、`Api::GetVersion2`、`InputBox`、菜单事件与 `WinMain_Show` 等主窗口事件；修复 `Destroy` 未按约定回调。v2.6.1 借此优化首次弹窗与预览。
- **7.3.0.261208**：`MN_SDK_VERSION` 仍为 `2`，ABI 兼容；事件数值保留，新增 `WinMain_SetFocus` / `WinMain_KillFocus`，删除旧别名 `Search_Init`（保留 `InitType_Search = 5000`）；新增 `MemCreate` / `MemFree` / `GetHwndMain` 及分类、项目编辑 API。v2.6.1 只受 `Search_Init` 更名影响，其余能力未接入。

## 历史：7.0.1 及更早版本的逆向研究（v2.6.1 及更早）

> 以下内容仅作历史存档；v3 不包含这些逻辑，Maye Nano 7.x 及以下请使用 v2.6.1。

- `Maye Nano.exe` 为 UPX 加壳 Arae 运行时；运行时从进程内存按节表重建 PE 后可读字符串并交给 Ghidra 分析（需 8 GB heap）。
- 通过 IAT hook `CreateFileW` 并触发真实主题切换，抓到 `.\theme\Black-1.json` 的 16 层调用栈，定位到 7.0.1 内部主题函数 RVA `0x1819D0`：`void ApplyTheme(const char* utf8ThemeFile); // NULL = 默认主题`。其行为是重置全局颜色表、拼接 `.\theme\{name}`、解析 JSON、写回全局颜色表。
- 因为 ImGui 有线程亲和性，监控线程通过 message-only / dispatcher 窗口把主题名 `PostMessage` 回主线程再调用。
- 旧版内部主题函数不更新 DWM 最外层边框；v2.x 在调用后读取主题 JSON 的 `win_border`（取低 24 位）并调用 `DwmSetWindowAttribute(hwnd, 34 /*DWMWA_BORDER_COLOR*/, ...)` 补齐。
- v2.x 内置的 `< 7.1` RVA 表：7.0.1.261107 → `0x1819D0`，6.2.0.260501 → `0x17D970`，6.1.0.260422 → `0x17D920`，6.0.0.260417 → `0x17B150`；未知旧版本尝试通过 `.\theme\{}` 宽字符串的 RIP 相对引用 + 匹配 prologue 定位，失败则静默降级。
- 5.9.0.260410 的插件 SDK 版本不匹配，宿主不加载插件。
- 7.0.1 / 7.1 及旧版模拟环境的历史细节见 git 历史中的本文档与 v2.6.1 tag。

## 版本风险

v3 仅支持 Maye Nano 8.0+（SDK 5）。若后续 8.x 更改 SDK ABI 或导出口名称，需同步官方 `SDK_MN.hpp` 并重新编译；宿主发现 SDK 版本不匹配时不会加载插件。Maye Nano 7.x 及以下不受影响，继续使用固定保留的 v2.6.1。
