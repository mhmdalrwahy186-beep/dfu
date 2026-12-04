# Claude Code Optimizer for Windows

Cuts Claude Code token use, adds a **free local-AI mode** (Ollama), and gives one-word commands to switch modes.
Every change asks first, is backed up, and can be undone with `ccrestore`. No step needs administrator rights.

## Install (on your Windows PC)

```powershell
cd <this repo>\claude-optimizer
powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-ClaudeOptimizer.ps1
```

Options: `-ConfigOnly` (no tool installs), `-SkipOllama`, `-SkipRtk`, `-SkipRouter`, `-Model <ollama-tag>`, `-Yes` (accept all prompts except the optional router).
`-ExecutionPolicy Bypass` applies to that one process only; your system policy is not changed.

What it does, in order:

| Step | Action | Asks first |
|---|---|---|
| 1 Analysis | Windows, CPU, RAM, GPU/VRAM, disks, versions of claude/node/npm/git/python/pwsh/winget/ollama/rtk/ccr, Claude config (size of CLAUDE.md, MCP servers, transcripts). Secrets are reported only as set/not set. | read-only |
| 2 Backup | `settings.json`, `CLAUDE.md`, `agents/`, `skills/`, user PATH → `%USERPROFILE%\.claude-optimizer\backups\` | automatic |
| 3 Config | Merges `config/settings.optimized.json`, adds a marked block from `config/CLAUDE.md`, installs 8 skills + 7 agents | yes, each |
| 4 Local AI | Installs Ollama (winget, per-user), picks a model for your hardware, pulls it, creates a `-cc` variant with a large enough context window, tests speed and tool calling | yes |
| 5 RTK | Installs RTK (winget) and runs `rtk init -g` | yes |
| 6 Router | Optionally installs Claude Code Router (npm) | yes, never auto-accepted |
| 7 Commands | Creates the commands below in `%USERPROFILE%\.claude-optimizer\bin` and adds it to your user PATH | yes |
| 8 Report | `%USERPROFILE%\.claude-optimizer\reports\install-*.md` | — |

## Commands (open a new terminal after install)

| Command | What it does |
|---|---|
| `cco` | Claude Code on your **subscription**, token-saving session settings. `cco -Model opus`, `cco -Model haiku`, `cco -Effort low`, `cco -c` (continue) |
| `ccl` | Claude Code on the **free local model** (offline, no Anthropic usage). `ccl -Model qwen3:14b`, `ccl -OllamaLaunch` |
| `ccm` | Show/switch default model and effort: `ccm sonnet`, `ccm opus`, `ccm opusplan`, `ccm -Effort high`, `ccm -Local qwen3-coder:30b` |
| `ccu` | Token usage from local transcripts by day/model/project: `ccu -Days 30 -ByProject`. Limits/reset times: `/usage` inside Claude Code |
| `ccask` | One-off question to the local model: `ccask "regex for ISO dates"`, `type err.log \| ccask "cause?"` |
| `cctest` | Re-test local model speed and tool calling |
| `ccrouter` | Claude Code through Claude Code Router; `ccrouter -Ui` to configure |
| `ccupdate` | Update Claude Code, Ollama, RTK, router, local model (asks per tool) |
| `ccreport` | Re-run the system analysis |
| `ccrestore` | Restore the original configuration (`-Latest`, `-List`, `-RemoveLaunchers`) |

Inside a session: `/model`, `/effort`, `/context`, `/compact <focus>`, `/clear`, `/usage`.

## How usage is reduced

- **Deny rules** stop reads of `node_modules`, build output, caches, `.git` objects, minified files, source maps, logs and secret files (`.env`, keys) in every project.
- **Concise global CLAUDE.md** (~450 tokens, sent every turn): targeted reads, no rescans, reuse code, targeted edits, narrow tests, short answers.
- **Sonnet by default, medium effort**; Opus only on demand (`cco -Model opus` or the `architect` agent).
- **Subagents keep noise out of the main context**: `scout` (Haiku) finds code, `test-runner` (Haiku) runs tests and returns only failures, `project-analyst` (Haiku) maps repos.
- **Output caps**: Bash output 20k chars (default 30k), MCP output 15k tokens; auto-compact at 80% of the window.
- **RTK** compresses command output (git, test runners, ls) before it reaches the model.
- **Local model** for simple work costs nothing against your plan.

## Skills and agents

Skills (`~/.claude/skills`): `token-saver`, `context-manager`, `lean-debug`, `lean-review`, `project-map`, `security-audit`, `lean-codegen`, `usage-monitor`. Claude loads them when relevant, or call them as `/token-saver` etc. Names avoid the built-in `/code-review` and `/security-review`.

Agents (`~/.claude/agents`), by model tier:

| Agent | Model | Purpose |
|---|---|---|
| scout | haiku | read-only "where is X" answers |
| test-runner | haiku | runs narrow tests, returns failures only |
| project-analyst | haiku | compact repo map |
| debugger | sonnet | root-cause and minimal fix |
| reviewer | sonnet | diff review, actionable findings only |
| security-auditor | sonnet | input-to-sink security review |
| architect | opus | hard design/debugging plans only |

In local mode (`ccl`) every tier maps to the local model.

## Local model choice

`config/models.json` maps hardware to models. "Effective memory" is the VRAM of a discrete GPU (6 GB or more), otherwise RAM minus 8 GB (CPU inference):

| Effective memory | Tried in order | Context |
|---|---|---|
| < 6 GB | qwen2.5-coder:3b, :1.5b (`ccask` only; too small for agent work) | 32k |
| 6–10 GB | qwen3:8b, qwen2.5-coder:7b | 32k |
| 10–22 GB | gpt-oss:20b, qwen3:14b, qwen2.5-coder:14b | 32k |
| ≥ 22 GB | qwen3-coder:30b, devstral:24b, gpt-oss:20b | 64k |

If a tag no longer exists, the next one is tried. Check current tags at <https://ollama.com/library> and edit the file or pass `-Model`.
Realistic expectations: local models are good for explanations, boilerplate, small edits and scripts. They are clearly weaker than Sonnet/Opus at multi-file agentic work. Use `cco` for that.

## Compatibility notes

- **Ollama ≥ 0.14.0** is required: it serves the Anthropic Messages API that Claude Code uses (`ANTHROPIC_BASE_URL=http://localhost:11434`). It does not support prompt caching, token counting or `tool_choice`, so local sessions re-process context each turn (slower, but free).
- **Claude Code Router v3** is configured in its web UI (`ccrouter -Ui`) and stores config in SQLite, not a JSON file, so the installer cannot script its routes. Setup: *Providers → Add Provider →* Ollama, base URL `http://127.0.0.1:11434/v1`, any API key, add your model. Then point the *Claude Code* profile's model (and haiku/sonnet/opus slots) at it. CCR needs Node.js 22+ and may edit `~/.claude/settings.json` (covered by the backup).
  **Mixing your Claude subscription and local models in one session is not supported**: routing the subscription login through a third-party proxy is not allowed, and Anthropic API keys are paid. So the split is: `cco` uses the official Claude models (Haiku/Sonnet/Opus tiers via `/model` and agents), and `ccl`/`ccrouter` use free local models. In most cases CCR adds nothing over `ccl`.
- **RTK on native Windows**: the hook runs through Git Bash (install Git for Windows). Some users report `rtk init -g` only writes CLAUDE.md instructions on Windows and registers no hook ([rtk-ai/rtk#671](https://github.com/rtk-ai/rtk/discussions/671)). The installer detects this. RTK then still helps when Claude prefixes commands with `rtk` (e.g. `rtk git status`), which its CLAUDE.md instructions ask for. Check with `rtk gain`. If `rtk gain` is unknown, a different tool named rtk is installed.
- `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` in `settings.json` is reported not to take effect in some versions, so `cco` also sets it for the process.
- `DISABLE_NON_ESSENTIAL_MODEL_CALLS` and `MAX_MCP_OUTPUT_TOKENS` are older documented variables; if your version ignores them, they are harmless.
- Launch-command arguments: `-Model`/`-Effort` are handled by the script; anything else is passed to `claude`. Use `-Model` rather than `--model`.

## Safety

- Credentials are never read, copied or printed. The system report shows only whether `ANTHROPIC_API_KEY` / `ANTHROPIC_AUTH_TOKEN` are set.
- Local mode changes environment variables only inside the launched process; your normal `claude` is unaffected.
- No billing, subscription or limit settings are touched. Only free tools are installed (Ollama, RTK, Claude Code Router, open-weight models).
- Projects are never modified or deleted. `ccrestore` keeps your current files as `*.before-restore`.

## Sources checked

- Claude Code settings, env vars, subagents, skills: <https://code.claude.com/docs/en/settings>, <https://code.claude.com/docs/en/env-vars>, <https://code.claude.com/docs/en/sub-agents>, <https://code.claude.com/docs/en/skills>
- Ollama + Claude Code: <https://github.com/ollama/ollama/blob/main/docs/integrations/claude-code.mdx>, <https://github.com/ollama/ollama/blob/main/docs/api/anthropic-compatibility.mdx>
- Claude Code Router: npm `@musistudio/claude-code-router` 3.1.6 (README and `ccr --help`)
- RTK: <https://github.com/rtk-ai/rtk>
