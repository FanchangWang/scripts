#!/usr/bin/env python3
"""Scanner/generator/query CLI for the Linux local-toolchain skill.

This is the Linux counterpart of powershell/toolchain/toolchain.ps1.  It keeps
the same core behaviour: a two-phase refresh (preflight + probes + rendering in
memory, then a single write), authoritative update channels, a generated
REA MCP wrapper, and a read-only rea-check.

The bash entry point is toolchain.sh; this file only needs python3 (3.8+).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

SRC = Path(__file__).resolve().parent
OVERRIDES_PATH = SRC / "overrides.json"
CHANNELS_PATH = SRC / "update-channels.json"
REA_ENV_PATH = SRC / "rea-env.json"
SKILL_TEMPLATE_PATH = SRC / "skill-template.md"
QUERY_TEMPLATE_PATH = SRC / "query-template.sh"
VERSION_PROBE_TIMEOUT = 10
TODAY = datetime.now().strftime("%Y-%m-%d")
RUN_HINT = f"bash {SRC / 'toolchain.sh'}"


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def expand_path(value: Optional[str]) -> Optional[str]:
    if not value:
        return value
    return os.path.normpath(os.path.expanduser(os.path.expandvars(str(value))))


def load_json(path: Path) -> Any:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def fail(message: str, code: int = 2) -> "NoReturn":
    print(message)
    raise SystemExit(code)


def prepare_path(overrides: Dict[str, Any]) -> None:
    """Prepend the durable install roots so probes work outside a login shell."""
    current = os.environ.get("PATH", "").split(os.pathsep)
    for root in overrides.get("path_roots", []):
        expanded = expand_path(root)
        if expanded and expanded not in current:
            current.insert(0, expanded)
    os.environ["PATH"] = os.pathsep.join([p for p in current if p])


def norm_path(path: str) -> str:
    return os.path.normcase(os.path.normpath(expand_path(path) or ""))


def path_exactly_equal(left: str, right: str) -> bool:
    if not left or not right:
        return False
    return norm_path(left) == norm_path(right)


def path_at_least_equal(base: str, target: str) -> bool:
    if not base or not target:
        return False
    normalized_base = norm_path(base)
    normalized_target = norm_path(target)
    if normalized_base == normalized_target:
        return True
    try:
        return os.path.commonpath([normalized_base, normalized_target]) == normalized_base
    except ValueError:
        return False


def cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, dict):
        value = "; ".join(f"{key}={item}" for key, item in value.items())
    elif isinstance(value, (list, tuple)):
        value = "; ".join(str(item) for item in value)
    return re.sub(r"\s+", " ", str(value).replace("|", "\\|")).strip()


# ---------------------------------------------------------------------------
# Tool specifications
# ---------------------------------------------------------------------------


def spec(**kwargs: Any) -> Dict[str, Any]:
    return kwargs


# Explicit paths are authoritative.  Command-only specs are resolved through
# PATH at refresh time.  kind=config/generated entries are output targets and
# are deliberately skipped by preflight.
SPECS: List[Dict[str, Any]] = [
    spec(id="python3", name="Python 3 (system)", category="runtime", command="python3",
         args=["-V"], source="apt", notes="System CPython 3.12; project work should use uv run/uvx.",
         tags=["python"]),
    spec(id="uv", name="uv", category="package-manager", command="uv",
         args=["--version"], source="curl installer",
         notes="Python 3.12 is uv-managed. Use `uv run python`, `uvx <tool>`, `uv tool install <tool>`.",
         tags=["python", "uv"]),
    spec(id="node", name="Node.js", category="runtime", path="~/code-tools/nodejs/bin/node",
         args=["-v"], source="official tarball",
         notes="Node 26.x from nodejs.org; REA requires Node 26.",
         tags=["javascript", "js", "npm"]),
    spec(id="npm", name="npm", category="package-manager", path="~/.local/bin/npm",
         args=["-v"], source="npm",
         notes="Global npm under ~/.local (self-updated with npm@latest); the copy bundled with Node is only a bootstrap fallback. Registry is https://registry.npmmirror.com/.",
         tags=["javascript", "registry"]),
    spec(id="npx", name="npx", category="package-manager", path="~/.local/bin/npx",
         args=["-v"], source="npm",
         notes="Global npm runner under ~/.local; used by the REA wrapper. PATH must also contain the nodejs/bin directory.",
         tags=["javascript", "runner"]),
    spec(id="pnpm", name="pnpm", category="package-manager", path="~/.local/bin/pnpm",
         args=["-v"], source="npm", notes="Global npm install; registry mirror.",
         tags=["javascript", "registry"]),
    spec(id="git", name="Git", category="vcs", command="git", args=["--version"],
         source="apt", notes="On Linux core.autocrlf is intentionally unset; gh backs GitHub credentials.",
         tags=["vcs", "github"]),
    spec(id="gh", name="GitHub CLI", category="cli", path="~/.local/bin/gh",
         args=["--version"], source="GitHub release tarball",
         notes="Use gh for GitHub auth/API; it is also the git credential helper.",
         tags=["github", "cli"]),
    spec(id="opencode", name="OpenCode", category="cli", path="~/.local/bin/opencode",
         args=["--version"], source="npm @opencode/cli",
         notes="OpenCode V2; REA is registered as a disabled-by-default MCP server.",
         tags=["agent", "ai"]),
    spec(id="code", name="VS Code", category="editor", command="code", args=["--version"],
         source="apt", notes="Also usable as the Git editor.", tags=["editor"]),
    spec(id="jdk17", name="Java JDK 17", category="sdk", path="/usr/lib/jvm/java-17-openjdk-amd64",
         kind="install-dir", static_version="17.0.21.1+2", source="apt openjdk-17-jdk",
         notes="Android 4.4-era builds use this JDK. Use the absolute path when Java 17 is required.",
         tags=["java", "jdk"]),
    spec(id="jdk25", name="Java JDK 25", category="sdk", path="~/code-tools/jdk-25",
         kind="install-dir", static_version="25.0.5.1+2", source="Adoptium tarball",
         notes="Active JAVA_HOME for Ghidra/REA; Adoptium Temurin 25 LTS.",
         tags=["java", "jdk", "rea"]),
    spec(id="java", name="Java (default on PATH)", category="runtime",
         path="~/code-tools/jdk-25/bin/java", args=["-version"], source="Adoptium tarball",
         notes="PATH resolves to JDK 25. Use jdk17's absolute bin/java for Java 17.",
         tags=["java"]),
    spec(id="javac", name="javac (default on PATH)", category="build",
         path="~/code-tools/jdk-25/bin/javac", args=["-version"], source="Adoptium tarball",
         tags=["java", "compiler"]),
    spec(id="java17", name="java17 wrapper", category="runtime", path="~/.local/bin/java17",
         args=["-version"], source="generated by setup.sh",
         notes="Wrapper currently execs `java` from PATH; prefer /usr/lib/jvm/java-17-openjdk-amd64/bin/java for a guaranteed JDK 17.",
         tags=["java", "wrapper"]),
    spec(id="java25", name="java25 wrapper", category="runtime", path="~/.local/bin/java25",
         args=["-version"], source="generated by setup.sh",
         notes="Pinned to ~/code-tools/jdk-25/bin/java.", tags=["java", "wrapper"]),
    spec(id="adb", name="Android Debug Bridge", category="sdk",
         path="~/code-tools/android-sdk/platform-tools/adb", args=["version"], source="Android SDK",
         notes="REA setting REA_ADB_PATH. Only platform-tools is used by REA.",
         tags=["android", "rea"]),
    spec(id="fastboot", name="fastboot", category="sdk",
         path="~/code-tools/android-sdk/platform-tools/fastboot", args=["--version"],
         source="Android SDK", notes="Bootloader/firmware operations.",
         tags=["android", "fastboot"]),
    spec(id="sdkmanager", name="Android SDK Manager", category="sdk",
         path="~/code-tools/android-sdk/cmdline-tools/latest/bin/sdkmanager", args=["--version"],
         source="Android SDK", notes="Installed under cmdline-tools/latest.",
         tags=["android", "sdkmanager"]),
    spec(id="android-sdk", name="Android SDK root", category="sdk",
         path="~/code-tools/android-sdk", kind="install-dir",
         static_version="platform-tools 37.0.3; cmdline-tools 24.0; build-tools 19.1/35/37; platforms android-19/37.0; NDK 25/29/30",
         source="Android SDK", notes="User-space SDK at ~/code-tools/android-sdk.",
         tags=["android", "sdk"]),
    spec(id="android-ndk-25", name="Android NDK 25 (KitKat/API 19)", category="sdk",
         path="~/code-tools/android-sdk/ndk/25.2.9519653", kind="install-dir",
         static_version="25.2.9519653", source="Android SDK",
         notes="Last NDK supporting API 19/20 (Android 4.4); provides armv7a-linux-androideabi19-clang for rebuilding .so files.",
         tags=["android", "ndk", "cpp", "kitkat"]),
    spec(id="android-ndk-29", name="Android NDK 29", category="sdk",
         path="~/code-tools/android-sdk/ndk/29.0.14206865", kind="install-dir",
         static_version="29.0.14206865", source="Android SDK", tags=["android", "ndk", "cpp"]),
    spec(id="android-ndk-30", name="Android NDK 30", category="sdk",
         path="~/code-tools/android-sdk/ndk/30.0.16248370", kind="install-dir",
         static_version="30.0.16248370", source="Android SDK",
         notes="ANDROID_NDK_HOME/ANDROID_NDK_ROOT point here.", tags=["android", "ndk", "cpp"]),
    spec(id="android-build-tools", name="Android build-tools", category="sdk",
         path="~/code-tools/android-sdk/build-tools", kind="install-dir",
         static_version="19.1.0, 35.0.0, 37.0.0", source="Android SDK",
         notes="Contains aapt2, apksigner, d8, r8, zipalign.", tags=["android", "build-tools"]),
    spec(id="android-platforms", name="Android platform SDKs", category="sdk",
         path="~/code-tools/android-sdk/platforms", kind="install-dir",
         static_version="android-19, android-37.0", source="Android SDK",
         tags=["android", "platform"]),
    spec(id="apktool", name="Apktool", category="binary-analysis", path="~/.local/bin/apktool",
         args=["--version"], source="official JAR (REA pinned)",
         notes="REA setting REA_APKTOOL_COMMAND; wrapper execs the versioned ~/code-tools/android-apk/apktool/3.0.3/apktool_3.0.3.jar. JARs are kept under android-apk/apktool/<version>/; flat apktool_<version>.jar and reverse/apktool.jar are compatibility symlinks.",
         tags=["rea", "android", "apk"]),
    spec(id="apktool-2.9.3", name="Apktool 2.9.3 (project-pinned)", category="binary-analysis",
         path="~/code-tools/android-apk/apktool/2.9.3/apktool_2.9.3.jar",
         kind="jar", static_version="2.9.3", source="official JAR (manual, project-pinned)",
         notes="Legacy JAR for the systemui-java and systemsetting-java APK mods. No ~/.local/bin wrapper; call it with `java -jar` or through the project's APKTOOL_JAR setting. Not used by REA.",
         tags=["android", "apk", "legacy"]),
    spec(id="jadx", name="JADX", category="binary-analysis", path="~/.local/bin/jadx",
         args=["--version"], source="GitHub release ZIP",
         notes="Wrapper around ~/code-tools/reverse/bin/jadx.", tags=["android", "apk", "decompiler"]),
    spec(id="jadx-headless-mcp", name="JADX Headless MCP", category="mcp",
         path="~/code-tools/reverse/jadx-headless-mcp/jadx-headless-mcp-0.8.0-all.jar",
         kind="jar", static_version="0.8.0", source="official JAR (REA 7.0.0 audited)",
         notes="REA setting REA_JADX_MCP_JAR; SHA-256 4b9a01c23845c123c217840182d2b5f2c26a7ca20dec3d08810b310fc80a2372.",
         tags=["rea", "android", "jar"]),
    spec(id="androguard", name="Androguard", category="binary-analysis", path="~/.local/bin/androguard",
         args=["--version"], source="uv tool", notes="Python APK analysis toolkit.",
         tags=["android", "apk", "uv"]),
    spec(id="binwalk", name="Binwalk", category="binary-analysis", path="~/.local/bin/binwalk",
         args=[], source="uv tool",
         notes="Currently fails to import (missing runtime dependency); no version probe. Reinstall with `uv tool install --force binwalk`.",
         tags=["firmware", "uv"]),
    spec(id="ghidra", name="Ghidra", category="binary-analysis",
         path="~/code-tools/reverse/ghidra/12.2.0/support/analyzeHeadless", kind="install-dir",
         static_version="12.2.0", source="official ZIP",
         notes="REA setting GHIDRA_INSTALL_DIR; requires JAVA_HOME=JDK 25.",
         tags=["rea", "ghidra"]),
    spec(id="rizin", name="Rizin", category="binary-analysis", command="rizin",
         path="/usr/bin/rizin", args=["-v"], source="apt",
         notes="REA setting REA_RIZIN_COMMAND.", tags=["rea", "disassembly", "debug"]),
    spec(id="tshark", name="TShark", category="network", command="tshark",
         path="/usr/bin/tshark", args=["--version"], source="apt wireshark-common",
         notes="Offline pcap parsing only; live capture needs privileges/dumpcap.",
         tags=["rea", "pcap", "wireshark"]),
    spec(id="capinfos", name="capinfos", category="network", command="capinfos",
         path="/usr/bin/capinfos", args=["--version"], source="apt wireshark-common",
         notes="REA setting REA_CAPINFOS_COMMAND.", tags=["rea", "pcap", "wireshark"]),
    spec(id="objdump", name="GNU objdump", category="binary-analysis", command="objdump",
         path="/usr/bin/objdump", args=["--version"], source="apt binutils",
         notes="REA setting REA_OBJDUMP_COMMAND.", tags=["rea", "binutils", "disassembly"]),
    spec(id="wabt", name="WABT", category="binary-analysis", command="wasm-objdump",
         path="/usr/bin/wasm-objdump", args=["--version"], source="apt wabt",
         notes="REA setting REA_WABT_BIN_DIRECTORY=/usr/bin.", tags=["rea", "wasm"]),
    spec(id="gdb", name="GDB", category="binary-analysis", command="gdb",
         path="/usr/bin/gdb", args=["--version"], source="apt",
         notes="REA setting REA_GDB_COMMAND; used for Linux dynamic sessions.",
         tags=["rea", "debug", "gdb"]),
    spec(id="ilspycmd", name="ilspycmd", category="binary-analysis",
         path="~/code-tools/dotnet-tools/ilspycmd", args=["--version"], source="dotnet tool",
         notes="REA setting REA_ILSPY_CMD_PATH; .NET decompiler.",
         tags=["rea", "dotnet", "decompiler"]),
    spec(id="dotnet", name=".NET SDK", category="sdk", path="~/code-tools/dotnet/dotnet",
         args=["--version"], source="dotnet-install.sh",
         notes="Not on PATH; use the absolute path or add ~/code-tools/dotnet to PATH.",
         tags=["csharp", "dotnet"]),
    spec(id="chrome", name="Chrome for Testing", category="network",
         path="~/code-tools/browser/chrome-linux64/chrome", args=["--version"],
         source="Chrome for Testing ZIP", notes="REA setting REA_BROWSER_EXECUTABLE.",
         tags=["rea", "browser"]),
    spec(id="rea-mcp", name="REA MCP wrapper", category="mcp", path="~/.local/bin/rea-mcp",
         kind="script", source="generated",
         notes="Generated by `toolchain.sh refresh` from rea-mcp-template.sh; do not hand-edit.",
         tags=["rea", "mcp", "wrapper"]),
    spec(id="rea-skill", name="REA skill", category="mcp",
         path="~/.agents/skills/reverse-engineer-anything/SKILL.md", kind="skill",
         source="rea-agents",
         notes="Shared skill directory; update with `npx -y rea-agents@latest setup --skill-client shared --skill`, never with --client.",
         tags=["rea", "skill"]),
    spec(id="jq", name="jq", category="cli", command="jq", args=["--version"],
         source="apt", tags=["json"]),
    spec(id="curl", name="curl", category="network", command="curl", args=["--version"],
         source="apt", tags=["http", "download"]),
    spec(id="wget", name="wget", category="network", command="wget", args=["--version"],
         source="apt", tags=["http", "download"]),
    spec(id="unzip", name="unzip", category="cli", command="unzip", args=[],
         source="apt", tags=["archive"]),
    spec(id="zip", name="zip", category="cli", command="zip", args=[],
         source="apt", tags=["archive"]),
    spec(id="tar", name="tar", category="cli", command="tar", args=["--version"],
         source="apt", tags=["archive"]),
    spec(id="make", name="GNU make", category="build", command="make", args=["--version"],
         source="apt", tags=["build"]),
    spec(id="gcc", name="GCC", category="compiler", command="gcc", args=["--version"],
         source="apt", tags=["c", "compiler"]),
    spec(id="g++", name="G++", category="compiler", command="g++", args=["--version"],
         source="apt", tags=["cpp", "compiler"]),
]


# ---------------------------------------------------------------------------
# Probes and inventory
# ---------------------------------------------------------------------------


def probe_version(exe: Optional[str], argv: Sequence[str]) -> Tuple[str, Optional[str], str]:
    """Return (status, text, detail).  The full process group is killed on timeout."""
    if not exe or not argv:
        return "none", None, ""
    if not os.path.exists(exe):
        return "start-failed", None, f"path does not exist: {exe}"
    try:
        proc = subprocess.Popen(
            [exe, *[str(item) for item in argv]],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            start_new_session=True,
        )
    except OSError as exc:
        return "start-failed", None, str(exc)

    timed_out = False
    try:
        stdout, stderr = proc.communicate(timeout=VERSION_PROBE_TIMEOUT)
    except subprocess.TimeoutExpired:
        timed_out = True
        print(f"  [probe] timeout {VERSION_PROBE_TIMEOUT}s, killing: {os.path.basename(exe)} {' '.join(map(str, argv))}")
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except OSError:
            pass
        try:
            stdout, stderr = proc.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            stdout, stderr = "", ""

    lines = [line.strip() for line in (stdout + "\n" + stderr).splitlines() if line.strip()]
    line = next((item for item in lines if re.search(r"\d", item)), lines[0] if lines else None)
    text = re.sub(r"\s+", " ", line).strip() if line else None
    if timed_out:
        status = "timeout"
        detail = f"killed after {VERSION_PROBE_TIMEOUT}s; partial output: {text}" if text else f"killed after {VERSION_PROBE_TIMEOUT}s; no output"
    elif not text:
        status = "no-output"
        detail = f"exit {proc.returncode} with no output"
    else:
        status = "ok"
        detail = ""
    return status, text, detail


def resolve_exe(specification: Dict[str, Any]) -> Optional[str]:
    explicit = expand_path(specification.get("path"))
    if explicit:
        return explicit
    command = specification.get("command")
    if command:
        found = shutil.which(command)
        if found:
            return found
    return None


def new_tool_record(specification: Dict[str, Any], probe_problems: List[Dict[str, str]]) -> Dict[str, Any]:
    kind = specification.get("kind", "executable")
    exe = resolve_exe(specification)
    present = bool(exe and os.path.exists(exe))
    version = specification.get("static_version")
    probe_status = "static" if version else "none"
    # Only probe tools that actually exist. A missing tool is a preflight
    # problem (which --force may bypass); it must not become a fatal probe
    # failure that aborts refresh even in force mode.
    if not version and present and exe and specification.get("args") and kind != "install-dir":
        probe_status, version, detail = probe_version(exe, specification["args"])
        if probe_status in ("timeout", "start-failed"):
            probe_problems.append(
                {
                    "kind": "probe",
                    "id": specification["id"],
                    "target": " ".join(str(item) for item in specification["args"]),
                    "detail": f"{probe_status}: {detail}",
                }
            )

    verify_parts: List[str] = []
    if specification.get("command"):
        verify_parts.append(specification["command"])
    elif exe:
        verify_parts.append(exe)
    verify_parts.extend(str(item) for item in specification.get("args", []))

    return {
        "id": specification["id"],
        "name": specification["name"],
        "category": specification["category"],
        "kind": kind,
        "status": "installed" if present else "missing",
        "version": version,
        "version_probe": probe_status,
        "static_version": specification.get("static_version"),
        "command": specification.get("command"),
        "path": exe,
        "args": specification.get("args", []),
        "verify": " ".join(verify_parts) if verify_parts else None,
        "source": specification.get("source", "unknown"),
        "last_verified": TODAY if present else None,
        "notes": specification.get("notes"),
        "tags": specification.get("tags", []),
    }


def attach_update_channels(tools: List[Dict[str, Any]], channels: Optional[Dict[str, Any]]) -> None:
    entries = (channels or {}).get("tools", {})
    for tool in tools:
        entry = entries.get(tool["id"])
        if not entry:
            tool["update_channel"] = "unrecorded"
            continue
        tool["update_channel"] = entry.get("channel")
        tool["update_package"] = entry.get("package")
        tool["update_check"] = entry.get("check")
        tool["update_command"] = entry.get("upgrade")
        tool["update_note"] = entry.get("note")


def invoke_preflight(specifications: Sequence[Dict[str, Any]], rea_cfg: Optional[Dict[str, Any]]) -> List[Dict[str, str]]:
    problems: List[Dict[str, str]] = []
    for specification in specifications:
        if specification.get("optional"):
            continue
        if specification.get("source") == "generated" or specification.get("kind") == "config":
            # Generated outputs are written by refresh; they may not exist yet.
            continue
        if specification.get("path"):
            target = expand_path(specification["path"])
            if not os.path.exists(target):
                problems.append({"kind": "tool", "id": specification["id"], "target": target})
        elif specification.get("command"):
            if not shutil.which(specification["command"]):
                problems.append({"kind": "tool", "id": specification["id"], "target": specification["command"]})

    for path in (OVERRIDES_PATH, CHANNELS_PATH, REA_ENV_PATH, SKILL_TEMPLATE_PATH, QUERY_TEMPLATE_PATH):
        if not path.exists():
            problems.append({"kind": "source", "id": path.name, "target": str(path)})

    if rea_cfg and rea_cfg.get("generate"):
        template = SRC / str(rea_cfg.get("template", ""))
        if not template.exists():
            problems.append({"kind": "template", "id": "rea-mcp-template", "target": str(template)})
    return problems


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def render_markdown(inventory: Dict[str, Any], manifest_path: Path) -> str:
    lines: List[str] = [
        "# Linux local toolchain inventory",
        "",
        f"Generated: {inventory['generated_at']}",
        f"Source of truth: `{manifest_path}`",
        "",
        "## How agents should use this",
        "",
    ]
    lines.extend(f"- {item}" for item in inventory.get("usage", []))
    lines.extend(["", "## Conventions", ""])

    conventions = inventory.get("conventions", {})
    if isinstance(conventions, dict):
        lines.extend(["| Key | Value |", "| --- | --- |"])
        for key, value in conventions.items():
            lines.append(f"| {cell(key)} | {cell(value)} |")
    else:
        lines.extend(f"- {cell(item)}" for item in conventions or [])

    lines.extend(["", "## Configuration facts", "", "| ID | Title | Value | Usage |", "| --- | --- | --- | --- |"])
    for fact in inventory.get("config_facts", []):
        lines.append(
            f"| {cell(fact.get('id'))} | {cell(fact.get('title'))} | "
            f"{cell(fact.get('value'))} | {cell(fact.get('usage'))} |"
        )

    env_facts = inventory.get("env_facts", {})
    if env_facts:
        lines.extend(["", "## Environment facts", "", "| Key | Value |", "| --- | --- |"])
        for key, value in env_facts.items():
            lines.append(f"| {cell(key)} | {cell(value)} |")

    project_dirs = inventory.get("project_dirs", {})
    if project_dirs:
        lines.extend(["", "## Project directories", "", "| Key | Value |", "| --- | --- |"])
        for key, value in project_dirs.items():
            lines.append(f"| {cell(key)} | {cell(value)} |")

    lines.extend(
        [
            "",
            "## Update channels (authoritative; never change install method)",
            "",
            "| ID | Channel | Package | Check | Upgrade command / note |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for tool in sorted(inventory.get("tools", []), key=lambda item: item["id"]):
        detail = tool.get("update_command") or tool.get("update_note")
        lines.append(
            f"| {tool['id']} | {cell(tool.get('update_channel'))} | {cell(tool.get('update_package'))} | "
            f"{cell(tool.get('update_check'))} | {cell(detail)} |"
        )

    lines.extend(["", "## Tools by category", ""])
    categories: Dict[str, List[Dict[str, Any]]] = {}
    for tool in inventory.get("tools", []):
        categories.setdefault(tool["category"], []).append(tool)
    for category in sorted(categories):
        lines.extend([f"### {category}", "", "| ID | Name | Version | Status | Path / command | Notes |", "| --- | --- | --- | --- | --- | --- |"])
        for tool in sorted(categories[category], key=lambda item: item["id"]):
            target = tool.get("path") or tool.get("command") or ""
            lines.append(
                f"| {tool['id']} | {cell(tool.get('name'))} | {cell(tool.get('version'))} | "
                f"{tool['status']} | `{cell(target)}` | {cell(tool.get('notes'))} |"
            )
        lines.append("")
    return "\n".join(lines) + "\n"


def render_template(template_path: Path, replacements: Dict[str, str]) -> str:
    text = template_path.read_text(encoding="utf-8")
    for key, value in replacements.items():
        text = text.replace("{{" + key + "}}", str(value))
    leftover = sorted(set(re.findall(r"\{\{[A-Za-z0-9_]+\}\}", text)))
    if leftover:
        raise RuntimeError(f"Unresolved skill template placeholders: {', '.join(leftover)}")
    return text


@dataclass
class GeneratedFile:
    label: str
    path: Path
    text: str
    backup: bool = False
    mode: Optional[int] = None


@dataclass
class Bundle:
    preflight: List[Dict[str, str]] = field(default_factory=list)
    fatal: List[Dict[str, str]] = field(default_factory=list)
    files: List[GeneratedFile] = field(default_factory=list)
    inventory: Dict[str, Any] = field(default_factory=dict)


def get_rea_wrapper_plan(tools: Sequence[Dict[str, Any]], rea_cfg: Optional[Dict[str, Any]]) -> Optional[GeneratedFile]:
    if not rea_cfg:
        return None
    if not rea_cfg.get("generate"):
        print("REA wrapper: generation disabled in rea-env.json; skipped.")
        return None
    template_path = SRC / str(rea_cfg.get("template", "rea-mcp-template.sh"))
    if not template_path.exists():
        raise RuntimeError(f"Missing REA wrapper template: {template_path}")

    tool_map = {tool["id"]: tool for tool in tools}
    text = template_path.read_text(encoding="utf-8").replace("\r\n", "\n")

    for mapping in rea_cfg.get("env_map", []):
        name = mapping["env"]
        tool = tool_map.get(mapping.get("tool"))
        placeholder = "{{" + name + "}}"
        if tool and tool.get("status") == "installed" and tool.get("path"):
            value = tool["path"]
            for _ in range(int(mapping.get("levels", 0) or 0)):
                value = os.path.dirname(value)
            text = text.replace(placeholder, os.path.normpath(value))
        else:
            text = text.replace(f'export {name}="{placeholder}"', f'# export {name}=""')

    launch_tool = tool_map.get(rea_cfg.get("launch_tool", "npx"))
    launch_path = launch_tool["path"] if launch_tool and launch_tool.get("status") == "installed" else "npx"
    node_tool = tool_map.get("node")
    node_path = node_tool["path"] if node_tool and node_tool.get("status") == "installed" else ""
    node_bin = os.path.dirname(node_path) if node_path else (
        os.path.dirname(launch_path) if launch_path != "npx" else ""
    )
    text = text.replace("{{REA_NPX}}", launch_path)
    if node_bin:
        text = text.replace("{{REA_NODE_BIN}}", node_bin)
    else:
        text = text.replace('export PATH="{{REA_NODE_BIN}}:$PATH"', "# export PATH=")

    leftover = sorted(set(re.findall(r"\{\{[A-Za-z0-9_]+\}\}", text)))
    if leftover:
        raise RuntimeError(f"Unresolved REA wrapper placeholders: {', '.join(leftover)}")
    if text.startswith("\ufeff") or "\r" in text:
        raise RuntimeError("Generated REA wrapper must be UTF-8 without BOM with LF line endings")
    expected_launch = str(rea_cfg.get("expected_launch", "-y rea-agents@latest mcp"))
    if expected_launch not in text:
        raise RuntimeError(f"Generated REA wrapper does not contain expected launch: {expected_launch}")

    # Parse the generated wrapper before it is allowed to replace the live one.
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".sh", delete=False) as handle:
        handle.write(text)
        temp_name = handle.name
    try:
        parsed = subprocess.run(["bash", "-n", temp_name], capture_output=True, text=True)
        if parsed.returncode != 0:
            raise RuntimeError(f"Generated REA wrapper is not valid bash: {parsed.stderr.strip()}")
    finally:
        try:
            os.unlink(temp_name)
        except OSError:
            pass

    wrapper_path = expand_path(rea_cfg.get("wrapper_path"))
    if not wrapper_path:
        raise RuntimeError("rea-env.json has no wrapper_path")
    return GeneratedFile(
        label="REA wrapper",
        path=Path(wrapper_path),
        text=text,
        backup=bool(rea_cfg.get("backup_existing", True)),
        mode=0o755,
    )


def build_bundle(skill_dir: Path) -> Bundle:
    if not OVERRIDES_PATH.exists():
        raise RuntimeError(f"Missing overrides file: {OVERRIDES_PATH}")
    overrides = load_json(OVERRIDES_PATH)
    prepare_path(overrides)
    channels = load_json(CHANNELS_PATH) if CHANNELS_PATH.exists() else None
    rea_cfg = load_json(REA_ENV_PATH) if REA_ENV_PATH.exists() else None

    preflight = invoke_preflight(SPECS, rea_cfg)
    probe_problems: List[Dict[str, str]] = []
    tools = [new_tool_record(item, probe_problems) for item in SPECS]
    attach_update_channels(tools, channels)

    categories: Dict[str, int] = {}
    for tool in tools:
        categories[tool["category"]] = categories.get(tool["category"], 0) + 1

    manifest_path = skill_dir / "inventory.json"
    markdown_path = skill_dir / "inventory.md"
    query_path = skill_dir / "query.sh"
    skill_path = skill_dir / "SKILL.md"

    inventory: Dict[str, Any] = {
        "schema_version": 1,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "generated_by": overrides.get("generated_by", "manual; merged by toolchain.sh refresh"),
        "skill_id": overrides.get("skill_id", "local-toolchain-linux"),
        "scope": overrides.get("scope", ""),
        "host": {
            "os": "linux",
            "hostname": os.uname().nodename,
            "shell": "bash",
            "tool_root": overrides.get("tool_root", expand_path("~/code-tools")),
            "last_verified": TODAY,
        },
        "usage": [
            "Read inventory.json in this skill directory before claiming a tool is missing or starting a full filesystem scan.",
            "Use the generated local-toolchain-linux skill as the agent-facing entry point.",
            "AI queries use query.sh in this skill directory only; the source directory is not needed.",
            f"Query with: bash {query_path} find <query>",
            f"Show configuration with: bash {query_path} config",
            f"Check core tools with: bash {query_path} doctor",
            "Update channels are authoritative in update_channels and each tool's update_* fields. Never update a tool through a different channel or change its install method.",
            "This manifest is generated; do not hand-edit it. Regeneration is a maintainer task.",
        ],
        "conventions": overrides.get("conventions", {}),
        "config_facts": overrides.get("config_facts", []),
        "env_facts": overrides.get("env_facts", {}),
        "project_dirs": overrides.get("project_dirs", {}),
        "path_roots": overrides.get("path_roots", []),
        "update_channels": channels,
        "tools": tools,
        "summary": {
            "total": len(tools),
            "installed": sum(1 for tool in tools if tool["status"] == "installed"),
            "missing": sum(1 for tool in tools if tool["status"] == "missing"),
            "categories": categories,
        },
    }

    if not SKILL_TEMPLATE_PATH.exists():
        raise RuntimeError(f"Missing skill template: {SKILL_TEMPLATE_PATH}")
    if not QUERY_TEMPLATE_PATH.exists():
        raise RuntimeError(f"Missing query template: {QUERY_TEMPLATE_PATH}")

    files: List[GeneratedFile] = [
        GeneratedFile("inventory", manifest_path, json.dumps(inventory, ensure_ascii=False, indent=2) + "\n"),
        GeneratedFile("inventory markdown", markdown_path, render_markdown(inventory, manifest_path)),
        GeneratedFile("query", query_path, QUERY_TEMPLATE_PATH.read_text(encoding="utf-8"), mode=0o755),
    ]

    skill_text = render_template(
        SKILL_TEMPLATE_PATH,
        {
            "MANIFEST_PATH": manifest_path,
            "MARKDOWN_PATH": markdown_path,
            "QUERY_PATH": query_path,
            "SOURCE_DIR": SRC,
            "RUN_HINT": RUN_HINT,
            "SKILL_ID": inventory["skill_id"],
        },
    )
    files.append(GeneratedFile("SKILL.md", skill_path, skill_text))

    wrapper_plan = get_rea_wrapper_plan(tools, rea_cfg)
    if wrapper_plan:
        files.append(wrapper_plan)

    return Bundle(preflight=preflight, fatal=probe_problems, files=files, inventory=inventory)


def write_bundle(bundle: Bundle) -> None:
    staged: List[Tuple[Path, Path, GeneratedFile]] = []
    try:
        for generated in bundle.files:
            generated.path.parent.mkdir(parents=True, exist_ok=True)
            if generated.backup and generated.path.exists():
                shutil.copy2(generated.path, str(generated.path) + ".bak")
            temp = generated.path.with_name(f"{generated.path.name}.tmp-{os.getpid()}")
            temp.write_text(generated.text, encoding="utf-8")
            if generated.mode is not None:
                os.chmod(temp, generated.mode)
            staged.append((temp, generated.path, generated))
        for temp, target, generated in staged:
            os.replace(temp, target)
            if generated.mode is not None:
                os.chmod(target, generated.mode)
            print(f"Refreshed: {target}")
    except Exception:
        for temp, _, _ in staged:
            try:
                temp.unlink()
            except OSError:
                pass
        raise
    summary = bundle.inventory.get("summary", {})
    print(f"Tools: {summary.get('installed', 0)} installed, {summary.get('missing', 0)} missing, {summary.get('total', 0)} total")


def format_problems(preflight: Sequence[Dict[str, str]], fatal: Sequence[Dict[str, str]]) -> str:
    parts: List[str] = []
    for problem in preflight:
        parts.append(f"preflight {problem['id']}: {problem['target']}")
    for problem in fatal:
        parts.append(f"{problem['kind']} {problem['id']}: {problem['detail']}")
    return "; ".join(parts)


def refresh_inventory(skill_dir: Path, force: bool = False) -> bool:
    try:
        bundle = build_bundle(skill_dir)
    except Exception as exc:  # noqa: BLE001 - report any rendering/probe failure
        print(f"Refresh aborted; nothing was written. {exc}")
        return False
    if bundle.preflight and not force:
        print(f"Refresh aborted; nothing was written. {format_problems(bundle.preflight, [])}")
        return False
    if bundle.fatal:
        print(f"Refresh aborted; nothing was written. {format_problems([], bundle.fatal)}")
        return False
    write_bundle(bundle)
    return True


def get_inventory(skill_dir: Path, force: bool = False) -> Dict[str, Any]:
    manifest = skill_dir / "inventory.json"
    if not manifest.exists():
        if not refresh_inventory(skill_dir, force=force):
            raise SystemExit(2)
    return load_json(manifest)


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def show_tool_table(tools: Iterable[Dict[str, Any]]) -> None:
    rows = sorted(tools, key=lambda item: (item.get("category", ""), item.get("id", "")))
    if not rows:
        print("No matching tools.")
        return
    print(f"{'ID':20} {'CATEGORY':18} {'VERSION':40} {'STATUS':10} PATH")
    for tool in rows:
        print(
            f"{tool['id']:20} {tool.get('category', ''):18} "
            f"{str(tool.get('version') or '')[:40]:40} {tool['status']:10} {tool.get('path') or tool.get('command') or ''}"
        )


def cmd_list(inventory: Dict[str, Any], json_output: bool) -> int:
    if json_output:
        print(json.dumps(inventory.get("tools", []), ensure_ascii=False, indent=2))
        return 0
    print(f"Inventory: {inventory.get('summary', {}).get('total', 0)} tools | generated {inventory.get('generated_at')}")
    show_tool_table(inventory.get("tools", []))
    return 0


def cmd_find(inventory: Dict[str, Any], query: str, json_output: bool) -> int:
    if not query:
        print(f"Usage: {RUN_HINT} find <query>")
        return 0
    needle = query.lower()
    matches: List[Dict[str, Any]] = []
    for tool in inventory.get("tools", []):
        haystack = " ".join(
            str(part)
            for part in [
                tool.get("id"),
                tool.get("name"),
                tool.get("category"),
                tool.get("command"),
                tool.get("path"),
                tool.get("notes"),
                tool.get("update_channel"),
                tool.get("update_note"),
                " ".join(tool.get("tags", [])),
            ]
            if part
        ).lower()
        if needle in haystack:
            matches.append(tool)
    if json_output:
        print(json.dumps(matches, ensure_ascii=False, indent=2))
        return 0
    print(f"Matches for '{query}': {len(matches)}")
    show_tool_table(matches)
    return 0


def cmd_config(inventory: Dict[str, Any], json_output: bool) -> int:
    facts = inventory.get("config_facts", [])
    if json_output:
        print(json.dumps(facts, ensure_ascii=False, indent=2))
        return 0
    if facts:
        print(f"{'ID':28} {'TITLE':34} VALUE")
        for fact in facts:
            print(f"{fact.get('id', ''):28} {str(fact.get('title', ''))[:34]:34} {fact.get('value', '')}")
    else:
        print("No config facts recorded.")
    print("\nConventions:")
    conventions = inventory.get("conventions", {})
    if isinstance(conventions, dict):
        for key, value in conventions.items():
            print(f" - {key}: {value}")
    else:
        for item in conventions:
            print(f" - {item}")
    print("\nEnv facts:")
    for key, value in inventory.get("env_facts", {}).items():
        print(f" {key} = {value}")
    print("\nProject dirs:")
    for key, value in inventory.get("project_dirs", {}).items():
        print(f" {key} = {value}")
    return 0


def cmd_doctor(inventory: Dict[str, Any], json_output: bool) -> int:
    required = [
        "python3", "uv", "node", "npm", "npx", "pnpm", "git", "gh", "opencode",
        "java", "javac", "adb", "sdkmanager", "apktool", "jadx", "jadx-headless-mcp",
        "ghidra", "rizin", "tshark", "capinfos", "objdump", "wabt", "ilspycmd",
        "dotnet", "chrome", "rea-mcp", "rea-skill", "jq", "curl", "wget", "unzip",
        "zip", "tar",
    ]
    tool_map = {tool["id"]: tool for tool in inventory.get("tools", [])}
    results: List[Dict[str, Any]] = []
    problems = 0
    for tool_id in required:
        tool = tool_map.get(tool_id)
        if not tool or tool.get("status") != "installed":
            results.append({"id": tool_id, "status": "missing"})
            problems += 1
        else:
            results.append({"id": tool_id, "status": "ok", "version": tool.get("version")})
    if json_output:
        print(json.dumps({"problems": problems, "results": results}, ensure_ascii=False, indent=2))
        return 1 if problems else 0
    for result in results:
        if result["status"] == "missing":
            print(f"MISSING  {result['id']}")
        else:
            print(f"OK       {result['id']}  {result.get('version')}")
    print("")
    print(f"Doctor: {problems} problem(s). Missing entries may be optional on this host.")
    return 1 if problems else 0


def cmd_summary(inventory: Dict[str, Any], json_output: bool) -> int:
    payload = {
        "summary": inventory.get("summary", {}),
        "generated_at": inventory.get("generated_at"),
        "scope": inventory.get("scope", ""),
        "skill_id": inventory.get("skill_id", ""),
    }
    if json_output:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_preflight() -> int:
    if not OVERRIDES_PATH.exists():
        print(f"Preflight FAILED: missing overrides file: {OVERRIDES_PATH}")
        return 2
    overrides = load_json(OVERRIDES_PATH)
    prepare_path(overrides)
    rea_cfg = load_json(REA_ENV_PATH) if REA_ENV_PATH.exists() else None
    problems = invoke_preflight(SPECS, rea_cfg)
    if not problems:
        print(f"Preflight: OK ({len(SPECS)} tool specs, all required paths present)")
        return 0
    print(f"Preflight FAILED: {len(problems)} problem(s); nothing was written.")
    for problem in problems:
        print(f"  [{problem['kind']}] {problem['id']} -> {problem['target']}")
    return 2


def cmd_refresh(skill_dir: Path, force: bool) -> int:
    print("== Preflight and probe (no files written yet) ==")
    try:
        bundle = build_bundle(skill_dir)
    except Exception as exc:  # noqa: BLE001
        print(f"Refresh ABORTED; nothing was written. {exc}")
        return 2

    if bundle.preflight and not force:
        print(f"Preflight FAILED: {len(bundle.preflight)} problem(s); nothing was written.")
        for problem in bundle.preflight:
            print(f"  [{problem['kind']}] {problem['id']} -> {problem['target']}")
        print("Fix the paths above, then run refresh again. Use --force to ignore preflight problems only.")
        return 2
    if bundle.preflight:
        print(f"Preflight: {len(bundle.preflight)} problem(s) ignored (--force).")
        for problem in bundle.preflight:
            print(f"  [{problem['kind']}] {problem['id']} -> {problem['target']}")
    else:
        print("Preflight: OK (all tool paths and source files present)")

    if bundle.fatal:
        print(f"Refresh ABORTED: {len(bundle.fatal)} probe/generate problem(s); nothing was written.")
        for problem in bundle.fatal:
            print(f"  [{problem['kind']}] {problem['id']} -> {problem['detail']}")
        print("A version probe timed out or failed to start, or generated content failed its self-check. --force does not override this.")
        return 2

    print("== Write inventory and skill ==")
    write_bundle(bundle)
    return 0


def rea_check_results(
    inventory: Dict[str, Any], wrapper: str, rea_cfg: Dict[str, Any]
) -> List[Dict[str, str]]:
    results: List[Dict[str, str]] = []

    def add(level: str, check: str, message: str) -> None:
        results.append({"level": level, "check": check, "message": message})

    wrapper_path = Path(wrapper)
    if not wrapper_path.exists():
        add("ERROR", "wrapper", f"Wrapper not found: {wrapper}")
        return results

    raw = wrapper_path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        add("ERROR", "encoding", "Wrapper has a UTF-8 BOM; expected plain UTF-8")
    else:
        add("OK", "encoding", "No BOM (UTF-8 expected)")
    text = raw.decode("utf-8", errors="replace")
    if "\r\n" in text:
        add("WARN", "line-endings", "Found CRLF line endings; expected LF")
    else:
        add("OK", "line-endings", "LF")

    first_line = text.splitlines()[0] if text.splitlines() else ""
    if first_line.startswith("#!") and "bash" in first_line:
        add("OK", "shebang", first_line)
    else:
        add("ERROR", "shebang", f"Expected a bash shebang, got: {first_line or '(empty)'}")

    if os.access(wrapper, os.X_OK):
        add("OK", "executable", "Wrapper is executable")
    else:
        add("ERROR", "executable", "Wrapper is not executable (chmod +x)")

    tool_map = {tool["id"]: tool for tool in inventory.get("tools", [])}
    expected_launch = str(rea_cfg.get("expected_launch", "-y rea-agents@latest mcp"))
    active_lines = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
    if any(expected_launch in line for line in active_lines):
        add("OK", "launch", expected_launch)
    else:
        add("ERROR", "launch", f"Expected launch command not found: {expected_launch}")

    launch_tool = tool_map.get(rea_cfg.get("launch_tool", "npx"))
    if launch_tool and launch_tool.get("status") == "installed" and launch_tool.get("path"):
        if f'exec "{launch_tool["path"]}"' in text or f"exec {launch_tool['path']}" in text:
            add("OK", "launch-tool", f"npx -> {launch_tool['path']}")
        else:
            add("ERROR", "launch-tool", f"Wrapper does not exec {launch_tool['path']}")
    else:
        add("WARN", "launch-tool", "Inventory has no installed npx record")

    node_tool = tool_map.get("node")
    if node_tool and node_tool.get("status") == "installed" and node_tool.get("path"):
        node_bin = os.path.dirname(node_tool["path"])
        if f'export PATH="{node_bin}:$PATH"' in text:
            add("OK", "node-path", f"PATH includes {node_bin}")
        else:
            add("ERROR", "node-path", f"Wrapper PATH does not prepend {node_bin}")
    else:
        add("WARN", "node-path", "Inventory has no installed node record")

    active: Dict[str, str] = {}
    commented: Dict[str, str] = {}
    for line in text.splitlines():
        active_match = re.match(r'^\s*export\s+([A-Za-z_][A-Za-z0-9_]*)="(.*)"\s*$', line)
        commented_match = re.match(r'^\s*#\s*export\s+([A-Za-z_][A-Za-z0-9_]*)="(.*)"\s*$', line)
        if active_match:
            active[active_match.group(1)] = active_match.group(2)
        elif commented_match:
            commented[commented_match.group(1)] = commented_match.group(2)

    for mapping in rea_cfg.get("env_map", []):
        name = mapping["env"]
        tool = tool_map.get(mapping.get("tool"))
        if not tool:
            add("ERROR", name, f"Mapping references unknown tool id '{mapping.get('tool')}'")
            continue
        active_value = active.get(name)
        comment_value = commented.get(name)

        if active_value is not None:
            if tool.get("status") != "installed":
                add("ERROR", name, f"{mapping['tool']} is not installed in the inventory")
                continue
            if not os.path.exists(expand_path(active_value) or ""):
                add("ERROR", name, f"Path does not exist: {active_value}")
                continue
            matched = (
                path_at_least_equal(active_value, tool["path"])
                if mapping.get("kind") == "ancestor"
                else path_exactly_equal(active_value, tool["path"])
            )
            if matched:
                add("OK", name, f"{mapping['tool']} -> {tool.get('version') or tool['path']}")
            else:
                add("ERROR", name, f"Points to '{active_value}' but {mapping['tool']} is at '{tool['path']}'")
        elif comment_value is not None:
            if tool.get("status") == "installed":
                add("WARN", name, f"{mapping['tool']} is installed but still a commented placeholder ({tool.get('path')})")
            else:
                add("OK", name, f"Commented placeholder is correct; {mapping['tool']} is not installed")
        else:
            add("ERROR", name, "Missing: neither an active export nor a commented placeholder")

    return results


def cmd_rea_check(skill_dir: Path, json_output: bool, wrapper_override: Optional[str]) -> int:
    if not REA_ENV_PATH.exists():
        print(f"Missing REA check config: {REA_ENV_PATH}")
        return 2
    rea_cfg = load_json(REA_ENV_PATH)
    wrapper = expand_path(wrapper_override) or expand_path(rea_cfg.get("wrapper_path"))
    if not wrapper:
        print("rea-env.json has no wrapper_path")
        return 2
    inventory = get_inventory(skill_dir)
    results = rea_check_results(inventory, wrapper, rea_cfg)

    if json_output:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        for result in results:
            print(f"{result['level']:5} {result['check']:22} {result['message']}")
        print("")
        errors = sum(1 for result in results if result["level"] == "ERROR")
        warnings = sum(1 for result in results if result["level"] == "WARN")
        ok = sum(1 for result in results if result["level"] == "OK")
        print(f"REA check: {errors} error(s), {warnings} warning(s), {ok} OK")
    return 1 if any(result["level"] in ("ERROR", "WARN") for result in results) else 0


def cmd_help() -> int:
    print(
        f"""Usage:
  {RUN_HINT} list             List all tools
  {RUN_HINT} find <query>     Filter by id/name/category/path/tag/notes
  {RUN_HINT} config           Show important machine-specific configuration
  {RUN_HINT} doctor           Check core tools
  {RUN_HINT} summary          Show summary JSON
  {RUN_HINT} preflight        Check every tool path and source file without writing anything
  {RUN_HINT} rea-check        Read-only validation of rea-mcp against the inventory
  {RUN_HINT} refresh          Preflight + probe + render everything in memory, then write only if every check passed
  {RUN_HINT} raw              Output full JSON manifest
  {RUN_HINT} md               Output Markdown mirror
  {RUN_HINT} help             Show this help

Add --json to list/find/config/doctor/summary/rea-check for JSON output.
refresh is two-phase: nothing is written unless preflight, every version probe and every generated file's self-check all pass; probe timeouts or start failures abort without touching existing files. --force only bypasses preflight problems (missing paths/source files), never probe or generate failures.
Add --output-dir <path> to write generated files elsewhere; the default is the skill directory in overrides.json.
Add --wrapper <path> to rea-check a copy instead of the live rea-mcp wrapper."""
    )
    return 0


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def parse_args(argv: Sequence[str]) -> Tuple[str, str, Dict[str, Any]]:
    options: Dict[str, Any] = {"json": False, "force": False, "output_dir": None, "wrapper": None}
    positional: List[str] = []
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg in ("--json", "-json", "-Json"):
            options["json"] = True
        elif arg in ("--force", "-force", "-Force"):
            options["force"] = True
        elif arg in ("--help", "-h"):
            positional.insert(0, "help")
        elif arg.startswith("--output-dir="):
            options["output_dir"] = arg.split("=", 1)[1]
        elif arg.startswith("--wrapper="):
            options["wrapper"] = arg.split("=", 1)[1]
        elif arg in ("--output-dir", "--outputdirectory", "-OutputDirectory"):
            index += 1
            if index >= len(argv):
                fail(f"Missing value for {arg}")
            options["output_dir"] = argv[index]
        elif arg in ("--wrapper", "--wrapper-path", "-WrapperPath"):
            index += 1
            if index >= len(argv):
                fail(f"Missing value for {arg}")
            options["wrapper"] = argv[index]
        elif arg.startswith("-"):
            fail(f"Unknown option: {arg}")
        else:
            positional.append(arg)
        index += 1

    command = positional[0] if positional else "help"
    query = positional[1] if len(positional) > 1 else ""
    return command, query, options


def main(argv: Sequence[str]) -> int:
    command, query, options = parse_args(argv)

    overrides = load_json(OVERRIDES_PATH) if OVERRIDES_PATH.exists() else {}
    prepare_path(overrides)
    default_skill_dir = expand_path(overrides.get("generated_skill_dir", "~/.agents/skills/local-toolchain-linux"))
    skill_dir = Path(expand_path(options["output_dir"]) or default_skill_dir or "~/.agents/skills/local-toolchain-linux")

    if command in ("help",):
        return cmd_help()
    if command == "preflight":
        return cmd_preflight()
    if command == "refresh":
        return cmd_refresh(skill_dir, bool(options["force"]))
    if command == "rea-check":
        return cmd_rea_check(skill_dir, bool(options["json"]), options["wrapper"])

    if command == "list":
        return cmd_list(get_inventory(skill_dir, bool(options["force"])), bool(options["json"]))
    if command == "find":
        return cmd_find(get_inventory(skill_dir, bool(options["force"])), query, bool(options["json"]))
    if command == "config":
        return cmd_config(get_inventory(skill_dir, bool(options["force"])), bool(options["json"]))
    if command == "doctor":
        return cmd_doctor(get_inventory(skill_dir, bool(options["force"])), bool(options["json"]))
    if command == "summary":
        return cmd_summary(get_inventory(skill_dir, bool(options["force"])), bool(options["json"]))
    if command == "raw":
        print(json.dumps(get_inventory(skill_dir, bool(options["force"])), ensure_ascii=False, indent=2))
        return 0
    if command == "md":
        inventory = get_inventory(skill_dir, bool(options["force"]))
        markdown = skill_dir / "inventory.md"
        if not markdown.exists():
            if not refresh_inventory(skill_dir, force=bool(options["force"])):
                return 2
        print(markdown.read_text(encoding="utf-8"), end="")
        _ = inventory
        return 0

    print(f"Unknown command: {command}")
    return cmd_help() or 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
