<#
.SYNOPSIS
  把编译好的 Auto Theme 插件安装到 Maye Nano。
.DESCRIPTION
  1) 退出 Maye Nano 后运行；2) 复制 DLL，首次安装时写入默认配置；
  3) 把插件 ID 写入 cfg.json 的 plugin 数组。

  升级安装默认保留现有 autotheme.ini（用户配置），只有首次安装（文件不存在）
  或显式指定 -Force 时才会用模板覆盖。脚本不会交互式询问，可无人值守运行。
.PARAMETER TargetDir
  Maye Nano 安装目录。
.PARAMETER Force
  强制用模板覆盖现有的 autotheme.ini（会丢失用户配置）。
#>
param(
    [string]$TargetDir = 'C:\Users\guyue\AppData\Local\Programs\MayeNano',
    [switch]$Force,
    [switch]$SkipCompatCheck
)

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$pluginId = 'mn.cc.arae.autotheme'

if (Get-Process -Name 'Maye Nano' -ErrorAction SilentlyContinue) {
    throw 'Maye Nano 仍在运行，请先完全退出再安装。'
}
if (-not (Test-Path -LiteralPath (Join-Path $TargetDir 'Maye Nano.exe'))) {
    throw "目标目录没有 Maye Nano.exe：$TargetDir"
}

# v3 only supports Maye Nano 8.0+ (SDK 5, _MN_PLUGIN_INFO). 8.0 built-in
# plugin DLLs export _MN_PLUGIN_INFO; 7.x built-ins export the old _MN_Info.
# Probe the built-in calc/execute plugin so we do not install an incompatible
# DLL into a 7.x host.
if (-not $SkipCompatCheck) {
    $probe = Join-Path $TargetDir 'plugin\mn.cc.arae.calc\mn.cc.arae.calc.dll'
    if (-not (Test-Path -LiteralPath $probe)) {
        $probe = Join-Path $TargetDir 'plugin\mn.cc.arae.execute\mn.cc.arae.execute.dll'
    }
    if (-not (Test-Path -LiteralPath $probe)) {
        throw "无法检测目标 Maye Nano 版本（缺少内置插件）：$TargetDir。本插件仅支持 Maye Nano 8.0 及以上；7.x 及以下请继续使用旧插件 v2.6.1。确认目标是 8.0+ 时可加 -SkipCompatCheck。"
    }

    $probeText = [Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($probe))
    if (-not $probeText.Contains('_MN_PLUGIN_INFO')) {
        throw "目标 Maye Nano 不是 8.0 及以上（未检测到 SDK 5 插件接口）。本插件仅支持 Maye Nano 8.0 及以上；7.x 及以下请继续使用旧插件 v2.6.1。确认目标是 8.0+ 时可加 -SkipCompatCheck。"
    }
}

$dst = Join-Path $TargetDir "plugin\$pluginId"
New-Item -ItemType Directory -Path $dst -Force | Out-Null

# DLL is the upgrade payload and is always replaced.
Copy-Item -LiteralPath (Join-Path $project 'dist\mn.cc.arae.autotheme.dll') `
          -Destination (Join-Path $dst "$pluginId.dll") -Force

# autotheme.ini is user data: seed the template only on a fresh install.
# Upgrades keep the existing file (including user edits and comments).
$dstIni = Join-Path $dst 'autotheme.ini'
$iniSource = Join-Path $project 'config\autotheme.ini'
$iniExisted = Test-Path -LiteralPath $dstIni
if ($Force -or -not $iniExisted) {
    Copy-Item -LiteralPath $iniSource -Destination $dstIni -Force
    if ($Force -and $iniExisted) {
        $iniAction = '已强制覆盖 autotheme.ini（使用默认配置）'
    } else {
        $iniAction = '已写入默认 autotheme.ini'
    }
} else {
    $iniAction = '已保留现有 autotheme.ini（需要重置请加 -Force）'
}

# Old versions had a restart helper; it is no longer used.
Remove-Item -LiteralPath (Join-Path $dst 'restart.ps1') -ErrorAction SilentlyContinue

$cfgPath = Join-Path $TargetDir 'cfg.json'
$cfg = Get-Content -LiteralPath $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json
if ($cfg.plugin -notcontains $pluginId) {
    $cfg.plugin = @($cfg.plugin) + $pluginId
    $cfg | ConvertTo-Json -Depth 20 -Compress | Set-Content -LiteralPath $cfgPath -Encoding UTF8
}

Write-Host "已安装到 $dst"
Write-Host $iniAction
Write-Host "已在 cfg.json 中启用插件：$pluginId"
