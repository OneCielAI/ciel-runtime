"""User-facing command-line usage presentation."""

def cli_usage_text() -> str:
    return """Usage:
  ciel-runtime                         Launch Claude Code through ciel-runtime router
  ciel-runtime codex [args...]         Launch Codex through ciel-runtime router
  ciel-runtime codex-app-server [args...]  Launch Codex app-server through ciel-runtime
  ciel-runtime codex-desktop          Open the Codex desktop app (Windows) on a routed app-server
  ciel-runtime codex-remote           Run the Codex TUI attached (--remote) to a routed app-server
  ciel-runtime agy [args...]           Launch Google Antigravity CLI through ciel-runtime
  ciel-runtime grok [args...]          Launch the official Grok Build CLI
  ciel-runtime zcode [args...]         Launch ZCode through ciel-runtime router
  ciel-runtime muse [args...]          Launch Muse Code with its subscription login
  ciel-runtime muse --ca-router [args...]
                                      Route Muse Code model traffic through the Ciel Router
                                      (Meta Model API key required; see docs/Muse-Code.md)
  ciel-runtime resume                  Resume Codex/AGY when that runtime provider is selected

Control plane, runs before Claude Code and does not require LLM connectivity:
  ciel-runtime version                 Print ciel-runtime version
  ciel-runtime language [en|ko|ja|zh] Set display language
  ciel-runtime provider                Pick provider with arrow-key TUI
  ciel-runtime provider list           List providers
  ciel-runtime provider PROVIDER       Set provider
  ciel-runtime base-url PROVIDER URL   Set provider base URL
  ciel-runtime model MODEL_ID          Set current provider model
  ciel-runtime advisor-model MODEL_ID  Set current provider advisor model (off disables)
  ciel-runtime models [PROVIDER]       List models
  ciel-runtime api-key PROVIDER        Store API key securely
  ciel-runtime api-key PROVIDER clear  Clear stored API key(s)
  ciel-runtime set-api-key PROVIDER KEY
  ciel-runtime set-api-keys PROVIDER KEY1,KEY2
                                      (api-key/set-api-key/set-api-keys store keys persistently)
  ciel-runtimectl session-api-key list|inspect|inject|replace|clear [--session ID] [--provider P]
                                      [--ttl-seconds N] [--expected-version N] [--operation-id ID]
                                      [--stdin | --key-file - | --fd N] [--json]
                                      Memory-only key for one running session and provider; the key
                                      is read from a hidden prompt, stdin or an fd, never from argv
  ciel-runtimectl session-api-key reset-state [--stdin] [--operation-id ID]
                                      reset-state: router-wide; after reset, sessions previously
                                      blocked use their stored key (phrase: hidden prompt or --stdin)
  ciel-runtime web-search [on|off]     Auto-attach DuckDuckGo MCP for non-native providers
  ciel-runtime web-fetch [on|off]      Auto-attach fetch MCP for web page content
  ciel-runtime log-level [LEVEL]       Show or set router log level
  ciel-runtime tokens [list|login|import|refresh|enable|disable|remove]
                                       Workspace Codex/Claude OAuth tokens that routed modes rotate
  ciel-runtime ollama-native [on|off]  Use Ollama's official Claude Code env path
  ciel-runtime ollama-options [provider] [key=value ...]
                                      Set Ollama num_ctx/options/keep_alive/think
  ciel-runtime ollama-options [provider] empty_response_retries=1
                                      Extra empty-response attempts (default 1, 0 off, capped at 2; default/unset clears)
  ciel-runtime provider-options [provider] [key=value ...]
                                      Set vLLM/NIM/NVIDIA output/context/timeouts
  ciel-runtime provider-options cielairouter gateway_selection=auto|off
                                      Toggle automatic gateway selection (off uses central)
  ciel-runtime provider-options cielairouter gateway-status
                                      Read last observed route/reason from local /health
  ciel-runtime provider-options cielairouter gateway_data_path=router|direct
                                      CLI model requests via the router (default) or the gateway picked at launch
  ciel-runtime ollama-catalog          Download Ollama model/context catalog
  ciel-runtime test [seconds] [mode]   Test compatibility; mode is auto, quick, smoke, or full
  ciel-runtime stop                    Stop router
  ciel-runtimectl restart-router --reason TEXT
                                      Restart only the local launcher-owned router; keep the CLI session
  ciel-runtimectl router-registry status
  ciel-runtimectl router-registry release --workspace PATH --expected-fingerprint SHA256 --confirm
                                      Release only an offline reservation; live/unknown owners stay protected
  ciel-runtimectl migrate-work-ledger
                                      Import the Work lease ledger to SQLite; safe to rerun
  ciel-runtime restart-session [--pid N] [--workspace PATH] [--runtime NAME] [--reason TEXT] [--no-resume]
                                      Restart the active CLI session: the launcher terminates the
                                      CLI and relaunches it with --continue so the conversation resumes
  ciel-runtimectl bridge [status|enable|disable|token|serve] [--host HOST]
                                      Operate the network-facing LLM bridge
  ciel-runtimectl work status [--session ID] [--json]
                                      Every Work/SSE setting (typed in --json) plus device
                                      capacity and, with --session, review/wake/notice/outbox counts
                                      and the Work fork gate state (its warning line printed once)
  ciel-runtimectl work list|get KEY|set KEY VALUE [--json]
                                      Same settings and validators as the menu and web console
  ciel-runtimectl work sessions [--json]  (run in the workspace whose conversations you operate)
                                      Conversations with Work state: identity, last activity, counts
  ciel-runtimectl work reviews|launches|capacity|receipts|receipt ID|handoffs|notices|review-delivery|audit|orphan-preview
                                      --session ID [--json]   Web console read views
  ciel-runtimectl work review-approve LEASE [EVIDENCE] --session ID --confirm [--expected-review-pin P]
  ciel-runtimectl work review-rework LEASE EVIDENCE --session ID [--expected-review-pin P]
  ciel-runtimectl work review-close LEASE EVIDENCE --session ID
  ciel-runtimectl work launch-resolve|legacy-accept LEASE --session ID --confirm
  ciel-runtimectl work orphan-release LEASE --session ID --confirm [--preview-digest D]
  ciel-runtimectl work orphan-reconcile --session ID --confirm [--preview-digest D]
  ciel-runtimectl work wake-retry|reappend-retry EVENT --session ID --confirm
  ciel-runtimectl work review-reappend-retry LEASE --session ID --confirm
  ciel-runtimectl work notice-retry RECEIPT --session ID --confirm
  ciel-runtimectl work reply-retry RECEIPT --session ID [--confirm]
  ciel-runtimectl work side-review-ok RECEIPT | side-review-corrected RECEIPT NOTE --session ID
  ciel-runtimectl work handoff-ack EVENT [ANSWER] --session ID [--activate] [--clear-wait WAIT]
  ciel-runtimectl work side-drain [LIMIT] --session ID
  ciel-runtimectl work side-discard-failed [CATEGORY] --session ID --confirm
  ciel-runtimectl side discard-failed [CATEGORY] --session ID --confirm
  ciel-runtimectl work operation-reconcile OPERATION --session ID --confirm
  ciel-runtimectl work operation-release OPERATION --session ID --confirm [--expected-version N]
  ciel-runtimectl work execute --session ID --confirm [--expected-version N]
                                      Approve and start the active plan (the console's Execute;
                                      shows root, title, phase and approval before --confirm)
                                      Web console operator actions, run through the same REST
                                      controller; --confirm where the console asks to confirm
                                      (exit 3 without it, nothing changed); one-line errors

Headless setup flags, namespaced to avoid Claude CLI collisions:
  ciel-runtime --ca-web-address HOST  Bind the web/router server to HOST for this launch
  ciel-runtime --ca-web-port PORT     Select the web/router port for this launch
  ciel-runtime --ca-tailscale-https[=PORT]
                                      Publish localhost through Tailscale Serve HTTPS
  ciel-runtime --ca-provider PROVIDER  Set provider, then launch
  ciel-runtime --ca-env-file PATH      Load CIEL_RUNTIME_* values from a .env file
  ciel-runtime --ca-runtime claude|codex|codex-app-server|codex-desktop|codex-remote|agy|grok|zcode|muse
                                      Select Claude Code, Codex, Codex app-server, the Codex desktop app, the Codex --remote TUI, AGY, Grok Build, ZCode, or Muse Code
  ciel-runtime --ca-menu               Apply setup values, then open the menu
  ciel-runtime --continue --show_config
                                      Continue the last conversation but open the settings menu first
                                      (--continue/--resume alone skip it; --show-config also works)
  ciel-runtime --ca-language en|ko|ja|zh
  ciel-runtime --ca-base-url URL       Set current provider base URL, then launch
  ciel-runtime --ca-model MODEL_ID     Set provider model, then launch
  ciel-runtime --ca-advisor-model MODEL_ID
  ciel-runtime --ca-auto-llm-options [MODEL_ID]
                                      Apply recommended LLM options for MODEL_ID or the saved model
  ciel-runtime --ca-api-key KEY        Set current provider API key, then launch
  ciel-runtime --ca-api-key clear      Clear current provider API key(s), then launch
  ciel-runtime --ca-api-key-env ENVVAR Set current provider API key from env, then launch
  ciel-runtime --ca-api-keys KEY1,KEY2 Set current provider API keys with round-robin
  ciel-runtime --ca-api-keys-env ENVVAR
                                      Set current provider API keys from env, then launch
  ciel-runtime --ca-set-api-key PROVIDER KEY
  ciel-runtime --ca-set-api-key-env PROVIDER ENVVAR
  ciel-runtime --ca-set-api-keys PROVIDER KEY1,KEY2
  ciel-runtime --ca-set-api-keys-env PROVIDER ENVVAR
  ciel-runtime --ca-provider-option KEY=VALUE
                                      Set a provider option for the current provider
  ciel-runtime --ca-set-provider-option PROVIDER KEY=VALUE
                                      Set a provider option for a specific provider
  ciel-runtime --ca-ollama-num-ctx VALUE
  ciel-runtime --ca-ollama-ctx-range MIN MAX
  ciel-runtime --ca-ollama-option KEY=VALUE
  ciel-runtime --ca-max-output-tokens VALUE
  ciel-runtime --ca-context-window VALUE
  ciel-runtime --ca-request-timeout-ms VALUE
  ciel-runtime --ca-stream-idle-timeout-ms VALUE
  ciel-runtime --ca-rate-limit-rpm VALUE
  ciel-runtime --ca-rate-limit-status on|off
  ciel-runtime --ca-stream on|off
  ciel-runtime --ca-stream-word-chunking on|off
  ciel-runtime --ca-log-level LEVEL    Set router log level: SILENT, ERROR, WARN, INFO, DEBUG, TRACE
  ciel-runtime --ca-web-search         Force DuckDuckGo MCP for this launch
  ciel-runtime --ca-no-web-search      Disable DuckDuckGo MCP for this launch
  ciel-runtime --ca-web-fetch          Enable fetch MCP
  ciel-runtime --ca-no-web-fetch       Disable fetch MCP
  ciel-runtime --ca-no-self-update-check
                                      Skip Ciel Runtime npm self-update check
  ciel-runtime --ca-resume-last       Unattended start (reboot script): last runtime and settings of this
                                      folder, last conversation, startup questions answered, then
                                      "계속-세션재시작됨" is sent to the session
  ciel-runtime --ca-no-update-check    Skip runtime update check for this launch
  ciel-runtime --ca-upgrade-and-exit   Update Ciel Runtime, Claude Code, Codex, and AGY without prompts, then exit
  ciel-runtime --ca-no-launch          Apply setup flags/env values, then exit without launching a runtime
  ciel-runtime --ca-stop               Stop router
  ciel-runtime --                      Pass all following args directly to the selected runtime

Provider names: agy, agy-routed, anthropic, ollama, ollama-cloud, deepseek, opencode, opencode-go, kimi, z.ai, vllm, lm-studio, nvidia-hosted, self-hosted-nim, openrouter, fireworks
Any other arguments are passed through to the selected runtime. Use -- before runtime
flags that collide with ciel-runtime setup flags."""
