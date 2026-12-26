<#
.SYNOPSIS
  发布 Maye Nano Auto Theme 插件的 GitHub Release。

.DESCRIPTION
  由 .github/workflows/mayenano-autotheme-release.yml 在版本 tag push 时调用，
  也可以在本地手工执行。脚本会：

  1. 校验 tag、源码 PLUGIN_VERSION、release-notes 和 DLL 版本字符串一致；
     v3.0.0+ 还校验 SDK 5 头文件和 `_MN_PLUGIN_INFO` 导出；
  2. 从 tag 中取出 DLL / autotheme.ini / 使用说明.txt，生成并校验 zip；
  3. 创建或更新版本 release（v3+ 顶部追加 8.0+ 兼容提示）；
  4. 移动 mayenano-autotheme-latest tag，并更新 latest release（v3+ 提示
     7.x 及以下继续使用 v2.6.1）；
  5. 给更旧的版本 release 加上“已过期”提示（幂等）；v2.6.1 使用单独的
     “最后支持 7.x 及以下版本”兼容提示，保留原安装包。

  安装说明、反馈入口等固定内容由脚本统一追加，release-notes 文件只写版本变更。

.PARAMETER Version
  版本号，例如 2.5.0。对应 tag 为 mayenano-autotheme-v2.5.0。

.PARAMETER RepoSlug
  GitHub 仓库，默认取 $env:GITHUB_REPOSITORY，本地运行时通过 gh 自动识别。

.PARAMETER ProjectDir
  插件目录，默认是脚本所在目录的上一级。

.PARAMETER DryRun
  只做本地校验和打包，不调用 gh、不改任何远端状态。

.PARAMETER SkipOldReleases
  跳过旧 release 的“已过期”提示更新。

.EXAMPLE
  pwsh -NoProfile -File scripts\release.ps1 -Version 2.5.0 -DryRun
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^\d+\.\d+\.\d+$')]
    [string]$Version,

    [string]$RepoSlug = $env:GITHUB_REPOSITORY,

    [string]$ProjectDir,

    [switch]$DryRun,

    [switch]$SkipOldReleases
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$latestTag = 'mayenano-autotheme-latest'
$tag = "mayenano-autotheme-v$Version"
$zipName = 'mn.cc.arae.autotheme.zip'

function Invoke-Git {
    param([string[]]$Arguments)

    & git -C $repoRoot @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "git $($Arguments -join ' ') failed with exit code $LASTEXITCODE"
    }
}

function Test-GitBlob {
    param([string]$Ref, [string]$Path)

    & git -C $repoRoot cat-file -e "${Ref}:${Path}" 2>$null
    return ($LASTEXITCODE -eq 0)
}

function Save-GitBlob {
    param(
        [string]$Ref,
        [string]$Path,
        [string]$Destination
    )

    $psi = [Diagnostics.ProcessStartInfo]::new()
    $psi.FileName = 'git'
    $psi.Arguments = '-C "{0}" cat-file blob "{1}:{2}"' -f $repoRoot, $Ref, $Path
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true

    $process = [Diagnostics.Process]::Start($psi)
    $stream = [IO.File]::Create($Destination)
    try {
        $process.StandardOutput.BaseStream.CopyTo($stream)
    }
    finally {
        $stream.Dispose()
    }

    $stderr = $process.StandardError.ReadToEnd()
    $process.WaitForExit()
    if ($process.ExitCode -ne 0) {
        throw "git cat-file failed for ${Ref}:${Path}: $stderr"
    }
}

function Write-Utf8NoBom {
    param([string]$Path, [string]$Text)

    [IO.File]::WriteAllText($Path, $Text, [Text.UTF8Encoding]::new($false))
}

$repoRoot = (& git -C $PSScriptRoot rev-parse --show-toplevel).Trim()
if (-not $ProjectDir) {
    $ProjectDir = Join-Path $repoRoot 'cpp\MayeNano-AutoTheme'
}
$ProjectDir = [IO.Path]::GetFullPath($ProjectDir)
$projectRel = $ProjectDir.Substring($repoRoot.Length).TrimStart([char[]]@('\', '/')) -replace '\\', '/'

Invoke-Git @('rev-parse', '-q', '--verify', "refs/tags/$tag") | Out-Null
$commitSha = (& git -C $repoRoot rev-parse "$tag^{commit}").Trim()

if (-not $RepoSlug) {
    $RepoSlug = (& gh repo view --json nameWithOwner --jq .nameWithOwner).Trim()
}

$tempRoot = Join-Path ([IO.Path]::GetTempPath()) ("mn-autotheme-release-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $tempRoot -Force | Out-Null

try {
    # ------------------------------------------------------------------
    # 1. 从 tag 取出交付物并校验版本
    # ------------------------------------------------------------------
    $tagDll = Join-Path $tempRoot 'mn.cc.arae.autotheme.dll'
    $tagIni = Join-Path $tempRoot 'autotheme.ini'
    $tagUsage = Join-Path $tempRoot '使用说明.txt'
    $tagSource = Join-Path $tempRoot 'p_AutoTheme.cpp'

    Save-GitBlob -Ref $tag -Path "$projectRel/dist/mn.cc.arae.autotheme.dll" -Destination $tagDll
    Save-GitBlob -Ref $tag -Path "$projectRel/config/autotheme.ini" -Destination $tagIni
    Save-GitBlob -Ref $tag -Path "$projectRel/使用说明.txt" -Destination $tagUsage
    Save-GitBlob -Ref $tag -Path "$projectRel/src/p_AutoTheme.cpp" -Destination $tagSource

    $sourceText = [IO.File]::ReadAllText($tagSource, [Text.UTF8Encoding]::new($false))
    $versionMatch = [regex]::Match($sourceText, '#define\s+PLUGIN_VERSION\s+"([^"]+)"')
    if (-not $versionMatch.Success) {
        throw 'Cannot find PLUGIN_VERSION in src/p_AutoTheme.cpp'
    }
    $sourceVersion = $versionMatch.Groups[1].Value
    if ($sourceVersion -ne $Version) {
        throw "Tag $tag expects version $Version, but PLUGIN_VERSION is $sourceVersion"
    }

    $dllText = [Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($tagDll))
    if (-not $dllText.Contains($Version)) {
        throw "DLL does not contain version string $Version; rebuild and commit dist/ first"
    }

    # v3.0.0+ is the 8.0-only (SDK 5) line. v2.6.1 stays the final 7.x release.
    $majorVersion = [int]($Version.Split('.')[0])
    $requiresSdk5 = ($majorVersion -ge 3)
    if ($requiresSdk5) {
        $tagSdk = Join-Path $tempRoot 'SDK_MN.hpp'
        Save-GitBlob -Ref $tag -Path "$projectRel/src/SDK_MN.hpp" -Destination $tagSdk
        $sdkText = [IO.File]::ReadAllText($tagSdk, [Text.UTF8Encoding]::new($false))
        if ($sdkText -notmatch '#define\s+MN_SDK_VERSION\s+5\b') {
            throw "v$Version requires Maye Nano 8.0+ (MN_SDK_VERSION 5) in src/SDK_MN.hpp"
        }
        if (-not $dllText.Contains('_MN_PLUGIN_INFO')) {
            throw "v$Version DLL is missing the SDK 5 _MN_PLUGIN_INFO export; rebuild dist/ first"
        }
    }

    # ------------------------------------------------------------------
    # 2. release notes（优先进 tag，兼容补发时从当前分支读取）
    # ------------------------------------------------------------------
    $notesRel = "$projectRel/release-notes/v$Version.md"
    $notesTemp = Join-Path $tempRoot 'notes.md'
    $notesFromWorkingTree = Join-Path $ProjectDir "release-notes\v$Version.md"

    if (Test-GitBlob -Ref $tag -Path $notesRel) {
        Save-GitBlob -Ref $tag -Path $notesRel -Destination $notesTemp
    }
    elseif (Test-Path -LiteralPath $notesFromWorkingTree) {
        Copy-Item -LiteralPath $notesFromWorkingTree -Destination $notesTemp -Force
    }
    else {
        throw "Release notes not found: $notesRel (commit it before tagging)"
    }

    $notes = [IO.File]::ReadAllText($notesTemp, [Text.UTF8Encoding]::new($false))
    if ([string]::IsNullOrWhiteSpace($notes)) {
        throw "Release notes are empty: $notesRel"
    }
    if ($requiresSdk5) {
        if ($notes -notmatch '8\.0' -or $notes -notmatch '7\.x' -or $notes -notmatch '2\.6\.1') {
            throw "Release notes for v$Version must state: Maye Nano 8.0+ only; Maye Nano 7.x and below must use the legacy v2.6.1 plugin"
        }
    }

    # ------------------------------------------------------------------
    # 3. 打 zip 并校验根目录只有三个文件
    # ------------------------------------------------------------------
    $stage = Join-Path $tempRoot 'stage'
    New-Item -ItemType Directory -Path $stage -Force | Out-Null
    Copy-Item -LiteralPath $tagDll -Destination (Join-Path $stage 'mn.cc.arae.autotheme.dll')
    Copy-Item -LiteralPath $tagIni -Destination (Join-Path $stage 'autotheme.ini')
    Copy-Item -LiteralPath $tagUsage -Destination (Join-Path $stage '使用说明.txt')

    $zipPath = Join-Path $tempRoot $zipName
    Compress-Archive -Path (Join-Path $stage '*') -DestinationPath $zipPath -CompressionLevel Optimal

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [IO.Compression.ZipFile]::OpenRead($zipPath)
    try {
        $entries = @($archive.Entries | ForEach-Object { $_.FullName })
    }
    finally {
        $archive.Dispose()
    }

    $expected = @('autotheme.ini', 'mn.cc.arae.autotheme.dll', '使用说明.txt')
    $diff = Compare-Object ($expected | Sort-Object) ($entries | Sort-Object)
    if ($entries.Count -ne $expected.Count -or $diff) {
        throw "Unexpected zip contents: $($entries -join ', ')"
    }

    $footer = @'

---

## 安装

解压 `mn.cc.arae.autotheme.zip`（根目录三个文件：`mn.cc.arae.autotheme.dll`、`autotheme.ini`、`使用说明.txt`），退出 Maye Nano 后复制到：

```
<Maye Nano 安装目录>\plugin\mn.cc.arae.autotheme\
```

并在 `<Maye Nano 安装目录>\cfg.json` 的 `plugin` 数组加入 `"mn.cc.arae.autotheme"`。详细步骤见包内 `使用说明.txt`。

## 源码

https://github.com/FanchangWang/scripts/tree/main/cpp/MayeNano-AutoTheme

> 想始终获取最新版，请访问固定入口 [mayenano-autotheme-latest](https://github.com/FanchangWang/scripts/releases/tag/mayenano-autotheme-latest)。本 release 仅作该版本存档。
> 全部历史版本见 [Releases](https://github.com/FanchangWang/scripts/releases)。
'@

    $latestCompat = ''
    if ($requiresSdk5) {
        $latestCompat = '> **兼容性提示**：本插件**仅支持 Maye Nano 8.0 及以上**；Maye Nano 7.x 及以下请继续使用旧插件 [v2.6.1](https://github.com/FanchangWang/scripts/releases/tag/mayenano-autotheme-v2.6.1)（最后一个支持 7.x 及以下的版本）。'
    }

    $latestBody = @'
## 固定入口：始终指向最新版

这个 Release 是安装包的固定链接。每次发版都会把 `mayenano-autotheme-latest` tag 移到新版本并替换附件，因此**不需要记版本号**。

__COMPAT_PARAGRAPH__

当前版本更新说明：[v__VERSION__](https://github.com/FanchangWang/scripts/releases/tag/mayenano-autotheme-v__VERSION__)。全部历史版本见 [Releases](https://github.com/FanchangWang/scripts/releases)。

## 安装

解压 `mn.cc.arae.autotheme.zip`（根目录三个文件：`mn.cc.arae.autotheme.dll`、`autotheme.ini`、`使用说明.txt`），退出 Maye Nano 后复制到：

```
<Maye Nano 安装目录>\plugin\mn.cc.arae.autotheme\
```

并在 `<Maye Nano 安装目录>\cfg.json` 的 `plugin` 数组加入 `"mn.cc.arae.autotheme"`。详细步骤见包内 `使用说明.txt`。

## 源码

https://github.com/FanchangWang/scripts/tree/main/cpp/MayeNano-AutoTheme
'@.Replace('__VERSION__', $Version).Replace('__COMPAT_PARAGRAPH__', $latestCompat)

    $versionNotice = ''
    if ($requiresSdk5) {
        $versionNotice = @"
> **兼容性提示**：本版本**仅支持 Maye Nano 8.0 及以上**；Maye Nano 7.x 及以下请继续使用旧插件 [v2.6.1](https://github.com/FanchangWang/scripts/releases/tag/mayenano-autotheme-v2.6.1)（最后一个支持 7.x 及以下的版本）。

"@
    }
    elseif ($Version -eq '2.6.1') {
        $versionNotice = @"
> **兼容性说明**：**v2.6.1 是最后一个支持 Maye Nano 7.x 及以下的插件版本。** Maye Nano 7.x 及以下请使用本版本；Maye Nano 8.0 及以上请使用 v3.0.0 或更新版本（最新版见 [mayenano-autotheme-latest](https://github.com/FanchangWang/scripts/releases/tag/mayenano-autotheme-latest)）。

"@
    }

    if (-not [string]::IsNullOrEmpty($versionNotice)) { $versionNotice += "`n" }

    $versionBody = $versionNotice + $notes.TrimEnd() + "`n" + $footer
    $versionBodyPath = Join-Path $tempRoot 'release-body-version.md'
    $latestBodyPath = Join-Path $tempRoot 'release-body-latest.md'
    Write-Utf8NoBom -Path $versionBodyPath -Text $versionBody
    Write-Utf8NoBom -Path $latestBodyPath -Text $latestBody

    # ------------------------------------------------------------------
    # 4. 版本 release（已存在则更新，便于重跑）
    # ------------------------------------------------------------------
    $versionTitle = "Maye Nano Auto Theme 插件 v$Version"
    $versionReleaseExists = $false
    if (-not $DryRun) {
        & gh release view $tag --repo $RepoSlug --json tagName 2>$null | Out-Null
        $versionReleaseExists = ($LASTEXITCODE -eq 0)
    }

    if ($DryRun) {
        Write-Host "[dry-run] create/update release $tag ($versionTitle)"
        Write-Host "[dry-run] upload $zipName"
    }
    elseif ($versionReleaseExists) {
        & gh release edit $tag --repo $RepoSlug --title $versionTitle --notes-file $versionBodyPath --latest=false
        if ($LASTEXITCODE -ne 0) { throw "gh release edit failed for $tag" }
        & gh release upload $tag $zipPath --repo $RepoSlug --clobber
        if ($LASTEXITCODE -ne 0) { throw "gh release upload failed for $tag" }
    }
    else {
        & gh release create $tag --repo $RepoSlug --title $versionTitle --notes-file $versionBodyPath --latest=false --verify-tag $zipPath
        if ($LASTEXITCODE -ne 0) { throw "gh release create failed for $tag" }
    }

    # ------------------------------------------------------------------
    # 5. 移动 latest tag（只允许向前）
    # ------------------------------------------------------------------
    $latestTagExists = $false
    & git -C $repoRoot rev-parse -q --verify "refs/tags/$latestTag" | Out-Null
    $latestTagExists = ($LASTEXITCODE -eq 0)

    if ($latestTagExists) {
        $latestCommit = (& git -C $repoRoot rev-parse "$latestTag^{commit}").Trim()
        & git -C $repoRoot merge-base --is-ancestor $latestCommit $commitSha
        if ($LASTEXITCODE -ne 0) {
            throw "Refusing to move $latestTag backwards (current latest commit $latestCommit, target $commitSha)"
        }
    }

    if ($DryRun) {
        Write-Host "[dry-run] move $latestTag -> $commitSha"
    }
    else {
        $tagPayload = @{
            tag     = $latestTag
            message = 'Maye Nano Auto Theme latest (rolling pointer)'
            object  = $commitSha
            type    = 'commit'
        } | ConvertTo-Json -Compress

        $tagObject = $tagPayload | & gh api --method POST "repos/$RepoSlug/git/tags" --input -
        if ($LASTEXITCODE -ne 0) { throw "Failed to create $latestTag tag object" }
        $tagObject = $tagObject | ConvertFrom-Json

        & gh api "repos/$RepoSlug/git/ref/tags/$latestTag" 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) {
            & gh api --method PATCH "repos/$RepoSlug/git/refs/tags/$latestTag" -f "sha=$($tagObject.sha)" -F force=true | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Failed to move $latestTag" }
        }
        else {
            & gh api --method POST "repos/$RepoSlug/git/refs" -f "ref=refs/tags/$latestTag" -f "sha=$($tagObject.sha)" | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Failed to create refs/tags/$latestTag" }
        }
    }

    # ------------------------------------------------------------------
    # 6. latest release（固定入口）
    # ------------------------------------------------------------------
    $latestReleaseExists = $false
    if (-not $DryRun) {
        & gh release view $latestTag --repo $RepoSlug --json tagName 2>$null | Out-Null
        $latestReleaseExists = ($LASTEXITCODE -eq 0)
    }

    if ($DryRun) {
        Write-Host "[dry-run] create/update release $latestTag (latest)"
    }
    elseif ($latestReleaseExists) {
        & gh release edit $latestTag --repo $RepoSlug --title 'Maye Nano Auto Theme 插件 latest' --notes-file $latestBodyPath --latest=true
        if ($LASTEXITCODE -ne 0) { throw "gh release edit failed for $latestTag" }
        & gh release upload $latestTag $zipPath --repo $RepoSlug --clobber
        if ($LASTEXITCODE -ne 0) { throw "gh release upload failed for $latestTag" }
    }
    else {
        & gh release create $latestTag --repo $RepoSlug --title 'Maye Nano Auto Theme 插件 latest' --notes-file $latestBodyPath --latest=true $zipPath
        if ($LASTEXITCODE -ne 0) { throw "gh release create failed for $latestTag" }
    }

    # ------------------------------------------------------------------
    # 7. 旧版本 release 加过期提示（幂等）
    # ------------------------------------------------------------------
    if (-not $SkipOldReleases -and -not $DryRun) {
        $legacy261Tag = 'mayenano-autotheme-v2.6.1'

        $expiredBanner = @'
<!-- mayenano-autotheme-expired -->
> ## ⚠️ 此版本已过期
>
> 最新版本请通过 [mayenano-autotheme-latest](https://github.com/FanchangWang/scripts/releases/tag/mayenano-autotheme-latest) 获取，该入口始终指向最新版。
> 全部历史版本见 [Releases](https://github.com/FanchangWang/scripts/releases)。
>
> 本 release 仅作历史存档，附件中的旧版本 DLL 不再维护。

---

以下是本版本的原始说明（历史存档）：

'@
        $expiredBanner += "`n"

        $legacy261Banner = @'
<!-- mayenano-autotheme-last-7x -->
> ## 兼容性说明（最后一个支持 Maye Nano 7.x 及以下的版本）
>
> **本版本仅面向 Maye Nano 7.x 及以下。** Maye Nano 8.0 及以上已切换到 SDK 5 插件架构，请使用新版插件 v3.0.0 或更新版本（固定入口：[mayenano-autotheme-latest](https://github.com/FanchangWang/scripts/releases/tag/mayenano-autotheme-latest)）。
>
> 本 release 与安装包继续保留，供 Maye Nano 7.x 及以下用户下载。以下为原始说明（历史存档）：

---

'@
        $legacy261Banner += "`n"

        $releases = & gh release list --repo $RepoSlug --limit 100 --json tagName | ConvertFrom-Json
        if ($LASTEXITCODE -ne 0) { throw 'gh release list failed' }

        foreach ($release in $releases) {
            $oldTag = $release.tagName
            if ($oldTag -notmatch '^mayenano-autotheme-v\d+\.\d+\.\d+$') { continue }
            if ($oldTag -eq $tag) { continue }

            $oldJson = & gh release view $oldTag --repo $RepoSlug --json body
            if ($LASTEXITCODE -ne 0) { throw "gh release view failed for $oldTag" }
            $oldBody = ($oldJson | ConvertFrom-Json).body
            $oldBodyPath = Join-Path $tempRoot 'release-body-old.md'

            if ($oldTag -eq $legacy261Tag) {
                if ($oldBody -match 'mayenano-autotheme-last-7x') { continue }
                # The last 7.x-capable release stays available for 7.x users.
                # Replace any earlier generic expired header with the legacy
                # compatibility notice while preserving the original notes.
                if ($oldBody -match '^<!-- mayenano-autotheme-expired -->') {
                    $oldBody = [regex]::Replace($oldBody, '^<!-- mayenano-autotheme-expired -->[\s\S]*?以下是本版本的原始说明（历史存档）：\r?\n(?:\r?\n)?', '')
                }
                Write-Utf8NoBom -Path $oldBodyPath -Text ($legacy261Banner + $oldBody)
                & gh release edit $oldTag --repo $RepoSlug --notes-file $oldBodyPath --latest=false
                if ($LASTEXITCODE -ne 0) { throw "gh release edit failed for $oldTag" }
                Write-Host "Updated legacy 7.x compatibility notice: $oldTag"
                continue
            }

            if ($oldBody -match '此版本已过期') { continue }

            Write-Utf8NoBom -Path $oldBodyPath -Text ($expiredBanner + $oldBody)

            & gh release edit $oldTag --repo $RepoSlug --notes-file $oldBodyPath --latest=false
            if ($LASTEXITCODE -ne 0) { throw "gh release edit failed for $oldTag" }
            Write-Host "Marked old release as expired: $oldTag"
        }
    }
    elseif ($requiresSdk5 -and -not $SkipOldReleases -and $DryRun) {
        Write-Host '[dry-run] will keep mayenano-autotheme-v2.6.1 available and update its 7.x compatibility notice'
    }

    Write-Host "Release ready: $tag (latest tag -> $commitSha)"
    if ($DryRun) {
        Write-Host '[dry-run] no remote changes were made'
    }
}
finally {
    Remove-Item -LiteralPath $tempRoot -Recurse -Force -ErrorAction SilentlyContinue
}
