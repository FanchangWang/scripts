---
name: {{SKILL_ID}}
description: Inventory of this Linux Mint laptop's toolchain — uv/Python, Node/npm/pnpm, JDK/Android SDK, git/gh, OpenCode, REA MCP and reverse-engineering tools, plus proxy/registry/accelerator conventions. Use whenever a task touches local tooling, versions, paths, installs, or asks whether something is installed; read inventory.json or run query.sh before claiming a tool is missing.
metadata:
  version: "1"
---

STOP: if you are about to say a tool is not installed, read `inventory.json` first.

# Linux local toolchain

> Generated file. Do not edit by hand. Everything AI needs is inside this skill directory: `inventory.json`, `inventory.md`, `query.sh`, and this `SKILL.md`. The maintainer regenerates it from `{{SOURCE_DIR}}` with `{{RUN_HINT}} refresh`.

## Entry points

- Skill ID: `{{SKILL_ID}}`.
- Machine-readable source of truth: `inventory.json` in this skill directory (absolute: `{{MANIFEST_PATH}}`).
- Human-readable mirror: `inventory.md` in this skill directory (absolute: `{{MARKDOWN_PATH}}`).
- AI-only helper: `query.sh` in this skill directory (absolute: `{{QUERY_PATH}}`). It reads only the `inventory.json` beside it; no files outside this skill directory are needed.
- Update channels are authoritative in `inventory.json` (`update_channels` and each tool's `update_*` fields).

Before answering whether a tool, runtime, package manager, or provider is installed:

1. Read `inventory.json` in this skill directory.
2. Run `bash "{{QUERY_PATH}}" find <query>` for a filtered view.
3. Run `bash "{{QUERY_PATH}}" config` for machine-specific configuration facts.
4. Run `bash "{{QUERY_PATH}}" doctor` for a quick core-tool check.
5. Do **not** look for or run generator/source scripts; this skill directory is the only thing AI needs.
6. Do **not** scan the whole filesystem when the manifest already answers the question.

## Binding rules

These are constraints, not observations. They apply even when the manifest is not loaded.

- **Never claim a tool is missing without the manifest.** Read `inventory.json`, or run `query.sh find <name>`, before saying something is not installed.
- **Update channels are authoritative.** Never update a tool through a different channel and never change its install method. The `source` field can be stale and is not the update channel. Detection is fine; actual upgrades require explicit user approval.
- **A tool's `version` may be empty on purpose.** Check `version_probe`: `static` means the version is pinned in the generator, `none` means the entry is not a runnable binary or has no probe arguments (`install-dir`, `jar`, `skill`). Only `timeout` / `start-failed` indicate a broken probe.
- **Do not scan the filesystem** to discover tools. The manifest already answers inventory questions.
- **Python is uv-managed.** Use `uv run python <file>.py`, `uvx <tool>`, and `uv tool install <tool>`; project work must not fall back to global `pip`. A system `python3` exists for the generator itself.
- **Node globals live in `~/.local/bin`** because the npm prefix is `~/.local` and the registry is `https://registry.npmmirror.com/`. Node 26 is required by REA.
- **All installs are user-space.** The agent has no sudo; hand `apt` commands to the user. `setup.sh` installs into `$HOME/.local` and `$HOME/code-tools`.
- **Proxy is on-demand only.** `192.168.31.50:7890` is used by specific download helpers, never exported globally from `~/.bashrc`; LAN/direct traffic must bypass it. PyPI and Android SDK downloads are direct.
- **GitHub release/raw URLs use the accelerator** `https://github.allproxy.dpdns.org/<FULL https://github.com/... URL>` — the full original URL is the path. Host-only replacement (`.../OWNER/REPO/...`) returns 404/502. Keep normal `github.com` for GitHub API and `git clone` unless the user says otherwise.
- **REA MCP is generated and disabled by default.** The single source of truth is `~/.local/bin/rea-mcp`, rendered by `refresh` from `rea-mcp-template.sh`; clients point at it with no environment block. Never run `rea-agents setup --client`; skill-only updates are safe. Do not hand-edit the wrapper — run `{{RUN_HINT}} rea-check` to validate it, or `refresh` to regenerate it.
- **`refresh` is two-phase.** Preflight, every version probe and every generated file's self-check run first; files are written only if all pass. A probe timeout/start failure or a failed self-check aborts with exit 2 and zero writes. `--force` only bypasses preflight problems (missing paths/source files), never probe or generation failures.
- **Generated files are UTF-8 without BOM and LF.** Do not add BOM or CRLF.

## Fact summary

Convenience only. The authoritative copy of everything below is `config_facts` in `inventory.json`; if the two disagree, the manifest wins. Read it with `bash "{{QUERY_PATH}}" config`.

- **Proxy** is `http://192.168.31.50:7890` for GitHub, Google and other blocked hosts, on demand only.
- **npm / npx / pnpm** use `https://registry.npmmirror.com/`; npm npx ship with the Node 26 tarball under `~/code-tools/nodejs`, pnpm is a global npm install.
- **GitHub release/raw** downloads use the full-URL accelerator described above. GitHub API and `git clone` stay on `github.com`.
- **Git** uses `gh` as the GitHub credential helper; `core.autocrlf` is intentionally unset on Linux.
- **Java**: `JAVA_HOME` is `~/code-tools/jdk-25` (Adoptium Temurin 25 LTS) for Ghidra/REA; JDK 17 from apt lives at `/usr/lib/jvm/java-17-openjdk-amd64` for Android 4.4-era builds.
- **Android**: `ANDROID_HOME` / `ANDROID_SDK_ROOT` = `~/code-tools/android-sdk`; NDK 25/29/30 (NDK 25.2.9519653 is pinned for Android 4.4 `.so` builds via `armv7a-linux-androideabi19-clang`); build-tools 19.1/35/37; platforms android-19 and android-37.0; `adb` is under `platform-tools`. REA only uses `adb`.
- **Apktool**: JARs live in versioned directories `~/code-tools/android-apk/apktool/<version>/apktool_<version>.jar`. `apktool` is the REA-pinned 3.0.3 wrapper; `apktool-2.9.3` is the legacy JAR used by the systemui/systemsetting mods (no `~/.local/bin` wrapper — use `java -jar` or the project's `APKTOOL_JAR`). Flat `apktool_<version>.jar` and `reverse/apktool.jar` are compatibility symlinks.
- **.NET**: the SDK is not on PATH; use `~/code-tools/dotnet/dotnet`. `ilspycmd` is under `~/code-tools/dotnet-tools`.
- **REA** wrapper is `~/.local/bin/rea-mcp`; only free tools are mapped (Ghidra, Rizin, objdump, WABT, TShark, capinfos, JADX MCP, Apktool, adb, ilspycmd, Chrome). Paid IDA/JEB/Hopper and Windows-only Kuna are intentionally skipped.
- **Project dirs**: `~/code` (own projects), `~/code-ref` (third-party sources), `~/code-tools` (portable tools).

## Maintenance

- This skill directory is self-contained for AI use: `inventory.json`, `inventory.md`, `query.sh`, and this `SKILL.md`.
- Do not hand-edit any of these generated files; regenerate with `{{RUN_HINT}} refresh`.
- The REA wrapper at `~/.local/bin/rea-mcp` is also generated by `refresh`; validate it with `{{RUN_HINT}} rea-check`.
- If data looks stale, tell the user the manifest needs refreshing rather than editing it or scanning the filesystem.
