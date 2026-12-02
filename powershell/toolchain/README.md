# 本地工具链（local-toolchain）使用说明

这套脚本会扫描本机已安装的工具，生成给 AI 助手读取的 `local-toolchain` skill，并在每次 `refresh` 时自动重新发布 REA 的 `rea-mcp.cmd`。本仓库只保存源文件；生成物都在 skill 目录。

先记住两个路径：

```powershell
$toolchain = 'C:\Users\guyue\code\scripts\powershell\toolchain\toolchain.ps1'
$skillQuery = 'C:\Users\guyue\.agents\skills\local-toolchain\query.ps1'
```

运行环境必须是 **PowerShell 7（`pwsh.exe`）**，没有 `.cmd` 启动器。

## 最常用：刷新本机清单

推荐流程是「先检查 → 修路径 → 再刷新 → 验收」，不要一上来就刷新：

```powershell
# 1. 只读预检：列出所有找不到的工具路径，不写任何文件
pwsh.exe -NoProfile -File $toolchain preflight

# 2. 按报错修好路径后刷新：生成清单 + 技能 + 发布 rea-mcp.cmd
pwsh.exe -NoProfile -File $toolchain refresh

# 3. 验收
pwsh.exe -NoProfile -File $toolchain doctor
pwsh.exe -NoProfile -File $toolchain rea-check
```

`refresh` 是两阶段的：先把预检、全部版本探测和所有待写内容在内存里算完并自检，**全部通过才落盘**，输出类似：

```text
== Preflight and probe (no files written yet) ==
Preflight: OK (all tool paths and source files present)
== Write inventory and skill ==
Refreshed: ...\inventory.json / inventory.md / query.ps1 / SKILL.md
Refreshed: C:\Users\guyue\.local\bin\rea-mcp.cmd
Refreshed: C:\Users\guyue\.local\share\rea\ida-mcp.json
Tools: 85 installed, 0 missing, 85 total
```

- 预检发现问题（路径/源文件缺失）时，`refresh` 中止并列出 `[类型] ID -> 路径`，**此时什么都没写**。改好后重跑即可，不需要刷新两次。
- 版本探测超时或进程启动失败、生成内容自检不过（占位符残留、JSON 非法、注册内容与清单不一致）都会中止，同样**零写入**，避免用半截结果覆盖旧产物。单个探测的上限是 10 秒，超时会杀掉整个进程树。
- `-Force` 只忽略预检类问题（例如某个工具路径暂时不存在），**不会**放过探测/生成类错误（不推荐；生成的清单会把这些工具标为 missing）。
- 加 `-OutputDirectory <路径>` 可以把生成物写到别处，默认是 `C:\Users\guyue\.agents\skills\local-toolchain`。
- `list` / `find` / `config` / `md` 在清单缺失时会自动 refresh；自动 refresh 遇到任何问题都只报错不写文件。

## 其他常用命令

```powershell
pwsh.exe -NoProfile -File $toolchain list              # 列出全部工具
pwsh.exe -NoProfile -File $toolchain find python       # 按 id/名称/路径/标签搜索
pwsh.exe -NoProfile -File $toolchain config            # 查看代理、镜像、注册表等配置事实
pwsh.exe -NoProfile -File $toolchain doctor            # 核心工具体检
pwsh.exe -NoProfile -File $toolchain rea-check         # 校验 REA 包装器（只读）
pwsh.exe -NoProfile -File $toolchain rea-check -Json   # 以上以 JSON 输出
pwsh.exe -NoProfile -File $toolchain help              # 查看完整帮助
```

给 AI 助手用的查询入口在生成目录里，agent 只看这里，不读源码目录：

```powershell
pwsh.exe -NoProfile -File $skillQuery find python
pwsh.exe -NoProfile -File $skillQuery config
pwsh.exe -NoProfile -File $skillQuery doctor
```

生成的文件：`inventory.json`（机器可读清单）、`inventory.md`（人读镜像）、`query.ps1`（AI 查询助手）、`SKILL.md`（agent 入口）。**不要在生成目录里手改这些文件**，改源文件后重新 `refresh`。

每条工具记录的 `version` 来自三类来源，对应 `version_probe` 字段：`ok`（探测成功）、`static`（规格里用 `static_version` 固定，例如 apktool 的 `.bat` 会 `pause`）、`none`（没有探测参数或不是可执行文件）。`timeout` / `start-failed` 属于异常，会让 `refresh` 直接中止而不写盘。

## REA 包装器（rea-mcp.cmd）

`C:\Users\guyue\.local\bin\rea-mcp.cmd` 和 `C:\Users\guyue\.local\share\rea\ida-mcp.json`（IDA MCP 注册文件）都由 `refresh` 自动拼装：分别从 `rea-mcp-template.cmd` 和 `ida-mcp-registration-template.json` 出发，用当前清单里的工具路径替换占位符，写回并备份为 `.bak`。

- 不要手改这两个生成文件；要改行为就改模板或 `rea-env.json`。
- `rea-check` 只做只读校验，不会写文件。它检查：无 BOM + CRLF、启动命令 `npx.cmd -y rea-agents@latest mcp`、每个环境变量是有效 `set` 或 `REM set` 占位、路径存在且与清单一致、版本漂移（例如 apktool 指到保留的 2.9.3 而不是活动的 3.0.3）。有 error/warning 时退出码为 1。

典型场景：winget 升级 JDK 25 后，`preflight` 会报 `java-jdk25` 路径不存在。只需在 `toolchain.ps1` 里改这一处 `exe`，再 `refresh`，新的 `JAVA_HOME` 会自动写进包装器。

REA skill 版本检查与更新：

```powershell
& 'C:\Program Files\nodejs\npx.cmd' -y rea-agents@latest doctor --skill --json
& 'C:\Program Files\nodejs\npx.cmd' -y rea-agents@latest setup --skill-client shared --skill --dry-run
```

只更新共享目录 `C:\Users\guyue\.agents\skills`，不要给某个 agent 单独装。Cloudflare skills 同理，用 `npx.cmd -y skills add https://github.com/cloudflare/skills -g -a codex -s '*' -y`。Cloudflare MCP 首次使用需 `opencode mcp auth cloudflare` 完成 OAuth。

## 更新通道（很重要）

`update-channels.json` 是**唯一权威**的更新通道记录；`toolchain.ps1` 里的 `source` 字段可能过期，不能用来决定怎么升级。原则：**不要用别的通道更新软件，也不要改变安装方式**，否则会造成环境冲突。

| 类别 | 工具举例 | 通道 | 检查 / 更新方式 |
| --- | --- | --- | --- |
| winget | Node.js、Git、gh、pwsh、Go、CMake、LLVM/Clang、VS Code、Visual Studio、Java 17/21/25、Zulu 11 | winget | `winget upgrade --include-unknown` |
| npm 自身 | npm | npm | `npm view npm version` / `npm install -g npm@latest` |
| npm 全局包 | pnpm、bun、opencode、cf、rea-agents | npm | `npm view <包名> version` |
| uv | Python 3.12.x、frida-tools、trafilatura、ida-mcp | uv | `uv python list --all-versions`、`uv tool list` / `uv tool upgrade <包名>` |
| Chocolatey | jre8 x64/x86 | choco | `choco outdated` |
| rustup | rustc、cargo、rustup | rustup | `rustup check` / `rustup update` |
| JetBrains Toolbox | Android Studio（自动更新） | Toolbox | Toolbox 界面 |
| Android Studio | SDK / NDK / platform-tools | Android Studio | SDK Manager 或 `android sdk` |
| Visual Studio 安装器 | MSVC / MSBuild / 内置 CMake/Ninja | VS Installer | Visual Studio Installer |
| 手动固定 | apktool、jadx MCP JAR、Kuna、Ghidra、objdump、WABT、IDA、REA 相关二进制 | 手动 ZIP/JAR | 保持固定版本，不自动升级 |
| dotnet tool | ilspycmd | dotnet tool | `dotnet tool update --global ilspycmd` |

几个常用的具体检查：

```powershell
# Python 3.12 是否有新的小版本
& 'C:\Users\guyue\AppData\Local\Microsoft\WinGet\Links\uv.exe' python list --all-versions

# npm / pnpm 是否有更新
& 'C:\Program Files\nodejs\npm.cmd' view npm version
& 'C:\Program Files\nodejs\npm.cmd' view pnpm version

# winget 管理的工具有哪些可升级
& 'C:\Users\guyue\AppData\Local\Microsoft\WindowsApps\winget.exe' upgrade --include-unknown
```

注意 Node.js 的 npm/npx 是随 Node 一起由 winget 安装的，但 npm **通过 npm 自身更新**，不要靠升级 Node 来更新 npm，也不要把 Node 换成官方安装包。

## 维护 / 开发参考

源文件说明：

| 文件 | 作用 |
| --- | --- |
| `toolchain.ps1` | 工具探针、preflight、清单生成、skill 生成、包装器发布 |
| `refresh.ps1` | `refresh` 的兼容包装脚本（会透传 `-Force`） |
| `overrides.json` | 长期约定与配置事实（代理、Java 路径等） |
| `update-channels.json` | 每个工具的权威更新通道 |
| `rea-env.json` | REA 包装器的环境变量映射与生成设置 |
| `rea-mcp-template.cmd` | GBK/CRLF 的包装器模板，含 `{{ENV_NAME}}` 占位符 |
| `ida-mcp-registration-template.json` | IDA MCP 注册文件的模板，含 `{{IDA_MCP_EXE}}` / `{{IDADIR}}` 占位符 |
| `query-template.ps1` / `skill-template.md` | 生成 `query.ps1` / `SKILL.md` 的模板 |
| `AGENTS.md` | 本目录给 AI 助手的项目说明 |

修改规则：

- 改长期约定 / 配置事实 → `overrides.json`
- 改更新通道 → `update-channels.json`
- 改 REA 包装器行为 → `rea-mcp-template.cmd` 或 `rea-env.json`
- 改 AI 查询命令 → `query-template.ps1`
- 改 skill 文案 → `skill-template.md`
- 增删工具探针 → `toolchain.ps1`
- 任何源文件改动后都要重新 `refresh`
