param(
  [Parameter(Position = 0)]
  [ValidateSet('list', 'find', 'preflight', 'refresh', 'doctor', 'config', 'raw', 'md', 'rea-check', 'help')]
  [string]$Command = 'list',
  [Parameter(Position = 1)]
  [string]$Query = '',
  [switch]$Json,
  [switch]$Force,
  [string]$OutputDirectory = 'C:\Users\guyue\.agents\skills\local-toolchain',
  [string]$WrapperPath = ''
)

$ErrorActionPreference = 'Stop'
$ScriptRoot = $PSScriptRoot
$ManifestPath = Join-Path $OutputDirectory 'inventory.json'
$MarkdownPath = Join-Path $OutputDirectory 'inventory.md'
$SkillPath = Join-Path $OutputDirectory 'SKILL.md'
$OverridesPath = Join-Path $ScriptRoot 'overrides.json'
$TemplatePath = Join-Path $ScriptRoot 'skill-template.md'
$QueryTemplatePath = Join-Path $ScriptRoot 'query-template.ps1'
$QueryPath = Join-Path $OutputDirectory 'query.ps1'
$ReaCheckPath = Join-Path $ScriptRoot 'rea-env.json'
$IdaRegistrationTemplatePath = Join-Path $ScriptRoot 'ida-mcp-registration-template.json'
$ChannelsPath = Join-Path $ScriptRoot 'update-channels.json'
$Today = (Get-Date).ToString('yyyy-MM-dd')
$RunHint = 'pwsh.exe -NoProfile -File "' + $PSCommandPath + '"'
# 单个工具版本探测的上限（秒）。超过即杀掉进程树，用已读到的输出继续，避免 refresh 永久卡住。
$VersionProbeTimeoutSeconds = 10

function Write-BytesAtomic {
  param([string]$Path, [byte[]]$Bytes)
  $dir = Split-Path -Parent $Path
  if ($dir -and -not (Test-Path -LiteralPath $dir)) {
    New-Item -ItemType Directory -Path $dir -Force | Out-Null
  }
  # 先写临时文件再替换，避免中途失败留下半截文件。
  $tmp = '{0}.tmp-{1}' -f $Path, $PID
  [System.IO.File]::WriteAllBytes($tmp, $Bytes)
  Move-Item -LiteralPath $tmp -Destination $Path -Force
}

function Write-Utf8NoBom {
  param([string]$Path, [string]$Text)
  Write-BytesAtomic -Path $Path -Bytes ([System.Text.UTF8Encoding]::new($false)).GetBytes($Text)
}

function Get-VersionProbe {
  param([string]$Exe, [string[]]$Argv, [int]$TimeoutSeconds = 0)
  if (-not $Exe -or -not $Argv -or $Argv.Count -eq 0) {
    return [pscustomobject]@{ status = 'skipped'; text = $null; detail = 'no probe arguments' }
  }
  $timeout = if ($TimeoutSeconds -gt 0) { $TimeoutSeconds } else { $VersionProbeTimeoutSeconds }

  # 用 Process 而不是 `&`：像 apktool.bat 这类批处理在非交互模式下会 `pause`，
  # 直接调用会永久阻塞 refresh。超时后杀掉整个进程树，再用已读到的输出。
  $psi = [System.Diagnostics.ProcessStartInfo]::new()
  $ext = [System.IO.Path]::GetExtension($Exe).ToLowerInvariant()
  try {
    if ($ext -in @('.bat', '.cmd')) {
      # 用 ArgumentList 交给 .NET 拼命令行；手写 `"{exe}" {args}` 会被 cmd /c 的首尾引号规则吃掉末尾引号。
      $psi.FileName = $env:ComSpec
      [void]$psi.ArgumentList.Add('/c')
      [void]$psi.ArgumentList.Add($Exe)
      foreach ($a in $Argv) { [void]$psi.ArgumentList.Add([string]$a) }
    } else {
      $psi.FileName = $Exe
      foreach ($a in $Argv) { [void]$psi.ArgumentList.Add([string]$a) }
    }
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $proc = [System.Diagnostics.Process]::Start($psi)
  } catch {
    return [pscustomobject]@{ status = 'start-failed'; text = $null; detail = $_.Exception.Message }
  }
  if (-not $proc) {
    return [pscustomobject]@{ status = 'start-failed'; text = $null; detail = 'Process.Start returned null' }
  }

  $outTask = $proc.StandardOutput.ReadToEndAsync()
  $errTask = $proc.StandardError.ReadToEndAsync()
  $timedOut = -not $proc.WaitForExit($timeout * 1000)
  if ($timedOut) {
    Write-Host ("  [probe] timeout {0}s, killing: {1} {2}" -f $timeout, (Split-Path -Leaf $Exe), ($Argv -join ' '))
    try { $proc.Kill($true) } catch { }
  }
  try { $proc.WaitForExit() } catch { }
  $stdout = try { $outTask.GetAwaiter().GetResult() } catch { '' }
  $stderr = try { $errTask.GetAwaiter().GetResult() } catch { '' }

  $lines = @()
  foreach ($block in @($stdout, $stderr)) {
    if ($block) { $lines += ($block -split "`r?`n") }
  }
  # 有些工具先打印一行标题（如 scoop 的 "Current Scoop version:"），版本在下一行。
  # 取第一个带数字的非空行，避免把标题当成版本；全无数字时退回第一行非空输出。
  $nonEmpty = @($lines | Where-Object { $_ -match '\S' })
  $line = $nonEmpty | Where-Object { $_ -match '\d' } | Select-Object -First 1
  if (-not $line) { $line = $nonEmpty | Select-Object -First 1 }
  $text = if ($line) { ($line -replace '\s+', ' ').Trim() } else { $null }
  $status = if ($timedOut) { 'timeout' } elseif (-not $text) { 'no-output' } else { 'ok' }
  $detail = if ($timedOut) {
    if ($text) { "killed after ${timeout}s; partial output: $text" } else { "killed after ${timeout}s; no output" }
  } elseif (-not $text) {
    'exit %s with no output' -f $(try { [string]$proc.ExitCode } catch { '?' })
  } else { '' }
  return [pscustomobject]@{ status = $status; text = $text; detail = $detail }
}

function Resolve-Exe {
  param([string]$Explicit, [string]$CommandName)
  if ($Explicit -and (Test-Path -LiteralPath $Explicit)) { return $Explicit }
  if (-not $CommandName) { return $null }
  $candidates = @(Get-Command -Name $CommandName -All -ErrorAction SilentlyContinue)
  # Process.Start 不能直接执行 .ps1 脚本 shim；同目录通常还有 .cmd/.exe，优先取可执行的那个。
  foreach ($ext in @('.exe', '.cmd', '.bat')) {
    $hit = $candidates |
      Where-Object { $_.Source -and [System.IO.Path]::GetExtension($_.Source).ToLowerInvariant() -eq $ext } |
      Select-Object -First 1
    if ($hit) { return $hit.Source }
  }
  $first = $candidates | Where-Object Source | Select-Object -First 1
  if ($first) { return $first.Source }
  return $null
}

function Get-GbkEncoding {
  try { return [System.Text.Encoding]::GetEncoding(936) }
  catch {
    [void][System.Text.CodePagesEncodingProvider]::Instance
    return [System.Text.Encoding]::GetEncoding(936)
  }
}

function Get-GbkText {
  param([string]$Path)
  return (Get-GbkEncoding).GetString([System.IO.File]::ReadAllBytes($Path))
}

function Write-GbkText {
  param([string]$Path, [string]$Text)
  Write-BytesAtomic -Path $Path -Bytes (Get-GbkEncoding).GetBytes($Text)
}

function Invoke-Preflight {
  $problems = [System.Collections.Generic.List[object]]::new()
  $specs = @(Get-Specs)
  foreach ($s in $specs) {
    if ($s.source -eq 'generated' -or $s.kind -eq 'config') {
      # 生成物（如 ida-mcp.json）由 refresh 自己写出，首次运行时本来就不存在，不能作为 preflight 失败。
      continue
    }
    if ($s.exe) {
      # Explicit paths are authoritative: a stale path must be reported even when a same-named command is on PATH.
      if (-not (Test-Path -LiteralPath $s.exe)) {
        $problems.Add([pscustomobject]@{ kind = 'tool'; id = $s.id; target = $s.exe })
      }
    } else {
      $exe = Resolve-Exe -CommandName $s.command
      if (-not $exe -or -not (Test-Path -LiteralPath $exe)) {
        $problems.Add([pscustomobject]@{ kind = 'tool'; id = $s.id; target = $s.command })
      }
    }
  }
  foreach ($p in @($OverridesPath, $ChannelsPath, $ReaCheckPath, $IdaRegistrationTemplatePath, $TemplatePath, $QueryTemplatePath)) {
    if (-not (Test-Path -LiteralPath $p)) {
      $problems.Add([pscustomobject]@{ kind = 'source'; id = (Split-Path -Leaf $p); target = $p })
    }
  }
  $cfgPath = Join-Path $ScriptRoot 'rea-env.json'
  if (Test-Path -LiteralPath $cfgPath) {
    $cfg = Get-Content -LiteralPath $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($cfg.generate) {
      $template = Join-Path $ScriptRoot $cfg.template
      if (-not (Test-Path -LiteralPath $template)) {
        $problems.Add([pscustomobject]@{ kind = 'template'; id = 'rea-mcp-template'; target = $template })
      }
    }
  }
  return $problems.ToArray()
}

function New-GeneratedFile {
  param(
    [string]$Label,
    [string]$Path,
    [string]$Text,
    [ValidateSet('utf8', 'gbk')][string]$Encoding = 'utf8',
    [switch]$Backup
  )
  return [pscustomobject]@{ label = $Label; path = $Path; text = $Text; encoding = $Encoding; backup = [bool]$Backup }
}

function Get-ReaWrapperPlan {
  param([array]$Tools)
  $cfg = Get-Content -LiteralPath $ReaCheckPath -Raw -Encoding UTF8 | ConvertFrom-Json
  if (-not $cfg.generate) { Write-Host 'REA wrapper: generation disabled in rea-env.json; skipped.'; return $null }
  $templatePath = Join-Path $ScriptRoot $cfg.template
  if (-not (Test-Path -LiteralPath $templatePath)) {
    throw "Missing REA wrapper template: $templatePath"
  }
  $toolMap = @{}
  foreach ($t in $Tools) { $toolMap[$t.id] = $t }
  $text = Get-GbkText -Path $templatePath
  foreach ($m in $cfg.env_map) {
    $tool = $toolMap[$m.tool]
    if ($tool -and $tool.status -eq 'installed' -and $tool.path) {
      $value = $tool.path
      $levels = if ($null -ne $m.levels) { [int]$m.levels } else { 0 }
      for ($i = 0; $i -lt $levels; $i++) { $value = Split-Path -Path $value -Parent }
      $text = $text.Replace('{{' + $m.env + '}}', $value)
    } else {
      $text = $text.Replace('set "' + $m.env + '={{' + $m.env + '}}"', 'REM set "' + $m.env + '="')
    }
  }
  $leftover = @([regex]::Matches($text, '\{\{[A-Z_]+\}\}') | ForEach-Object { $_.Value } | Sort-Object -Unique)
  if ($leftover.Count -gt 0) {
    throw "Unresolved REA wrapper placeholders: $($leftover -join ', ')"
  }
  # Enforce CRLF here instead of relying on the template's checkout line endings.
  $text = [regex]::Replace($text, '(?<!\r)\n', "`r`n")
  return New-GeneratedFile -Label 'REA wrapper' -Path $cfg.wrapper_path -Text $text -Encoding gbk -Backup:$cfg.backup_existing
}

function Get-IdaRegistrationPlan {
  param([array]$Tools)
  $cfg = if (Test-Path -LiteralPath $ReaCheckPath) {
    Get-Content -LiteralPath $ReaCheckPath -Raw -Encoding UTF8 | ConvertFrom-Json
  } else { $null }
  if ($cfg -and $cfg.generate -eq $false) { Write-Host 'IDA MCP registration: generation disabled in rea-env.json; skipped.'; return $null }
  if (-not (Test-Path -LiteralPath $IdaRegistrationTemplatePath)) {
    throw "Missing IDA MCP registration template: $IdaRegistrationTemplatePath"
  }
  $toolMap = @{}
  foreach ($t in $Tools) { $toolMap[$t.id] = $t }
  $server = $toolMap['ida-mcp']
  $ida = $toolMap['ida-pro']
  $registration = $toolMap['ida-mcp-registration']
  if (-not $server -or -not $ida -or -not $registration) {
    throw 'IDA MCP registration needs ida-mcp, ida-pro and ida-mcp-registration tool records.'
  }
  if ($server.status -ne 'installed' -or $ida.status -ne 'installed') {
    throw 'ida-mcp or ida-pro is not installed; refusing to publish an IDA MCP registration.'
  }
  $exeJson = $server.path.Replace('\', '\\')
  $idaDirJson = (Split-Path -Path $ida.path -Parent).Replace('\', '\\')
  $text = Get-Content -LiteralPath $IdaRegistrationTemplatePath -Raw -Encoding UTF8
  $text = $text.Replace('{{IDA_MCP_EXE}}', $exeJson).Replace('{{IDADIR}}', $idaDirJson)
  $leftover = @([regex]::Matches($text, '\{\{[A-Za-z_]+\}\}') | ForEach-Object { $_.Value } | Sort-Object -Unique)
  if ($leftover.Count -gt 0) {
    throw "Unresolved IDA MCP registration placeholders: $($leftover -join ', ')"
  }
  $parsed = $null
  try { $parsed = $text | ConvertFrom-Json }
  catch { throw "Generated IDA MCP registration is not valid JSON: $($_.Exception.Message)" }
  # 占位符换成路径后若模板结构被改坏，这里会静默写出一个「合法但无用」的注册文件，先自检。
  if ((Test-PathExactlyEqual $parsed.command $server.path) -eq $false) {
    throw "Generated IDA MCP registration command '$($parsed.command)' does not match $($server.path)."
  }
  if ((Test-PathExactlyEqual $parsed.env.IDADIR (Split-Path -Path $ida.path -Parent)) -eq $false) {
    throw "Generated IDA MCP registration IDADIR '$($parsed.env.IDADIR)' does not match $(Split-Path -Path $ida.path -Parent)."
  }
  return New-GeneratedFile -Label 'IDA MCP registration' -Path $registration.path -Text $text -Backup
}

function Test-IdaRegistration {
  param(
    [hashtable]$ToolMap,
    [hashtable]$Active,
    [System.Collections.Generic.List[object]]$Results
  )

  $registration = $ToolMap['ida-mcp-registration']
  if (-not $registration) {
    Add-ReaCheckResult 'ERROR' 'ida-registration' 'Inventory has no ida-mcp-registration record' $Results
    return
  }
  $path = if ($Active.ContainsKey('REA_IDA_MCP_CONFIG')) { $Active['REA_IDA_MCP_CONFIG'] } else { $registration.path }
  if (-not $path) {
    Add-ReaCheckResult 'ERROR' 'ida-registration' 'REA_IDA_MCP_CONFIG is empty' $Results
    return
  }
  if (-not (Test-Path -LiteralPath $path)) {
    Add-ReaCheckResult 'ERROR' 'ida-registration' "IDA MCP registration not found: $path" $Results
    return
  }

  $raw = Get-Content -LiteralPath $path -Raw -Encoding UTF8
  $leftover = @([regex]::Matches($raw, '\{\{[A-Za-z_]+\}\}') | ForEach-Object { $_.Value } | Sort-Object -Unique)
  if ($leftover.Count -gt 0) {
    Add-ReaCheckResult 'ERROR' 'ida-registration' "Unresolved placeholders: $($leftover -join ', ')" $Results
    return
  }
  $obj = $null
  try { $obj = $raw | ConvertFrom-Json }
  catch {
    Add-ReaCheckResult 'ERROR' 'ida-registration' "Not valid JSON: $($_.Exception.Message)" $Results
    return
  }

  $problems = @()
  $server = $ToolMap['ida-mcp']
  $ida = $ToolMap['ida-pro']

  $command = if ($obj.command) { [string]$obj.command } else { '' }
  if (-not $command) {
    $problems += 'command 缺失'
  } elseif (-not (Test-Path -LiteralPath $command)) {
    $problems += "command 指向不存在的路径：$command"
  }
  if ($server) {
    if (-not (Test-PathExactlyEqual $command $server.path)) {
      $problems += "command 应为 $($server.path)"
    }
  } else {
    Add-ReaCheckResult 'WARN' 'ida-registration' 'Inventory 缺少 ida-mcp 记录，未核对 command' $Results
  }

  $idaDir = if ($obj.env) { [string]$obj.env.IDADIR } else { '' }
  if ($ida) {
    $expected = Split-Path -Path $ida.path -Parent
    if (-not (Test-PathExactlyEqual $idaDir $expected)) {
      $problems += "IDADIR 应为 $expected"
    }
  } else {
    Add-ReaCheckResult 'WARN' 'ida-registration' 'Inventory 缺少 ida-pro 记录，未核对 IDADIR' $Results
  }

  if ($obj.protocol -ne 'hexrays') { $problems += "protocol 应为 hexrays（实际 $($obj.protocol)）" }
  if ($obj.mode -ne 'headless') { $problems += "mode 应为 headless（实际 $($obj.mode)）" }
  $argList = @($obj.args | ForEach-Object { [string]$_ })
  if (-not ($argList -contains 'stdio')) { $problems += 'args 缺少 stdio' }
  if (-not ($argList -contains '--agent=rea')) { $problems += 'args 缺少 --agent=rea' }
  if ($obj.env -and ([string]$obj.env.IDA_NEXUS_IDALIB_ONLY) -ne '1') {
    $problems += 'IDA_NEXUS_IDALIB_ONLY 应为 1（idalib 后端）'
  }

  if ($problems.Count -gt 0) {
    Add-ReaCheckResult 'ERROR' 'ida-registration' ("与生成规则不符：" + ($problems -join '；')) $Results
  } else {
    Add-ReaCheckResult 'OK' 'ida-registration' 'headless/hexrays；command 与 IDADIR 与清单一致' $Results
  }
}

function New-ToolRecord {
  param(
    [hashtable]$Spec,
    [System.Collections.Generic.List[object]]$ProbeProblems
  )

  # kind=config 的条目是「输出目标」而不是可执行文件：路径按配置保留，即使文件尚不存在，
  # 否则 refresh 生成注册文件时会拿到空路径。
  $exe = if ($Spec.kind -eq 'config' -and $Spec.exe) { $Spec.exe } else { Resolve-Exe -Explicit $Spec.exe -CommandName $Spec.command }
  $version = $Spec.static_version
  $probeStatus = if ($version) { 'static' } elseif (-not $exe -or -not $Spec.args) { 'none' } else { 'pending' }
  if (-not $version -and $exe -and $Spec.args) {
    $probe = Get-VersionProbe -Exe $exe -Argv $Spec.args
    $version = $probe.text
    $probeStatus = $probe.status
    # timeout / start-failed 属于异常，不能带着半截版本继续生成；交给上层中止 refresh。
    # 空 List 在 PowerShell 里是 falsy，必须显式判 $null。
    if ($null -ne $ProbeProblems -and $probe.status -in @('timeout', 'start-failed')) {
      $ProbeProblems.Add([pscustomobject]@{
        kind = 'probe'
        id   = $Spec.id
        target = $Spec.args -join ' '
        detail = "$($probe.status): $($probe.detail)"
      })
    }
  }

  $verifyParts = @()
  if ($Spec.command) { $verifyParts += $Spec.command } elseif ($exe) { $verifyParts += $exe }
  if ($Spec.args) { $verifyParts += $Spec.args }
  $verify = if ($verifyParts.Count) { $verifyParts -join ' ' } else { $null }
  $present = [bool]($exe -and (Test-Path -LiteralPath $exe))

  [pscustomobject][ordered]@{
    id           = $Spec.id
    name         = $Spec.name
    category     = $Spec.category
    kind         = if ($Spec.kind) { $Spec.kind } else { 'executable' }
    status       = if ($present) { 'installed' } else { 'missing' }
    version      = $version
    version_probe = $probeStatus
    command      = $Spec.command
    path         = $exe
    verify       = $verify
    source       = if ($Spec.source) { $Spec.source } else { 'unknown' }
    last_verified = if ($present) { $Today } else { $null }
    notes        = if ($Spec.notes) { $Spec.notes } else { $null }
    tags         = if ($Spec.tags) { $Spec.tags } else { @() }
  }
}

function Get-Specs {
  return @(
    @{ id='node'; name='Node.js'; category='runtime'; command='node'; exe='C:\Program Files\nodejs\node.exe'; args=@('--version'); source='official installer'; notes='v26.13.1. REA MCP wrapper uses this installation.'; tags=@('javascript','js','npm') },
    @{ id='npm'; name='npm'; category='package-manager'; command='npm'; exe='C:\Program Files\nodejs\npm.cmd'; args=@('--version'); source='official installer'; notes='12.2.3. Registry mirror: https://registry.npmmirror.com/ (user .npmrc).'; tags=@('javascript','registry') },
    @{ id='npx'; name='npx'; category='package-manager'; command='npx'; exe='C:\Program Files\nodejs\npx.cmd'; args=@('--version'); source='official installer'; notes='12.2.3. Use npx.cmd in Windows automation because the REA wrapper depends on .cmd launchers.'; tags=@('javascript','runner') },
    @{ id='pnpm'; name='pnpm'; category='package-manager'; command='pnpm'; exe='C:\Users\guyue\AppData\Roaming\npm\pnpm.cmd'; args=@('--version'); source='npm'; notes='12.30.1. Registry mirror: https://registry.npmmirror.com/.'; tags=@('javascript','registry') },
    @{ id='bun'; name='Bun'; category='runtime'; command='bun'; exe='C:\Users\guyue\AppData\Roaming\npm\bun.cmd'; args=@('--version'); source='npm'; notes='1.5.0. Runtime, package manager, bundler, and test runner.'; tags=@('javascript','typescript') },
    @{ id='go'; name='Go'; category='sdk'; command='go'; exe='C:\Program Files\Go\bin\go.exe'; args=@('version'); source='official installer'; notes='GOPROXY=https://goproxy.cn,direct. GOROOT=C:\Program Files\Go.'; tags=@('golang') },
    @{ id='dotnet'; name='.NET SDK'; category='sdk'; command='dotnet'; exe='C:\Program Files\dotnet\dotnet.exe'; args=@('--version'); source='official installer'; notes='SDK 11.0.100. Use this host for ILSpy/ilspycmd tooling.'; tags=@('csharp','dotnet') },
    @{ id='uv'; name='uv'; category='package-manager'; command='uv'; exe='C:\Users\guyue\AppData\Local\Microsoft\WinGet\Links\uv.exe'; args=@('--version'); source='winget'; notes='0.14.0 (user-upgraded). Python is uv-managed; no global python or pip on PATH.'; tags=@('python','uv') },
    @{ id='uvx'; name='uvx'; category='package-manager'; command='uvx'; exe='C:\Users\guyue\AppData\Local\Microsoft\WinGet\Links\uvx.exe'; args=@('--version'); source='winget'; notes='0.14.0 (user-upgraded). Use uvx <tool> for one-off Python tool CLIs.'; tags=@('python','uv') },
    @{ id='python-uv-managed'; name='Python (uv-managed CPython)'; category='runtime'; exe='C:\Users\guyue\.local\bin\python3.12.exe'; args=@('--version'); source='uv'; notes='CPython 3.12.16 (user-upgraded). Use the stable uv shim path so patch upgrades do not break probes. Run scripts with `uv run python file.py`; `python`/`pip` are not on PATH.'; tags=@('python','uv') },
    @{ id='frida'; name='Frida'; category='binary-analysis'; command='frida'; exe='C:\Users\guyue\.local\bin\frida.exe'; args=@('--version'); source='uv'; notes='frida.exe 17.27.6 from the uv tool frida-tools 14.13.2. Dynamic instrumentation CLI; update only via uv.'; tags=@('frida','dynamic','instrumentation','uv') },
    @{ id='rustc'; name='Rust compiler'; category='compiler'; command='rustc'; exe='C:\Users\guyue\.cargo\bin\rustc.exe'; args=@('--version'); source='rustup'; notes='rustc 1.99.1, stable-x86_64-pc-windows-msvc.'; tags=@('rust') },
    @{ id='cargo'; name='Cargo'; category='package-manager'; command='cargo'; exe='C:\Users\guyue\.cargo\bin\cargo.exe'; args=@('--version'); source='rustup'; notes='cargo 1.99.1.'; tags=@('rust') },
    @{ id='rustup'; name='rustup'; category='package-manager'; command='rustup'; exe='C:\Users\guyue\.cargo\bin\rustup.exe'; args=@('--version'); source='rustup'; notes='1.29.3; active/default toolchain stable-x86_64-pc-windows-msvc.'; tags=@('rust') },
    @{ id='php'; name='PHP'; category='runtime'; command='php'; exe=$null; args=@('--version'); source='winget'; notes='PHP 8.5.13 NTS installed via winget package PHP.PHP.NTS.8.5.'; tags=@('php') },
    @{ id='composer'; name='Composer'; category='package-manager'; command='composer'; exe=$null; args=@('--version'); source='official installer'; notes='PHP dependency manager.'; tags=@('php') },
    @{ id='git'; name='Git'; category='vcs'; command='git'; exe='C:\Program Files\Git\cmd\git.exe'; args=@('--version'); source='official installer'; notes='2.56.1.windows.1. Global proxy is http://192.168.31.50:7890; core.autocrlf=true; credentials use gh.exe.'; tags=@('vcs','github','proxy') },
    @{ id='git-lfs'; name='Git LFS'; category='vcs'; command='git'; exe='C:\Program Files\Git\cmd\git.exe'; args=@('lfs','version'); source='official installer'; notes='git-lfs 3.8.1.'; tags=@('vcs','lfs') },
    @{ id='git-bash'; name='Git Bash'; category='cli'; exe='C:\Program Files\Git\bin\bash.exe'; args=@('--version'); source='official installer'; notes='GNU bash 5.3.15(2)-release. Use this explicit path; `bash` on PATH resolves to C:\WINDOWS\system32\bash.exe.'; tags=@('shell','bash') },
    @{ id='gh'; name='GitHub CLI'; category='cli'; command='gh'; exe='C:\Program Files\GitHub CLI\gh.exe'; args=@('--version'); source='winget'; notes='gh 2.106.0. Configured as Git credential helper for github.com and gist.github.com.'; tags=@('github','cli') },
    @{ id='winget'; name='winget'; category='package-manager'; command='winget'; exe='C:\Users\guyue\AppData\Local\Microsoft\WindowsApps\winget.exe'; args=@('--version'); source='built-in'; notes='v1.29.380. Preferred install source.'; tags=@('windows','installer') },
    @{ id='choco'; name='Chocolatey'; category='package-manager'; command='choco'; exe=$null; args=@('--version'); source='installer'; notes='Second install preference. Not found on PATH at refresh time.'; tags=@('windows','installer') },
    @{ id='scoop'; name='Scoop'; category='package-manager'; command='scoop'; exe=$null; args=@('--version'); source='installer'; notes='Shim directory C:\Users\guyue\scoop\shims is on PATH; verify with `scoop --version`.'; tags=@('windows','installer') },
    @{ id='pwsh'; name='PowerShell 7'; category='cli'; command='pwsh'; exe=$null; args=@('--version'); source='winget'; notes='Preferred shell in OpenCode config. This toolchain is a pwsh script.'; tags=@('shell','powershell') },
    @{ id='opencode'; name='OpenCode'; category='cli'; command='opencode'; exe=$null; args=@('--version'); source='npm'; notes='REA is registered as a disabled-by-default MCP server.'; tags=@('agent','ai') },
    @{ id='cf'; name='Cloudflare CLI'; category='cli'; command='cf'; exe='C:\Users\guyue\AppData\Roaming\npm\cf.cmd'; args=@('--version'); source='npm'; notes='cf 1.4.0 global npm CLI for the Cloudflare API; already authenticated via cf auth login. Prefer cf unless the project has a Wrangler config.'; tags=@('cloudflare','cli','api') },
    @{ id='code'; name='VS Code'; category='editor'; command='code'; exe='C:\Users\guyue\AppData\Local\Programs\Microsoft VS Code\bin\code.cmd'; args=@('--version'); source='official installer'; notes='1.148.0. Also configured as global Git core.editor with --wait.'; tags=@('editor') },
    @{ id='visual-studio'; name='Visual Studio'; category='editor'; exe='C:\Program Files\Microsoft Visual Studio\18\Community\Common7\IDE\devenv.exe'; args=$null; source='official installer'; static_version='18.12.12412.261'; kind='executable'; notes='VS 18 Community at C:\Program Files\Microsoft Visual Studio\18\Community. Not on PATH; launch by absolute path.'; tags=@('visual-studio','ide','msvc') },
    @{ id='vswhere'; name='VS Where'; category='cli'; exe='C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe'; args=$null; source='Visual Studio installer'; static_version='3.1.7.39155'; kind='executable'; notes='Locate Visual Studio installations and workloads. Outside the VS install dir.'; tags=@('visual-studio','discovery') },
    @{ id='msbuild'; name='MSBuild'; category='build'; exe='C:\Program Files\Microsoft Visual Studio\18\Community\MSBuild\Current\Bin\MSBuild.exe'; args=$null; source='Visual Studio'; static_version='18.12.3.55912'; kind='executable'; notes='VS-bundled MSBuild. Use -version for runtime output; static_version comes from file version to avoid localized text.'; tags=@('visual-studio','build','dotnet') },
    @{ id='msvc-cl'; name='MSVC cl compiler'; category='compiler'; exe='C:\Program Files\Microsoft Visual Studio\18\Community\VC\Tools\MSVC\14.52.37025\bin\Hostx64\x64\cl.exe'; args=$null; source='Visual Studio'; static_version='19.52.37029.0'; kind='executable'; notes='MSVC 14.52.37025 x64 compiler. NOT on PATH; run vcvars64.bat first.'; tags=@('visual-studio','msvc','c','cpp') },
    @{ id='msvc-link'; name='MSVC linker'; category='build'; exe='C:\Program Files\Microsoft Visual Studio\18\Community\VC\Tools\MSVC\14.52.37025\bin\Hostx64\x64\link.exe'; args=$null; source='Visual Studio'; static_version='14.52.37029.0'; kind='executable'; notes='MSVC linker x64. Requires vcvars64.bat environment.'; tags=@('visual-studio','msvc','linker') },
    @{ id='msvc-lib'; name='MSVC librarian'; category='build'; exe='C:\Program Files\Microsoft Visual Studio\18\Community\VC\Tools\MSVC\14.52.37025\bin\Hostx64\x64\lib.exe'; args=$null; source='Visual Studio'; static_version='14.52.37029.0'; kind='executable'; notes='MSVC static library tool x64.'; tags=@('visual-studio','msvc','lib') },
    @{ id='msvc-dumpbin'; name='MSVC dumpbin'; category='binary-analysis'; exe='C:\Program Files\Microsoft Visual Studio\18\Community\VC\Tools\MSVC\14.52.37025\bin\Hostx64\x64\dumpbin.exe'; args=$null; source='Visual Studio'; static_version='14.52.37029.0'; kind='executable'; notes='Inspect COFF/PE binaries; not on PATH.'; tags=@('visual-studio','msvc','pe') },
    @{ id='msvc-env'; name='MSVC environment scripts'; category='script'; exe='C:\Program Files\Microsoft Visual Studio\18\Community\VC\Auxiliary\Build\vcvars64.bat'; args=$null; source='Visual Studio'; static_version=$null; kind='script'; notes='Call vcvars64.bat (or Common7\Tools\VsDevCmd.bat) before using cl/link/lib/dumpbin from a plain shell.'; tags=@('visual-studio','msvc','environment') },
    @{ id='vs-cmake'; name='VS-bundled CMake'; category='build'; exe='C:\Program Files\Microsoft Visual Studio\18\Community\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe'; args=@('--version'); source='Visual Studio'; notes='4.3.1-msvc1. Separate from standalone CMake 4.4.4 on PATH.'; tags=@('visual-studio','cmake','build') },
    @{ id='vs-ninja'; name='VS-bundled Ninja'; category='build'; exe='C:\Program Files\Microsoft Visual Studio\18\Community\Common7\IDE\CommonExtensions\Microsoft\CMake\Ninja\ninja.exe'; args=@('--version'); source='Visual Studio'; notes='1.13.2. Separate from standalone Ninja 1.12.1 on PATH.'; tags=@('visual-studio','ninja','build') },
    @{ id='curl'; name='curl'; category='network'; command='curl'; exe='C:\Windows\System32\curl.exe'; args=@('--version'); source='built-in'; notes='Windows built-in curl 8.22.0.'; tags=@('http','download') },
    @{ id='cmake'; name='CMake'; category='build'; command='cmake'; exe='C:\Program Files\CMake\bin\cmake.exe'; args=@('--version'); source='official installer'; notes='cmake 4.4.4.'; tags=@('build') },
    @{ id='ninja'; name='Ninja'; category='build'; command='ninja'; exe='C:\Program Files\CMake\bin\ninja.exe'; args=@('--version'); source='winget'; notes='ninja 1.12.1 from the winget Kitware.CMake package; old standalone Ninja was removed.'; tags=@('build') },
    @{ id='clang'; name='Clang'; category='compiler'; command='clang'; exe='C:\Program Files\LLVM\bin\clang.exe'; args=@('--version'); source='winget'; notes='clang 23.1.6 from winget LLVM.LLVM; old manual LLVM was removed.'; tags=@('c','cpp','compiler') },
    @{ id='objdump'; name='GNU objdump'; category='binary-analysis'; exe='C:\Users\guyue\code-tools\binary-analysis\binutils\2.47.20260726\mingw64\bin\objdump.exe'; args=@('--version'); source='official ZIP (WinLibs)'; notes='2.47.20260726. REA setting REA_OBJDUMP_COMMAND. No standard objdump on PATH; use this absolute path.'; tags=@('rea','binutils','disassembly') },
    @{ id='wabt'; name='WABT'; category='binary-analysis'; exe='C:\Users\guyue\code-tools\binary-analysis\wabt\1.0.42\bin\wasm-objdump.exe'; args=@('--version'); source='official ZIP (GitHub accelerated)'; notes='1.0.42, pinned by REA. REA setting REA_WABT_BIN_DIRECTORY points at the parent bin directory.'; tags=@('rea','wasm') },
    @{ id='rizin'; name='Rizin'; category='binary-analysis'; exe='C:\Program Files\Rizin\bin\rizin.exe'; args=@('-v'); source='installer'; notes='0.9.1. REA setting REA_RIZIN_COMMAND. Debug-session cleanup has Windows limitations; static command use is primary.'; tags=@('rea','disassembly','debug') },
    @{ id='yara-x'; name='YARA-X'; category='binary-analysis'; command='yr'; exe='C:\Users\guyue\AppData\Local\Microsoft\WinGet\Links\yr.exe'; args=@('--version'); source='winget'; notes='1.25.0 (VirusTotal.YARA-X) via winget; provides yr for REA 7.2.0 inspect_yara_matches (REA_YARA_COMMAND).'; tags=@('yara','yara-x','rea','winget') },
    @{ id='tshark'; name='TShark'; category='network'; exe='C:\Program Files\Wireshark\tshark.exe'; args=@('-v'); source='winget'; notes='Wireshark 5.0.1 (REA 7.2.0 supports 5.x). REA setting REA_TSHARK_COMMAND. Installed without Npcap: offline pcap parsing only.'; tags=@('rea','pcap','wireshark') },
    @{ id='capinfos'; name='capinfos'; category='network'; exe='C:\Program Files\Wireshark\capinfos.exe'; args=@('-v'); source='winget'; notes='Wireshark 5.0.1 (REA 7.2.0 supports 5.x). REA setting REA_CAPINFOS_COMMAND.'; tags=@('rea','pcap','wireshark') },
    @{ id='adb'; name='Android Debug Bridge'; category='binary-analysis'; exe='C:\Users\guyue\AppData\Local\Android\Sdk\platform-tools\adb.exe'; args=@('version'); source='Android SDK'; notes='REA setting REA_ADB_PATH. Only platform-tools\adb.exe is used by REA; NDK/build-tools/emulator/aapt2 are not required.'; tags=@('rea','android') },
    @{ id='android-sdk'; name='Android SDK root'; category='sdk'; exe='C:\Users\guyue\AppData\Local\Android\Sdk'; args=$null; source='Android Studio'; static_version='NDK 29/30; emulator 37.3.10.0; build-tools 19.1.0/35/36/36.1/37; platforms through android-37.2'; kind='install-dir'; notes='Full SDK at C:\Users\guyue\AppData\Local\Android\Sdk. REA only consumes platform-tools\adb.exe; the rest is for Android development.'; tags=@('android','sdk') },
    @{ id='android-studio'; name='Android Studio'; category='editor'; exe='C:\Users\guyue\AppData\Local\Programs\Android Studio\bin\studio64.exe'; args=$null; source='official installer'; static_version='AI-262.10968.63.2622.16975389'; kind='executable'; notes='Android Studio IDE. Bundles JBR 25.0.4 under ..\Android Studio\jbr.'; tags=@('android','ide') },
    @{ id='android-cli'; name='Android CLI'; category='cli'; exe='C:\Users\guyue\AppData\Local\Android\Sdk\cmdline-tools\latest\bin\android.exe'; args=@('--version'); source='Android SDK'; notes='1.1.16919734. Replaces deprecated sdkmanager; use `android sdk ...` for SDK package work.'; tags=@('android','cli','sdkmanager') },
    @{ id='sdkmanager'; name='Android SDK Manager (deprecated)'; category='cli'; exe='C:\Users\guyue\AppData\Local\Android\Sdk\cmdline-tools\latest\bin\sdkmanager.bat'; args=$null; source='Android SDK'; static_version='1.1.16919734'; kind='script'; notes='Deprecated by Google. Prefer android.exe / `android sdk ...`. Kept for compatibility.'; tags=@('android','cli','deprecated') },
    @{ id='avdmanager'; name='AVD Manager'; category='cli'; exe='C:\Users\guyue\AppData\Local\Android\Sdk\cmdline-tools\latest\bin\avdmanager.bat'; args=$null; source='Android SDK'; static_version=$null; kind='script'; notes='Create/manage Android Virtual Devices. Use together with emulator.exe.'; tags=@('android','emulator','avd') },
    @{ id='apkanalyzer'; name='apkanalyzer'; category='binary-analysis'; exe='C:\Users\guyue\AppData\Local\Android\Sdk\cmdline-tools\latest\bin\apkanalyzer.bat'; args=$null; source='Android SDK'; static_version=$null; kind='script'; notes='Inspect APK contents from the Android SDK command-line tools.'; tags=@('android','apk') },
    @{ id='android-cli-helpers'; name='Android CLI helper tools'; category='cli'; exe='C:\Users\guyue\AppData\Local\Android\Sdk\cmdline-tools\latest\bin'; args=$null; source='Android SDK'; static_version=$null; kind='install-dir'; notes='Also contains d8, r8, lint, profgen, resourceshrinker, retrace, and screenshot2.'; tags=@('android','cli') },
    @{ id='android-emulator'; name='Android Emulator'; category='cli'; exe='C:\Users\guyue\AppData\Local\Android\Sdk\emulator\emulator.exe'; args=@('-version'); source='Android SDK'; notes='Android emulator 37.3.10.0. System images installed for android-19, 31, 34, 35, 36.1.'; tags=@('android','emulator','avd') },
    @{ id='android-ndk-29'; name='Android NDK 29'; category='sdk'; exe='C:\Users\guyue\AppData\Local\Android\Sdk\ndk\29.0.14206865'; args=$null; source='Android SDK'; static_version='29.0.14206865'; kind='install-dir'; notes='NDK toolchain. PATH currently exposes NDK 30, not this one.'; tags=@('android','ndk','cpp') },
    @{ id='android-ndk-30'; name='Android NDK 30 (active on PATH)'; category='sdk'; exe='C:\Users\guyue\AppData\Local\Android\Sdk\ndk\30.0.16248370'; args=$null; source='Android SDK'; static_version='30.0.16248370'; kind='install-dir'; notes='NDK and LLVM toolchain directories are on the user PATH.'; tags=@('android','ndk','cpp') },
    @{ id='android-build-tools'; name='Android build-tools'; category='sdk'; exe='C:\Users\guyue\AppData\Local\Android\Sdk\build-tools\37.0.0'; args=$null; source='Android SDK'; static_version='19.1.0, 35.0.0, 36.0.0, 36.1.0, 37.0.0'; kind='install-dir'; notes='Contains aapt2, apksigner, dx, d8, r8, zipalign. User PATH currently exposes build-tools 37.0.0.'; tags=@('android','build-tools') },
    @{ id='android-platforms'; name='Android platform SDKs'; category='sdk'; exe='C:\Users\guyue\AppData\Local\Android\Sdk\platforms'; args=$null; source='Android SDK'; static_version='android-19, 30, 33, 34, 35, 36, 36.1, 37.0, 37.1, 37.2'; kind='install-dir'; notes='Installed android.jar platforms.'; tags=@('android','platform') },
    @{ id='android-system-images'; name='Android system images'; category='sdk'; exe='C:\Users\guyue\AppData\Local\Android\Sdk\system-images'; args=$null; source='Android SDK'; static_version='android-19, 31, 34, 35, 36.1'; kind='install-dir'; notes='AVD system images; use avdmanager and emulator.exe.'; tags=@('android','emulator','avd') },
    @{ id='android-sdk-cmake'; name='Android SDK CMake'; category='build'; exe='C:\Users\guyue\AppData\Local\Android\Sdk\cmake\4.1.2\bin\cmake.exe'; args=@('--version'); source='Android SDK'; notes='SDK-bundled CMake 4.1.2 for NDK builds.'; tags=@('android','cmake','ndk') },
    @{ id='fastboot'; name='fastboot'; category='binary-analysis'; exe='C:\Users\guyue\AppData\Local\Android\Sdk\platform-tools\fastboot.exe'; args=@('--version'); source='Android SDK'; notes='platform-tools fastboot for bootloader/firmware operations.'; tags=@('android','fastboot') },
    @{ id='apktool-3'; name='Apktool 3.0.3 (active)'; category='binary-analysis'; exe='C:\Users\guyue\code-tools\android-apk\apktool\3.0.3\apktool.bat'; args=@('--version'); source='official JAR'; static_version='3.0.3'; notes='Active REA setting REA_APKTOOL_COMMAND. Pinned static_version: the .bat ends with `pause`, so probing it hangs even though it prints 3.0.3.'; tags=@('rea','android','apk') },
    @{ id='apktool-2'; name='Apktool 2.9.3 (retained)'; category='binary-analysis'; exe='C:\Users\guyue\code-tools\android-apk\apktool\2.9.3\apktool.bat'; args=@('--version'); source='official JAR'; static_version='2.9.3'; notes='Old version retained for compatibility; not the active REA command. Pinned static_version for the same `pause` reason.'; tags=@('android','apk') },
    @{ id='jadx-headless-mcp'; name='JADX Headless MCP'; category='binary-analysis'; exe='C:\Users\guyue\code-tools\android-apk\jadx-headless-mcp\jadx-headless-mcp-0.8.0-all.jar'; args=$null; source='official JAR'; static_version='0.8.0'; kind='jar'; notes='0.8.0, audited release pinned by REA 7.2.0 (SHA-256 4b9a01c23845c123c217840182d2b5f2c26a7ca20dec3d08810b310fc80a2372). 0.7.1 retained for rollback. REA setting REA_JADX_MCP_JAR. Java 25 is compatible.'; tags=@('rea','android','jar') },
    @{ id='ilspycmd'; name='ilspycmd'; category='binary-analysis'; exe='C:\Users\guyue\code-tools\dotnet-decompilers\ilspycmd\11.2.0.10050\.store\ilspycmd\11.2.0.10050\ilspycmd.win-x64\11.2.0.10050\tools\any\win-x64\ilspycmd.exe'; args=@('--version'); source='dotnet tool'; notes='11.2.0.10050. REA setting REA_ILSPY_CMD_PATH.'; tags=@('rea','dotnet','decompiler') },
    @{ id='kuna'; name='Kuna'; category='binary-analysis'; exe='C:\Users\guyue\code-tools\binary-analysis\kuna\1.1003\kuna-v1.1003-windows-x86_64\kuna.exe'; args=@('--version'); source='official ZIP (GitHub accelerated)'; notes='1.1003. REA setting REA_KUNA_COMMAND. REA 7.2.0 verifies 1.1000 and reports unsupported_host on Windows; both warnings are expected (user chose to keep 1.1003).'; tags=@('rea','kuna','java') },
    @{ id='java-jdk25'; name='Java JDK 25 (winget, REA active)'; category='runtime'; exe='C:\Program Files\Microsoft\jdk-25.0.5.103-hotspot\bin\java.exe'; args=@('-version'); source='winget/Microsoft'; notes='25.0.5.1 LTS (winget 25.0.5.103). rea-mcp.cmd overrides process JAVA_HOME to this winget install; Ghidra 12.2 requires Java 25 and JADX accepts Java 17+. When winget bumps the patch folder, update this path AND rea-mcp.cmd together, then refresh.'; tags=@('java','jdk','rea') },
    @{ id='java-jdk21'; name='Java JDK 21'; category='runtime'; exe='C:\Program Files\Java\latest\jdk-21\bin\java.exe'; args=@('-version'); source='official installer'; notes='21.0.13.0.2 LTS. Uses the non-versioned latest\jdk-21 junction.'; tags=@('java','jdk') },
    @{ id='java-jdk17'; name='Java JDK 17 (process JAVA_HOME)'; category='runtime'; exe='C:\Program Files\Java\jdk-17\bin\java.exe'; args=@('-version'); source='official installer'; notes='17.0.12 LTS. This is the process JAVA_HOME; REA wrapper overrides it to JDK 25.'; tags=@('java','jdk','JAVA_HOME') },
    @{ id='java-jre8-x64'; name='Java 8 JRE x64'; category='runtime'; exe='C:\Program Files\Java\latest\jre-1.8\bin\java.exe'; args=@('-version'); source='chocolatey (UniGetUI)'; notes='1.8.0_513 64-bit runtime only. Uses the non-versioned latest\jre-1.8 junction. JDK 8 was removed in 2026-11; no Java 8 javac remains.'; tags=@('java','jre','legacy') },
    @{ id='java-jre8-x86'; name='Java 8 JRE x86'; category='runtime'; exe='C:\Program Files (x86)\Java\latest\jre-1.8\bin\java.exe'; args=@('-version'); source='chocolatey (UniGetUI)'; notes='1.8.0_513 32-bit runtime only, installed by choco jre8 together with x64. Uses the non-versioned latest\jre-1.8 junction.'; tags=@('java','jre','legacy') },
    @{ id='java8path'; name='Oracle Java 8 runtime alias'; category='runtime'; exe='C:\Program Files (x86)\Common Files\Oracle\Java\java8path\java.exe'; args=@('-version'); source='Oracle JRE 8'; notes='1.8.0_513 runtime alias installed with JRE 8; stable non-versioned path for bare Java 8 execution.'; tags=@('java','jre','legacy') },
    @{ id='java-zulu11-jre'; name='Zulu Java 11 JRE'; category='runtime'; exe='C:\Program Files\Zulu\zulu-11-jre\bin\java.exe'; args=@('-version'); source='Azul Zulu'; notes='11.0.33.1 LTS runtime only.'; tags=@('java','jre','zulu') },
    @{ id='java-studio-jbr'; name='Android Studio bundled JBR'; category='runtime'; exe='C:\Users\guyue\AppData\Local\Programs\Android Studio\jbr\bin\java.exe'; args=@('-version'); source='Android Studio'; notes='25.0.4 JBR bundled with Android Studio. Intended for the IDE, not a general JAVA_HOME.'; tags=@('java','jbr','android') },
    @{ id='ghidra'; name='Ghidra'; category='binary-analysis'; exe='C:\Users\guyue\code-tools\binary-analysis\ghidra\12.2.0\support\analyzeHeadless.bat'; args=$null; source='official ZIP'; static_version='12.2.0'; kind='install-dir'; notes='REA setting GHIDRA_INSTALL_DIR. Requires Java 25; old 12.1.4 install retained.'; tags=@('rea','ghidra') },
    @{ id='ida-pro'; name='IDA Professional'; category='binary-analysis'; exe='C:\Program Files\IDA Professional 9.4\ida.exe'; args=$null; source='license/installer'; static_version='9.4'; kind='install-dir'; notes='REA setting IDADIR points to C:\Program Files\IDA Professional 9.4.'; tags=@('rea','ida') },
    @{ id='ida-mcp-registration'; name='IDA MCP registration'; category='mcp'; exe='C:\Users\guyue\.local\share\rea\ida-mcp.json'; args=$null; source='generated'; static_version=$null; kind='config'; notes='REA_IDA_MCP_CONFIG. Generated by `refresh` from ida-mcp-registration-template.json using ida-mcp and ida-pro paths; do not hand-edit. Official Hex-Rays IDA MCP via protocol=hexrays (headless stdio, idalib backend).'; tags=@('rea','ida','config','generated') },
    @{ id='ida-mcp'; name='Official Hex-Rays IDA MCP'; category='mcp'; command='ida-mcp'; exe='C:\Users\guyue\.local\bin\ida-mcp.exe'; args=$null; source='uv'; static_version='20261222.0.1'; kind='executable'; notes='HexRaysSA/ida-mcp installed via uv tool (ida-nexus 0.15.0); GUI plugin installed by uvx ida-hcli. Active REA IDA provider via protocol=hexrays (headless stdio, idalib backend). Upgraded from 20261207.0.1; MCP tool catalog still exposes open_database/list_databases/close_database/execute_python required by REA 7.2.0. Previously verified on a Windows PE: analyze/list-procedures/function/decompile/instructions/search/xrefs.'; tags=@('ida','mcp','hexrays','uv') },
    @{ id='chrome'; name='Google Chrome'; category='network'; exe='C:\Program Files\Google\Chrome\Application\chrome.exe'; args=$null; source='official installer'; static_version=$null; kind='executable'; notes='REA setting REA_BROWSER_EXECUTABLE.'; tags=@('rea','browser') },
    @{ id='rea-mcp'; name='REA MCP wrapper'; category='mcp'; exe='C:\Users\guyue\.local\bin\rea-mcp.cmd'; args=$null; source='manual'; static_version='7.2.0 via npx rea-agents@latest'; kind='script'; notes='Single source of truth for REA env paths. Disabled by default in clients; connect/disconnect via OpenCode API only.'; tags=@('rea','mcp','wrapper') },
    @{ id='rea-skill'; name='REA skill'; category='mcp'; exe='C:\Users\guyue\.agents\skills\reverse-engineer-anything\SKILL.md'; args=$null; source='rea-agents'; static_version='v64 / 288 tools'; kind='skill'; notes='Shared skill at C:\Users\guyue\.agents\skills; OpenCode reads it automatically. Check with `npx.cmd -y rea-agents@latest doctor --skill --json`. Update with `npx.cmd -y rea-agents@latest setup --skill-client shared --skill` only; never use --client.'; tags=@('rea','skill') },
    @{ id='cloudflare-skills'; name='Cloudflare Skills'; category='mcp'; exe='C:\Users\guyue\.agents\skills'; args=$null; source='npx'; static_version='24 skills (cloudflare/skills)'; kind='install-dir'; notes='Installed globally into the shared .agents\skills directory with `npx.cmd -y skills add https://github.com/cloudflare/skills -g -a codex -s ''*'' -y`. Do not use --all or -a opencode (would write agent-private dirs). Update with `npx.cmd -y skills update -g`.'; tags=@('cloudflare','skill') },
    @{ id='cloudflare-mcp'; name='Cloudflare API MCP (remote)'; category='mcp'; exe='C:\Users\guyue\.config\opencode\opencode.jsonc'; args=$null; source='manual'; static_version=$null; kind='config'; notes='OpenCode remote MCP registration https://mcp.cloudflare.com/mcp (enabled). Requires OAuth on first use: `opencode mcp auth cloudflare`; cf auth login only authenticates the CLI.'; tags=@('cloudflare','mcp','remote') },
    @{ id='reqable-mcp'; name='Reqable MCP'; category='mcp'; exe='C:\Program Files\Reqable\mcp-server.exe'; args=$null; source='official installer'; static_version=$null; kind='executable'; notes='Disabled by default. Used for live traffic capture; TShark here is offline pcap only.'; tags=@('reqable','mcp','proxy') }
  )
}

function ConvertTo-CellText {
  param($Value)
  if ($null -eq $Value) { return '' }
  $text = $Value.ToString() -replace '\|', '\|'
  return (($text -replace '\s+', ' ').Trim())
}

function ConvertTo-Markdown {
  param([object]$Inventory)

  $sb = [System.Text.StringBuilder]::new()
  [void]$sb.AppendLine('# Local toolchain inventory')
  [void]$sb.AppendLine()
  [void]$sb.AppendLine("Generated: $($Inventory.generated_at)")
  [void]$sb.AppendLine("Source of truth: ``$ManifestPath``")
  [void]$sb.AppendLine()
  [void]$sb.AppendLine('## How agents should use this')
  [void]$sb.AppendLine()
  foreach ($line in $Inventory.usage) { [void]$sb.AppendLine("- $line") }
  [void]$sb.AppendLine()
  [void]$sb.AppendLine('## Conventions')
  [void]$sb.AppendLine()
  [void]$sb.AppendLine('| Key | Value |')
  [void]$sb.AppendLine('| --- | --- |')
  $inv = $Inventory.conventions
  foreach ($prop in $inv.PSObject.Properties) {
    $v = $prop.Value
    if ($v -is [array]) { $v = $v -join '; ' }
    [void]$sb.AppendLine("| $($prop.Name) | $(ConvertTo-CellText $v) |")
  }
  [void]$sb.AppendLine()
  [void]$sb.AppendLine('## Configuration facts')
  [void]$sb.AppendLine()
  [void]$sb.AppendLine('| ID | Title | Value | Usage |')
  [void]$sb.AppendLine('| --- | --- | --- | --- |')
  foreach ($fact in $Inventory.config_facts) {
    [void]$sb.AppendLine("| $($fact.id) | $(ConvertTo-CellText $fact.title) | $(ConvertTo-CellText $fact.value) | $(ConvertTo-CellText $fact.usage) |")
  }
  [void]$sb.AppendLine()
  [void]$sb.AppendLine('## Update channels (authoritative; never change install method)')
  [void]$sb.AppendLine()
  [void]$sb.AppendLine('| ID | Channel | Package | Check | Upgrade command / note |')
  [void]$sb.AppendLine('| --- | --- | --- | --- | --- |')
  foreach ($tool in ($Inventory.tools | Sort-Object id)) {
    $detail = if ($tool.update_command) { $tool.update_command } else { $tool.update_note }
    [void]$sb.AppendLine("| $($tool.id) | $(ConvertTo-CellText $tool.update_channel) | $(ConvertTo-CellText $tool.update_package) | $(ConvertTo-CellText $tool.update_check) | $(ConvertTo-CellText $detail) |")
  }
  [void]$sb.AppendLine()
  [void]$sb.AppendLine('## Tools by category')
  [void]$sb.AppendLine()
  foreach ($group in ($Inventory.tools | Group-Object category | Sort-Object Name)) {
    [void]$sb.AppendLine("### $($group.Name)")
    [void]$sb.AppendLine()
    [void]$sb.AppendLine('| ID | Name | Version | Status | Path / command | Notes |')
    [void]$sb.AppendLine('| --- | --- | --- | --- | --- | --- |')
    foreach ($tool in ($group.Group | Sort-Object id)) {
      $target = if ($tool.path) { $tool.path } elseif ($tool.command) { $tool.command } else { '' }
      [void]$sb.AppendLine("| $($tool.id) | $(ConvertTo-CellText $tool.name) | $(ConvertTo-CellText $tool.version) | $($tool.status) | ``$(ConvertTo-CellText $target)`` | $(ConvertTo-CellText $tool.notes) |")
    }
    [void]$sb.AppendLine()
  }
  return $sb.ToString()
}

function Build-InventoryBundle {
  # 第一阶段：只做检测和内容拼装，不写任何文件。任何异常都向上抛，由调用方决定不写盘。
  # preflight 类问题（路径/模板缺失）在 refresh -Force 下可忽略；fatal 类（探测超时、启动失败）永远阻断。
  $preflight = [System.Collections.Generic.List[object]]::new()
  $fatal = [System.Collections.Generic.List[object]]::new()
  foreach ($p in @(Invoke-Preflight)) { $preflight.Add($p) }

  if (-not (Test-Path -LiteralPath $OverridesPath)) {
    throw "Missing overrides file: $OverridesPath"
  }
  $overrides = Get-Content -LiteralPath $OverridesPath -Raw -Encoding UTF8 | ConvertFrom-Json
  $channels = if (Test-Path -LiteralPath $ChannelsPath) {
    Get-Content -LiteralPath $ChannelsPath -Raw -Encoding UTF8 | ConvertFrom-Json
  } else { $null }
  $probeProblems = [System.Collections.Generic.List[object]]::new()
  $tools = @(Get-Specs | ForEach-Object { New-ToolRecord $_ -ProbeProblems $probeProblems })
  foreach ($p in $probeProblems) { $fatal.Add($p) }
  if ($channels) {
    foreach ($t in $tools) {
      $entry = $channels.tools.PSObject.Properties[$t.id]
      if ($entry) {
        $t | Add-Member -NotePropertyName 'update_channel' -NotePropertyValue $entry.Value.channel -Force
        $t | Add-Member -NotePropertyName 'update_package' -NotePropertyValue $entry.Value.package -Force
        $t | Add-Member -NotePropertyName 'update_check' -NotePropertyValue $entry.Value.check -Force
        $t | Add-Member -NotePropertyName 'update_command' -NotePropertyValue $entry.Value.upgrade -Force
        $t | Add-Member -NotePropertyName 'update_note' -NotePropertyValue $entry.Value.note -Force
      } else {
        $t | Add-Member -NotePropertyName 'update_channel' -NotePropertyValue 'unrecorded' -Force
      }
    }
  }

  $categories = [ordered]@{}
  foreach ($t in $tools) {
    if (-not $categories.Contains($t.category)) { $categories[$t.category] = 0 }
    $categories[$t.category]++
  }

  $inventory = [ordered]@{
    schema_version = 1
    generated_at   = (Get-Date).ToString('o')
    host           = [ordered]@{
      os             = 'windows'
      shell          = 'pwsh'
      tool_root      = $overrides.conventions.tool_root
      scope          = $overrides.scope
      last_verified  = $Today
    }
    usage = @(
      'Read inventory.json in this skill directory before claiming a tool is missing or starting a full filesystem scan.',
      'Use the generated local-toolchain skill as the agent-facing entry point. If an agent does not support skills, give it the SKILL.md path directly.',
      'AI queries use query.ps1 in this skill directory only; the source directory is not needed.',
      'Query with: pwsh.exe -NoProfile -File "' + $QueryPath + '" find <query>',
      'Show configuration with: pwsh.exe -NoProfile -File "' + $QueryPath + '" config',
      'Check core tools with: pwsh.exe -NoProfile -File "' + $QueryPath + '" doctor',
      'Update channels are authoritative in update_channels / each tool''s update_* fields. Never update a tool through a different channel or change its install method.',
      'This manifest is generated; do not hand-edit it. Regeneration is a maintainer task.'
    )
    conventions = $overrides.conventions
    config_facts = $overrides.config_facts
    update_channels = $channels
    tools = @($tools)
    summary = [ordered]@{
      total      = $tools.Count
      installed  = @($tools | Where-Object status -eq 'installed').Count
      missing    = @($tools | Where-Object status -eq 'missing').Count
      categories = $categories
    }
  }

  if (-not (Test-Path -LiteralPath $TemplatePath)) {
    throw "Missing skill template: $TemplatePath"
  }
  if (-not (Test-Path -LiteralPath $QueryTemplatePath)) {
    throw "Missing query template: $QueryTemplatePath"
  }

  # 第二阶段：所有待写内容先在内存里拼好并自检，任何一处不合格都在写盘前抛错。
  $files = [System.Collections.Generic.List[object]]::new()
  $files.Add((New-GeneratedFile -Label 'inventory' -Path $ManifestPath -Text (($inventory | ConvertTo-Json -Depth 14) + "`n")))
  $files.Add((New-GeneratedFile -Label 'inventory markdown' -Path $MarkdownPath -Text (ConvertTo-Markdown $inventory)))
  $files.Add((New-GeneratedFile -Label 'query' -Path $QueryPath -Text (Get-Content -LiteralPath $QueryTemplatePath -Raw -Encoding UTF8)))

  $skillText = (Get-Content -LiteralPath $TemplatePath -Raw -Encoding UTF8).
    Replace('{{MANIFEST_PATH}}', $ManifestPath).
    Replace('{{MARKDOWN_PATH}}', $MarkdownPath).
    Replace('{{QUERY_PATH}}', $QueryPath).
    Replace('{{SOURCE_DIR}}', $ScriptRoot).
    Replace('{{RUN_HINT}}', $RunHint)
  $leftover = @([regex]::Matches($skillText, '\{\{[A-Za-z_]+\}\}') | ForEach-Object { $_.Value } | Sort-Object -Unique)
  if ($leftover.Count -gt 0) {
    throw "Unresolved skill template placeholders: $($leftover -join ', ')"
  }
  $files.Add((New-GeneratedFile -Label 'SKILL.md' -Path $SkillPath -Text $skillText))

  $wrapperPlan = Get-ReaWrapperPlan -Tools $tools
  if ($wrapperPlan) { $files.Add($wrapperPlan) }
  $registrationPlan = Get-IdaRegistrationPlan -Tools $tools
  if ($registrationPlan) { $files.Add($registrationPlan) }

  return [pscustomobject]@{
    preflight = $preflight.ToArray()
    fatal     = $fatal.ToArray()
    files     = $files.ToArray()
    inventory = $inventory
  }
}

function Write-InventoryBundle {
  param([pscustomobject]$Bundle)
  # 所有内容都已通过校验，这里再统一落盘：先全部写临时文件，最后一次性改名，
  # 避免中途某个文件写失败时新旧产物混在一起。
  $staged = [System.Collections.Generic.List[object]]::new()
  try {
    foreach ($file in $Bundle.files) {
      if ($file.backup -and (Test-Path -LiteralPath $file.path)) {
        Copy-Item -LiteralPath $file.path -Destination "$($file.path).bak" -Force
      }
      $bytes = if ($file.encoding -eq 'gbk') {
        (Get-GbkEncoding).GetBytes($file.text)
      } else {
        ([System.Text.UTF8Encoding]::new($false)).GetBytes($file.text)
      }
      $tmp = '{0}.tmp-{1}' -f $file.path, $PID
      [System.IO.File]::WriteAllBytes($tmp, $bytes)
      $staged.Add([pscustomobject]@{ tmp = $tmp; path = $file.path })
    }
    foreach ($s in $staged) {
      Move-Item -LiteralPath $s.tmp -Destination $s.path -Force
      Write-Host "Refreshed: $($s.path)"
    }
  } catch {
    foreach ($s in $staged) { Remove-Item -LiteralPath $s.tmp -Force -ErrorAction SilentlyContinue }
    throw "Writing generated files failed; staged temp files were removed. $($_.Exception.Message)"
  }
  Write-Host ("Tools: {0} installed, {1} missing, {2} total" -f $Bundle.inventory.summary.installed, $Bundle.inventory.summary.missing, $Bundle.inventory.summary.total)
}

function Refresh-Inventory {
  # 自动刷新（list/find/config/md 缺清单时触发）：任何问题都不覆盖既有输出。
  try {
    $bundle = Build-InventoryBundle
  } catch {
    Write-Host "Refresh aborted; nothing was written. $($_.Exception.Message)"
    return $false
  }
  if ($bundle.preflight.Count -gt 0 -or $bundle.fatal.Count -gt 0) {
    Write-Host ("Refresh aborted; nothing was written. " + (Format-ProblemList @($bundle.preflight) @($bundle.fatal)))
    return $false
  }
  Write-InventoryBundle -Bundle $bundle
  return $true
}

function Format-ProblemList {
  param([array]$Preflight, [array]$Fatal)
  $parts = @()
  foreach ($p in $Preflight) { $parts += ("preflight {0}: {1}" -f $p.id, $p.target) }
  foreach ($p in $Fatal) { $parts += ("{0} {1}: {2}" -f $p.kind, $p.id, $p.detail) }
  return ($parts -join '; ')
}

function Get-Inventory {
  if (-not (Test-Path -LiteralPath $ManifestPath)) {
    if (-not (Refresh-Inventory)) { exit 2 }
  }
  return (Get-Content -LiteralPath $ManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json)
}

function Show-ToolTable {
  param([array]$Tools)
  if (-not $Tools -or $Tools.Count -eq 0) {
    Write-Host 'No matching tools.'
    return
  }
  $Tools | Sort-Object category, id | Select-Object id, name, category, version, status, path | Format-Table -AutoSize -Wrap
}

function Add-ReaCheckResult {
  param(
    [string]$Level,
    [string]$Check,
    [string]$Message,
    [System.Collections.Generic.List[object]]$Results
  )
  $Results.Add([pscustomobject][ordered]@{ level = $Level; check = $Check; message = $Message })
}

function Test-PathAtLeastEqual {
  param([string]$Base, [string]$Target)
  if (-not $Base -or -not $Target) { return $false }
  $b = $Base.TrimEnd([char[]]@('\', '/')).Replace('/', '\').ToLowerInvariant()
  $t = $Target.TrimEnd([char[]]@('\', '/')).Replace('/', '\').ToLowerInvariant()
  return ($t -eq $b -or $t.StartsWith($b + '\'))
}

function Test-PathExactlyEqual {
  param([string]$Left, [string]$Right)
  if (-not $Left -or -not $Right) { return $false }
  $l = $Left.TrimEnd([char[]]@('\', '/')).Replace('/', '\').ToLowerInvariant()
  $r = $Right.TrimEnd([char[]]@('\', '/')).Replace('/', '\').ToLowerInvariant()
  return ($l -eq $r)
}

function Find-ToolByPath {
  param([array]$Tools, [string]$Value)
  foreach ($t in $Tools) {
    if ($t.path -and (Test-PathAtLeastEqual $Value $t.path)) { return $t }
  }
  return $null
}

function Complete-ReaCheck {
  param(
    [System.Collections.Generic.List[object]]$Results,
    [switch]$Json
  )
  if ($Json) {
    $Results | ConvertTo-Json -Depth 6
  } else {
    foreach ($r in $Results) {
      Write-Host ("{0,-5} {1,-22} {2}" -f $r.level, $r.check, $r.message)
    }
    Write-Host ''
    $errors = @($Results | Where-Object level -eq 'ERROR').Count
    $warnings = @($Results | Where-Object level -eq 'WARN').Count
    $oks = @($Results | Where-Object level -eq 'OK').Count
    Write-Host ("REA check: {0} error(s), {1} warning(s), {2} OK" -f $errors, $warnings, $oks)
  }
  $problems = @($Results | Where-Object { $_.level -in @('ERROR', 'WARN') }).Count
  exit $(if ($problems -gt 0) { 1 } else { 0 })
}

function Invoke-ReaCheck {
  param(
    [switch]$Json,
    [string]$WrapperPath = ''
  )

  if (-not (Test-Path -LiteralPath $ReaCheckPath)) {
    throw "Missing REA check config: $ReaCheckPath"
  }
  $cfg = Get-Content -LiteralPath $ReaCheckPath -Raw -Encoding UTF8 | ConvertFrom-Json
  $wrapper = if ($WrapperPath) { $WrapperPath } else { $cfg.wrapper_path }
  $results = [System.Collections.Generic.List[object]]::new()

  $inventory = Get-Inventory
  $toolMap = @{}
  foreach ($t in $inventory.tools) { $toolMap[$t.id] = $t }

  if (-not (Test-Path -LiteralPath $wrapper)) {
    Add-ReaCheckResult 'ERROR' 'wrapper' "Wrapper not found: $wrapper" $results
    Complete-ReaCheck -Results $results -Json:$Json
  }

  $bytes = [System.IO.File]::ReadAllBytes($wrapper)
  if ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF) {
    Add-ReaCheckResult 'ERROR' 'encoding' 'Wrapper has a UTF-8 BOM; expected CP936/GBK with no BOM' $results
  } else {
    Add-ReaCheckResult 'OK' 'encoding' 'No BOM (CP936/GBK expected)' $results
  }

  try {
    $encoding = [System.Text.Encoding]::GetEncoding(936)
  } catch {
    [void][System.Text.Encoding]::RegisterProvider([System.Text.CodePagesEncodingProvider]::Instance)
    $encoding = [System.Text.Encoding]::GetEncoding(936)
  }
  $text = $encoding.GetString($bytes)
  $lines = $text -split "`r?`n"

  $bareLf = [regex]::Matches($text, "(?<!`r)`n").Count
  if ($bareLf -gt 0) {
    Add-ReaCheckResult 'WARN' 'line-endings' "Found $bareLf bare LF line ending(s); expected CRLF" $results
  } else {
    Add-ReaCheckResult 'OK' 'line-endings' 'CRLF' $results
  }

  $launchOk = @($lines | Where-Object { $_ -notmatch '^\s*REM' -and $_.Contains($cfg.expected_launch) }).Count -gt 0
  if ($launchOk) {
    Add-ReaCheckResult 'OK' 'launch' 'npx.cmd -y rea-agents@latest mcp' $results
  } else {
    Add-ReaCheckResult 'ERROR' 'launch' "Expected launch command not found: $($cfg.expected_launch)" $results
  }

  $active = @{}
  $commented = @{}
  foreach ($line in $lines) {
    if ($line -match '^\s*REM\s+set\s+"([A-Za-z_][A-Za-z0-9_]*)=(.*?)"') {
      $commented[$Matches[1]] = $Matches[2]
    } elseif ($line -match '^\s*set\s+"([A-Za-z_][A-Za-z0-9_]*)=(.*?)"') {
      $active[$Matches[1]] = $Matches[2]
    }
  }

  foreach ($m in $cfg.env_map) {
    $name = $m.env
    $tool = $toolMap[$m.tool]
    if (-not $tool) {
      Add-ReaCheckResult 'ERROR' $name "Mapping references unknown tool id '$($m.tool)'" $results
      continue
    }

    $activeValue = if ($active.ContainsKey($name)) { $active[$name] } else { $null }
    $commentValue = if ($commented.ContainsKey($name)) { $commented[$name] } else { $null }

    if ($null -ne $activeValue) {
      if ($tool.status -ne 'installed') {
        Add-ReaCheckResult 'ERROR' $name "$($m.tool) is not installed in the inventory" $results
        continue
      }
      if (-not (Test-Path -LiteralPath $activeValue)) {
        Add-ReaCheckResult 'ERROR' $name "Path does not exist: $activeValue" $results
        continue
      }
      $matched = if ($m.kind -eq 'ancestor') {
        Test-PathAtLeastEqual $activeValue $tool.path
      } else {
        Test-PathExactlyEqual $activeValue $tool.path
      }
      if ($matched) {
        $versionText = if ($tool.version) { $tool.version } else { $tool.path }
        Add-ReaCheckResult 'OK' $name "$($m.tool) -> $versionText" $results
      } else {
        $candidate = Find-ToolByPath $inventory.tools $activeValue
        $detail = if ($candidate -and $candidate.id -ne $m.tool) {
          "；该路径更接近 $($candidate.id) ($($candidate.version))"
        } else { '' }
        Add-ReaCheckResult 'ERROR' $name "Points to '$activeValue' but $($m.tool) is at '$($tool.path)'$detail" $results
      }
    } elseif ($null -ne $commentValue) {
      if ($tool.status -eq 'installed') {
        Add-ReaCheckResult 'WARN' $name "$($m.tool) is installed but still a REM placeholder ($($tool.path))" $results
      } else {
        Add-ReaCheckResult 'OK' $name "REM placeholder is correct; $($m.tool) is not installed" $results
      }
    } else {
      Add-ReaCheckResult 'ERROR' $name 'Missing: not an active set and not a REM set' $results
    }
  }

  Test-IdaRegistration -ToolMap $toolMap -Active $active -Results $results

  Complete-ReaCheck -Results $results -Json:$Json
}

switch ($Command) {
  'preflight' {
    $problems = @(Invoke-Preflight)
    if ($problems.Count -eq 0) {
      Write-Host ("Preflight: OK ({0} tool specs, all required paths present)" -f @(Get-Specs).Count)
      exit 0
    }
    Write-Host ("Preflight FAILED: {0} problem(s); nothing was written." -f $problems.Count)
    foreach ($p in $problems) { Write-Host ("  [{0}] {1} -> {2}" -f $p.kind, $p.id, $p.target) }
    exit 2
  }
  'refresh' {
    # 两阶段：先把 preflight + 全部探测 + 全部内容拼装做完，全部通过后才落盘。
    Write-Host '== Preflight and probe (no files written yet) =='
    try {
      $bundle = Build-InventoryBundle
    } catch {
      Write-Host "Refresh ABORTED; nothing was written. $($_.Exception.Message)"
      exit 2
    }
    $preflight = @($bundle.preflight)
    $fatal = @($bundle.fatal)
    if ($preflight.Count -gt 0 -and -not $Force) {
      Write-Host ("Preflight FAILED: {0} problem(s); nothing was written." -f $preflight.Count)
      foreach ($p in $preflight) { Write-Host ("  [{0}] {1} -> {2}" -f $p.kind, $p.id, $p.target) }
      Write-Host 'Fix the paths above, then run refresh again. Use -Force to ignore preflight problems only.'
      exit 2
    }
    if ($preflight.Count -gt 0) {
      Write-Host ("Preflight: {0} problem(s) ignored (-Force)." -f $preflight.Count)
      foreach ($p in $preflight) { Write-Host ("  [{0}] {1} -> {2}" -f $p.kind, $p.id, $p.target) }
    } else {
      Write-Host 'Preflight: OK (all tool paths and source files present)'
    }
    if ($fatal.Count -gt 0) {
      Write-Host ("Refresh ABORTED: {0} probe/generate problem(s); nothing was written." -f $fatal.Count)
      foreach ($p in $fatal) { Write-Host ("  [{0}] {1} -> {2}" -f $p.kind, $p.id, $p.detail) }
      Write-Host 'A version probe timed out or failed to start, or generated content failed its self-check. -Force does not override this.'
      exit 2
    }
    Write-Host '== Write inventory and skill =='
    Write-InventoryBundle -Bundle $bundle
    exit 0
  }
  'list' {
    $inv = Get-Inventory
    if ($Json) { $inv.tools | ConvertTo-Json -Depth 8; break }
    Write-Host ("Inventory: {0} | generated {1}" -f $ManifestPath, $inv.generated_at)
    Show-ToolTable $inv.tools
  }
  'find' {
    if (-not $Query) { Write-Host "Usage: $RunHint find <query>"; break }
    $inv = Get-Inventory
    $q = $Query.ToLowerInvariant()
    $matches = @($inv.tools | Where-Object {
      $haystack = (@($_.id, $_.name, $_.category, $_.command, $_.path, $_.notes) + @($_.tags)) -join ' '
      $haystack.ToLowerInvariant().Contains($q)
    })
    if ($Json) { $matches | ConvertTo-Json -Depth 8; break }
    Write-Host ("Matches for '{0}': {1}" -f $Query, $matches.Count)
    Show-ToolTable $matches
  }
  'config' {
    $inv = Get-Inventory
    if ($Json) { $inv.config_facts | ConvertTo-Json -Depth 8; break }
    $inv.config_facts | Select-Object id, title, value, usage | Format-Table -AutoSize -Wrap
  }
  'doctor' {
    $inv = Get-Inventory
    $required = @('node','npm','npx','go','dotnet','uv','uvx','git','gh','pwsh','opencode','rea-mcp','rea-skill','java-jdk25','objdump','wabt','rizin','tshark','capinfos','apktool-3','ilspycmd')
    $map = @{}
    foreach ($t in $inv.tools) { $map[$t.id] = $t }
    $problems = 0
    foreach ($id in $required) {
      if (-not $map.ContainsKey($id)) {
        Write-Host "MISSING  $id (not defined)"
        $problems++
      } elseif ($map[$id].status -ne 'installed') {
        Write-Host "MISSING  $id"
        $problems++
      } else {
        Write-Host "OK       $id  $($map[$id].version)"
      }
    }
    Write-Host ''
    Write-Host "Doctor: $problems problem(s). Missing entries may be optional on this host."
    exit $(if ($problems -gt 0) { 1 } else { 0 })
  }
  'raw' {
    $inv = Get-Inventory
    $inv | ConvertTo-Json -Depth 14
  }
  'md' {
    if (-not (Test-Path -LiteralPath $MarkdownPath)) {
      if (-not (Refresh-Inventory)) { exit 2 }
    }
    Get-Content -LiteralPath $MarkdownPath -Raw -Encoding UTF8
  }
  'rea-check' {
    Invoke-ReaCheck -Json:$Json -WrapperPath $WrapperPath
  }
  'help' {
    @"
Usage:
  $RunHint list             List all tools
  $RunHint find <query>     Filter by id/name/category/path/tag/notes
  $RunHint config           Show important machine-specific configuration
  $RunHint doctor           Check core tools
  $RunHint preflight        Check every tool path and source file without writing anything
  $RunHint rea-check        Read-only validation of rea-mcp.cmd against the inventory
  $RunHint refresh          Preflight + probe + render everything in memory, then write only if every check passed
  $RunHint raw              Output full JSON manifest
  $RunHint md               Output Markdown mirror
  $RunHint help             Show this help

Add -Json to list/find/config/rea-check for JSON output.
refresh is two-phase: nothing is written unless preflight, every version probe and every generated file's self-check all pass; probe timeouts or start failures abort without touching existing files. -Force only bypasses preflight problems (missing paths/source files), never probe or generate failures.
Add -OutputDirectory <path> to write generated files elsewhere; default is C:\Users\guyue\.agents\skills\local-toolchain.
Add -WrapperPath <path> to rea-check a copy instead of the live rea-mcp.cmd.
"@ | Write-Host
  }
}
