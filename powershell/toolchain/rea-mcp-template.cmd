@echo off
set "PATH=C://Program Files\nodejs;%PATH%"
REM ==============================================================================
REM REA MCP 统一启动脚本   rea-agents@latest
REM ------------------------------------------------------------------------------
REM 所有 AI 客户端的 REA MCP command 都指向本文件 请使用绝对路径
REM 维护原则 只改本文件 客户端配置里不要再写 environment 或 env
REM 状态约定 未被 REM 注释的 set 行表示本机已确认存在
REM         以 REM set 开头的行表示 REA 支持但本机未安装 或仅 Linux/macOS 可用
REM 版本原则 外部依赖按 REA 7.2.0 支持或推荐的版本安装 旧版本仅保留备查
REM 分组索引 1 JVM与运行时  2 原生反编译引擎  3 离线二进制诊断  4 Android
REM         5 .NET  6 网络与浏览器  7 Linux专用  8 macOS专用
REM         9 REA协议调优  10 Ghidra细项  11 内置能力  12 启动命令
REM ==============================================================================

REM ------------------------------------------------------------------------------
REM [1] JVM 与运行时基础
REM 作用 JADX MCP 需要 Java 17 以上完整 JDK Ghidra 12.2 需要 Java 25 完整 JDK
REM REA 只读取本脚本的 JAVA_HOME 并同时供 JADX 与 Ghidra 使用 因此启用 JDK 25
REM 本机 Java 路径清单 按版本从低到高
REM   Java 8  JRE   1.8.0_513        C:\Program Files\Java\latest\jre-1.8           无 javac 不满足 REA
REM   Java 8  JRE   1.8.0_513 x86    C:\Program Files (x86)\Java\latest\jre-1.8     无 javac 不满足 REA
REM   Java 11 JRE   11.0.33.1 Zulu   C:\Program Files\Zulu\zulu-11-jre            无 javac 不满足 REA
REM   Java 17 JDK   17.0.12          C:\Program Files\Java\jdk-17                JADX 最低可用版本
REM   Java 21 JDK   21.0.13.0.2      C:\Program Files\Java\latest\jdk-21       原有版本中最优 JADX 选择
REM   Java 25 JDK   25.0.5.1         {{JAVA_HOME}}  Ghidra 12.2 必需 当前启用
REM 结论 Java 17 是 JADX 下限 Java 21 是原有版本最优解 Java 25 同时满足 JADX 17+ 与 Ghidra 12.2
REM ------------------------------------------------------------------------------
set "JAVA_HOME={{JAVA_HOME}}"
REM set "GHIDRA_MAXMEM=4096"              Ghidra 图形分析最大堆内存 MB
REM set "GHIDRA_HEADLESS_MAXMEM=4096"     Ghidra 无界面分析最大堆内存 MB

REM ------------------------------------------------------------------------------
REM [2] 原生二进制深度反编译引擎
REM 作用 对 PE ELF Mach-O 给出伪代码 汇编 符号 调用图 是 REA 最核心的分析能力
REM 本机可用 IDA Ghidra 12.2 Kuna 1.1003 未装 Hopper 与 JEB
REM ------------------------------------------------------------------------------
REM IDA Pro 通过上游 IDA MCP 注册文件接入 本机使用 IDA Professional 9.4
set "REA_IDA_MCP_CONFIG={{REA_IDA_MCP_CONFIG}}"
set "IDADIR={{IDADIR}}"
REM IDA 旧版 7.7 位于 code-tools\binary-analysis\ida-pro 仅供 BinDiff 比对

REM Ghidra 12.2 是 REA 7.2.0 验证版本 目录下应含 support 与 Ghidra 子目录
set "GHIDRA_INSTALL_DIR={{GHIDRA_INSTALL_DIR}}"
REM 旧版 Ghidra 12.1.4 保留在 code-tools\binary-analysis\ghidra\12.1.4 备用
REM 12.2 安装包 ghidra_12.2_PUBLIC_20261016.zip 保留在 ghidra 根目录
REM 12.2 的 application.java.min 为 25 所以 JAVA_HOME 必须指向 JDK 25

REM Kuna 开源反编译器 使用用户指定的 1.1003 Windows x64 发行版
REM REA 7.2.0 验证版本为 1.1000 1.1003 可运行但 doctor 与 Evidence 会标为未验证
REM REA Kuna 提供端目前不支持 Windows 主机 此路径仅作预留与未来迁移使用
set "REA_KUNA_COMMAND={{REA_KUNA_COMMAND}}"
REM Kuna --version 实测输出 kuna 1.1003
REM set "REA_KUNA_CACHE_DIR=C:\Users\guyue\.local\share\rea\kuna-cache"  Kuna 项目导出缓存根目录
REM set "REA_KUNA_CACHE_MAX_BYTES=1073741824"        Kuna 缓存上限 默认 4 GiB
REM set "REA_KUNA_PROJECT_TIMEOUT_MS=120000"         项目分析超时
REM set "REA_KUNA_TIMEOUT_MS=120000"                 单次调用超时
REM set "REA_KUNA_JOBS=4"                            并行任务数 默认为 1 结果最稳定

REM Hopper 反编译器 仅 macOS 与 Linux 可用 需指定 launcher 与加载参数
REM set "HOPPER_LAUNCHER_PATH=/Applications/Hopper Disassembler v5.app/Contents/MacOS/hopper"
REM set "HOPPER_LOADER_ARGS_JSON={}"
REM set "REA_HOPPER_STARTUP_TIMEOUT_MS=120000"       Hopper 启动超时
REM set "REA_HOPPER_DEMO_DIALOG_TIMEOUT_MS=5000"     Demo 弹窗等待
REM set "REA_HOPPER_CALLER_SCAN_BUDGET_MS=2000"      调用方扫描预算
REM set "REA_MANAGED_LINUX_HOPPER_LAUNCHER="         Linux 托管版 Hopper 启动器

REM JEB 商业反编译器 需外部 JEB 客户端提供 MCP 服务
REM set "REA_JEB_MCP_URL=http://127.0.0.1:8080/mcp"  JEB MCP 地址
REM set "REA_JEB_MCP_TIMEOUT_MS=120000"              JEB 调用超时

REM 强制选择分析引擎 未设置时 REA 按目标格式自动选择
REM set "REA_ANALYSIS_PROVIDER=ida"                  可选 ida ghidra hopper kuna

REM ------------------------------------------------------------------------------
REM [3] 离线二进制诊断与专用格式工具
REM 作用 不依赖反编译器 直接读取 ELF PE Mach-O 固件 数据包 WASM 等底层事实
REM 本机已装 GNU objdump 2.47 WinLibs Rizin 0.9.1 WABT 1.0.42 TShark 5.0.1
REM objdump 与 Rizin 用绝对路径 WABT 用 bin 目录 TShark 与 capinfos 用安装目录
REM TShark 本机未装 Npcap 仅做离线 pcap 文件解析 实时抓包仍用 Reqable
REM 其余项仍未安装或仅 Linux 可用 继续保留为注释
REM ------------------------------------------------------------------------------
set "REA_OBJDUMP_COMMAND={{REA_OBJDUMP_COMMAND}}"
REM GNU objdump 2.47.20260726 来自 WinLibs MinGW-w64 GNU Binutils
REM set "REA_GDB_COMMAND=gdb"                      GDB 调试器 仅 Linux 持久会话
set "REA_YARA_COMMAND={{REA_YARA_COMMAND}}"
set "REA_RIZIN_COMMAND={{REA_RIZIN_COMMAND}}"
REM Rizin 0.9.1 Windows x64 静态命令可用 调试会话清理有 Windows 限制
REM set "REA_CUTTER_BRIDGE_DIR="                   Cutter 桥接插件目录 未装
set "REA_WABT_BIN_DIRECTORY={{REA_WABT_BIN_DIRECTORY}}"
REM WABT 1.0.42 用于 WASM 转 WAT 目录内需含 wasm-objdump 与 wasm2wat
REM set "REA_BINWALK_COMMAND=binwalk"              Binwalk 固件镜像提取 仅 Linux
REM set "REA_UNBLOB_COMMAND=unblob"                Unblob 固件解包 仅 Linux
REM set "REA_SIGROK_COMMAND=sigrok-cli"            sigrok 逻辑信号解码 仅 Linux
REM set "REA_SIGROK_PRLIMIT_COMMAND=prlimit"       sigrok 资源限制包装 仅 Linux
set "REA_TSHARK_COMMAND={{REA_TSHARK_COMMAND}}"
REM set "REA_TSHARK_PRLIMIT_COMMAND=prlimit"       TShark 资源限制包装 仅 Linux
set "REA_CAPINFOS_COMMAND={{REA_CAPINFOS_COMMAND}}"
REM TShark 与 capinfos 均为 Wireshark 5.0.1 自带
REM set "REA_MITMDUMP_COMMAND=mitmdump"            mitmdump 原生流量抓取 仅 Linux
REM set "REA_FIRMWARE_PRLIMIT_COMMAND=prlimit"     固件工具资源限制 仅 Linux
REM set "REA_EVM_PRLIMIT_COMMAND=prlimit"          EVM 工具资源限制 仅 Linux
REM set "REA_JAVASCRIPT_PRLIMIT_COMMAND=prlimit"   JS 运行时资源限制 仅 Linux
REM set "REA_PWNTOOLS_PYTHON=python3"              pwntools Python 仅 Linux x64
REM set "REA_PWNTOOLS_MAX_INPUT_BYTES=1048576"     pwntools 输入上限
REM set "REA_PWNDBG_GDB=gdb"                       pwndbg 使用的 GDB
REM set "REA_PWNDBG_GDBINIT="                      pwndbg 初始化脚本
REM set "REA_PWNDBG_VENV_PATH="                    pwndbg 虚拟环境
REM set "REA_CLANG=clang"                          clang 用于本机编译探针
REM set "REA_LLD_LINK=lld-link"                    lld-link 链接器探针

REM ------------------------------------------------------------------------------
REM [4] Android 与 APK
REM 作用 JADX 反编译 Java 代码 Apktool 解码资源 adb 操作真机或模拟器
REM 本机 JADX MCP Apktool 3.0.3 与 adb 均可用
REM Apktool 已按版本拆分 2.9.3 为旧版保留 3.0.3 为当前启用
REM Android SDK 根目录 C:\Users\guyue\AppData\Local\Android\Sdk
REM REA 只读 platform-tools\adb.exe 不读取 NDK build-tools emulator 或 aapt2
REM ANDROID_HOME 与 ANDROID_SDK_ROOT 都不被 REA 使用 因此无需设置
REM APK 签名与清单检查为 REA 内置静态解析 不调用 apksigner zipalign
REM ------------------------------------------------------------------------------
set "REA_JADX_MCP_JAR={{REA_JADX_MCP_JAR}}"
REM 以下为 JADX 运行参数 需要时取消注释
REM set "REA_JADX_HEAP_MIB=4096"                   JADX 堆大小 MB
REM set "REA_JADX_ACTIVE_PROCESSOR_COUNT=4"        JADX 并行处理器数
REM set "REA_JADX_OPERATION_TIMEOUT_MS=120000"     JADX 单次操作超时

set "REA_APKTOOL_COMMAND={{REA_APKTOOL_COMMAND}}"
set "REA_ADB_PATH={{REA_ADB_PATH}}"
REM Flutter APK 为内置静态解析 不需要外部工具

REM ------------------------------------------------------------------------------
REM [5] .NET 与托管代码
REM 作用 ilspycmd 命令行用于程序集反编译与 CIL 读取
REM 本机已通过 dotnet tool 安装 ilspycmd 11.2.0.10050 位于 code-tools 版本目录
REM ILSpy GUI 8.0 与 9.0 预览版仅作图形界面保留 REA 不使用
REM ------------------------------------------------------------------------------
set "REA_ILSPY_CMD_PATH={{REA_ILSPY_CMD_PATH}}"

REM ------------------------------------------------------------------------------
REM [6] 网络 浏览器与流量抓包
REM 作用 页面结构 DOM 网络请求 截图 以及 pcap SAZ 抓包内容读取
REM 本机 Chrome 可用 Fiddler SAZ 与 HAR 为内置静态解析
REM ------------------------------------------------------------------------------
set "REA_BROWSER_EXECUTABLE={{REA_BROWSER_EXECUTABLE}}"
REM set "REA_BROWSER_NO_SANDBOX=1"                 容器中禁用浏览器沙箱
REM set "REA_MITMDUMP_COMMAND=mitmdump"            mitmdump 原始流量捕获 仅 Linux

REM ------------------------------------------------------------------------------
REM [7] Linux 专用工具
REM 作用 离线 ELF 布局 记录化崩溃 进程行为捕获 需要 Linux x64 与 PTY
REM 本机为 Windows 全部保持注释
REM ------------------------------------------------------------------------------
REM set "REA_PWNTOOLS_PYTHON=python3"              见第 3 组 pwntools
REM set "REA_PWNDBG_GDBINIT="                      见第 3 组 pwndbg
REM set "REA_DARWIN_MODULE_CACHE_PATH="            见第 8 组 Darwin 缓存

REM ------------------------------------------------------------------------------
REM [8] macOS 与 Darwin 专用
REM 作用 Swift 符号还原与 Apple 平台分析 本机不适用 全部保持注释
REM ------------------------------------------------------------------------------
REM set "REA_DARWIN_SWIFTC_PATH=swiftc"            Swift 编译器
REM set "SDKROOT="                                 macOS SDK 路径
REM set "REA_SWIFTC_COMPILE_TIMEOUT_MS=120000"     Swift 编译超时

REM ------------------------------------------------------------------------------
REM [9] REA MCP 协议与全局调优
REM 作用 控制对外暴露的工具族 输入输出 schema 体积 预算与日志
REM 默认不设置即为全部工具族 若上下文过大可按需启用工具族白名单
REM ------------------------------------------------------------------------------
REM 可选工具族 共 19 个 用英文逗号分隔
REM direct enhanced native artifact managed firmware uefi android pcap flutter
REM frida apktool jeb adb browser electron javascript-runtime application session
REM set "REA_MCP_TOOL_FAMILIES=native,managed,android,application,session"
REM set "REA_MCP_TOOL_CATALOG_PROFILE=full"         工具目录档位
REM set "REA_MCP_INPUT_SCHEMA_PROFILE=compact"      输入 schema 简版
REM set "REA_MCP_OUTPUT_SCHEMA_PROFILE=compact"     输出 schema 简版
REM set "REA_MCP_MAX_RESPONSE_BYTES=262144"         单次响应上限
REM set "REA_MCP_MAX_INPUT_ELEMENTS=1000"           输入元素上限
REM set "REA_MCP_INITIALIZE_BUDGET_MS=30000"        握手预算
REM set "REA_MCP_TOOLS_LIST_BUDGET_MS=30000"        tools list 预算
REM set "REA_MCP_FIRST_CATALOG_BUDGET_MS=30000"     首次目录预算
REM set "REA_MCP_DOCTOR_DEADLINE_MS=30000"          doctor 超时
REM set "REA_LOG_LEVEL=info"                        日志级别
REM set "REA_REFERENCE_SECRET_PATTERNS_JSON="       自定义敏感信息规则
REM set "REA_NATIVE_MATCHING_REPRESENTATION_BYTES=" 原生匹配表示上限
REM set "REA_REGEX_MATCHING_DEADLINE_MS=2000"       正则匹配超时
REM set "REA_REGEX_WORKER_HEAP_REQUEST_MIB=512"     正则工作堆
REM set "REA_BRIDGE_MAX_REQUEST_BYTES=1048576"      桥接请求上限
REM set "REA_BRIDGE_MAX_REPLY_BYTES=1048576"        桥接回复上限
REM set "REA_CAPTURE_DECODER_OLD_GENERATION_MIB="   抓包解码旧代上限
REM set "REA_CAPTURE_PACKET_JSON_EXPANSION_BYTES="  数据包 JSON 展开上限
REM set "REA_ASAR_MAX_HEADER_BYTES="                ASAR 头读取上限
REM set "REA_ASAR_MAX_LISTING_BYTES="               ASAR 列表上限
REM set "REA_JAVASCRIPT_MEMBER_MUTATION_ALIAS_STATES=" JS 别名状态数
REM set "REA_WINDOWS_CHANGE_TIME_DRIFT_MS="         Windows 变更时间漂移
REM set "REA_WINDOWS_CHANGE_TIME_SETTLE_MAX_POLLS=" Windows 变更稳定轮询次数
REM set "REA_WINDOWS_CHANGE_TIME_SETTLE_POLL_MS="   Windows 变更轮询间隔

REM ------------------------------------------------------------------------------
REM [10] Ghidra 细项参数
REM 作用 控制 Ghidra 语言 分析器 反编译载荷 项目复用与值流分析
REM ------------------------------------------------------------------------------
REM set "REA_GHIDRA_STARTUP_TIMEOUT_MS=180000"     启动超时
REM set "REA_GHIDRA_DECOMPILE_TIMEOUT_SECONDS=120" 反编译超时
REM set "REA_GHIDRA_DECOMPILE_MAX_PAYLOAD_MIB=32"  反编译载荷上限
REM set "REA_GHIDRA_LANGUAGE_ID="                  导入语言标识
REM set "REA_GHIDRA_COMPILER_SPEC_ID="             编译器规格
REM set "REA_GHIDRA_DISABLED_ANALYZERS="           禁用的分析器列表
REM set "REA_GHIDRA_SEED_FILE="                    分析种子文件
REM set "REA_GHIDRA_PROJECT_PATH="                 复用已有项目
REM set "REA_GHIDRA_CHECKPOINT_DIR="               检查点目录
REM set "REA_GHIDRA_PROGRAM_NAME="                 程序名
REM set "REA_GHIDRA_NATIVEAOT_JAR="                NativeAOT 辅助 jar
REM set "REA_GHIDRA_VALUE_FLOW_MAX_OPERATIONS="    值流最大操作数
REM set "REA_GHIDRA_VALUE_FLOW_MAX_INPUTS_PER_OPERATION=" 单操作最大输入
REM set "REA_GHIDRA_VALUE_FLOW_MAX_EDGES="         值流最大边数

REM ------------------------------------------------------------------------------
REM [11] REA 内置能力 无需外部工具
REM 作用 以下目标由 REA 静态解析 直接提供对应 inspect 工具
REM 目标 Go 构建元数据 GPU 代码对象 GGUF 与 safetensors 模型
REM      IL2CPP metadata Godot PCK Rust 依赖 PE 证书 PE 导入表
REM      Windows LNK ELF notes DWARF ELF 依赖 二进制加固 Apple IPS
REM      Linux 内核模块 Erlang BEAM NuGet 包 SQLite APK 签名
REM      Flutter APK PyInstaller Deno compile 静态 .NET 程序集
REM ------------------------------------------------------------------------------

REM ------------------------------------------------------------------------------
REM [12] 启动 REA MCP
REM 注意 必须使用绝对路径调用 npx 避免客户端 PATH 差异
REM ------------------------------------------------------------------------------
"C:\Program Files\nodejs\npx.cmd" -y rea-agents@latest mcp
