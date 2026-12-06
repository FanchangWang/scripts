# Linux toolchain project instructions

- This directory contains **source only**. Generated files belong in the Linux skill directory: `~/.agents/skills/local-toolchain-linux/`.
- Run scripts with `bash`; no PowerShell on Linux.
- `setup.sh` installs/upgrades tools into `$HOME/.local` and `$HOME/code-tools` (user-space, no sudo); re-running it updates Node 26.x, Temurin JDK 25, GitHub CLI, Android cmdline-tools, global npm, and pnpm. `rea-setup.sh` installs/upgrades the free REA tools (including Chrome for Testing) and finishes by running `toolchain.sh refresh --force`.
- `toolchain.sh` is the bash entry point; all logic lives in `toolchain.py` and needs only `python3` (3.8+).
- `overrides.json` holds durable conventions/config facts (PATH roots, SDK roots, proxy, generated skill directory).
- `update-channels.json` is authoritative for install/update channels. The per-tool `source` field in `toolchain.py` may be stale; never use it to decide how to update a tool.
- `rea-env.json` holds the REA wrapper generation/validation config. `refresh` renders `~/.local/bin/rea-mcp` from `rea-mcp-template.sh` using the current inventory; `rea-check` only validates it read-only.
- `query-template.sh` holds the AI-facing `query.sh` generated into the skill. `skill-template.md` holds the generated `SKILL.md` wording and placeholders.
- `refresh` is two-phase: preflight + version probes + rendering all happen first, and files are written only if every check passes. A probe timeout/start failure or a failed self-check aborts with exit 2 and zero writes; `--force` only bypasses preflight problems (missing paths/source files), never probe or generate failures.
- AI agents must use only the generated skill directory (`query.sh`, `inventory.json`, `inventory.md`, `SKILL.md`); this source directory is for maintainers.
- Do not hand-edit generated files in the skill directory or `~/.local/bin/rea-mcp`; regenerate them from here.
- The canonical source is this repo checkout; run the generator here. Do **not** copy it to `~/code-tools/toolchain` (deprecated). Generated output goes directly to `~/.agents/skills/local-toolchain-linux/`, and the wrapper to `~/.local/bin/rea-mcp`.
- When transferring from Windows, use `scp -r` into the repo checkout and run `sed -i 's/\r$//'` on `*.sh` before executing. All generated files stay LF and UTF-8 without BOM.
