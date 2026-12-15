# Changelog

This file records stable Ciel Runtime releases. Changes are grouped by user-visible
capability, followed by the complete commit ledger merged into each release.

## Unreleased

### One gate checker per round; restart recovery retried

- A gate checker that the host asked to correct its answer is no longer taken
  for an ended actor while its next turn has not started. Claude Code lists it
  "completed" in that gap; the side pump recorded `native_actor_ended`, the
  router released the round and a second checker ran it beside the first
  (Poseidon, two `Side gate-check 10f7c6367a57` rows).
- A running Work fork whose launcher is gone (a host reboot) is sent its
  restart recovery again by the Work pump when the first send was not
  delivered or its resume was refused. Before, one failed send left the fork's
  lease running and holding its slot until the next session start. A delivered
  or uncertain recovery is never resent.

### Ciel Runtime version in the status bar

- Claude Code, Codex and AGY show the installed Ciel Runtime version,
  `ciel-runtime <version>`, in their bottom status bar. The version is the one
  the publish stamps into the installed package and is read again on every
  refresh, so an in-place update shows without restarting the CLI. This
  replaces the previous theta's CLI versions (`claude <version>`,
  `codex-version`, `agy <version>`), which were not what was asked for.
- Claude: the Ciel status line prints it (also in a plain `claude` session).
- AGY: a session-only `--settings` status line prints it below AGY's own line;
  a `statusLine` command in the user's AGY settings still runs and keeps its
  output; `--settings`, `--print` and subcommands are left alone.
- Codex 0.177.3 or later: Codex's footer cannot be appended to, so for an
  interactive, `resume`, `fork` or `--remote` TUI launch a session-only MCP
  status line provider (`ciel-runtime-statusline`) replaces it, showing the
  model and reasoning level, working folder, context use, run state, thread
  name and the Ciel Runtime version. Footer items it does not show (git branch,
  rate limits, and similar) are not shown while it is selected. A provider the
  user already selected is kept. Older Codex (0.158 is installed here) keeps
  its own footer and gets no change.

### Long prefills and concurrent Work sessions

- A streaming upstream request now waits for its first event up to the request
  timeout; the stream idle timeout applies between events after that. An sglang
  provider (request 600 s, idle 300 s) answered its headers and then prefilled a
  ~530,000-token prompt for more than 300 s, so every turn ended with a
  `TimeoutError` before `message_start` and the client resent the same prompt.
- A Work conversation's native fork observation is no longer refused because
  another conversation on the same config directory recorded its own observation
  in between; a change to the conversation's own fork evidence still refuses it.
  One session's fork evidence stopped being recorded for almost ten hours while
  another session wrote its own every 18–20 seconds; its stopped forks were not
  retried automatically and kept their priority slots.
- `work_parallel_item_review` no longer requires `decision_id`; without one the
  router uses `review:<lease_id>:<decision>`, the same id the ciel-work mod and the
  web console send. The review text names only the other fields, and the router
  dropped every call that followed it (59 in one session), so main's reviews never
  reached the host.
- When the router drops a streamed tool call for missing required arguments, the
  turn now says which call was not run and what it lacked. Before, the turn ended
  with the model's own text ("approving now"), and the model repeated the same
  call until Claude Code's nine-block Stop limit.
- Thinking hidden from the client is handed back only to the reply it came with.
  One router serves main, its forks and compaction, and their reasoning was
  attached to main's newest messages in arrival order.

### Work parallel tools declare only their own arguments

- Six Work parallel tools (`work_parallel_status`, `_configure`, `_run`, `_event`,
  `_report`, `_item_review`) each carried the same shared schema of about 60
  arguments, most of them the ciel-work host's internal fields. They took 29.5 % of
  the router's tool bytes in a measured session (22,763 of 77,167). Each tool now
  declares only the arguments a model call of that tool uses. On the real CLI the
  seven tools went from 23,903 to 9,802 bytes of the router's tool list (77,167 to
  63,066 in total). Host calls pass their internal arguments as before.
- `work_parallel_item_review` now declares `qa_verdicts`, `evidence_checked` and
  `rework`, which the approval-workflow review text tells main to send and the
  router reads.
- `work_parallel_report` now states its contract: `event` is one of `question`,
  `completion`, `handoff`; `artifact` is only the 64-character SHA-256 hex digest;
  `detail` lists the fields of each report kind. A path artifact is refused with
  that format instead of "completion artifact SHA256 required". In one session 154
  of 211 fork reports sent a file path as the artifact and 22 sent `complete`.

### Work gate checker: one checker, started by main's turn end

- The gate checker is now the only blocker check. It is considered when main's
  turn ends, or when a Work fork's turn ends while main is idle. It runs only
  when all of these hold: no native Work fork is running,
  at least one item is waiting or blocked, and nothing has happened for the
  interval (`work_gate_check_minutes`, default 10). It then asks main once for
  blocker-check instructions. A side actor on the side actor model investigates
  every waiting and blocked item read-only and reports to main. With nothing left
  to do, main asks for `compact_session`. Session start and elapsed time alone
  start nothing; a person's input, a new main turn or a fork start cancels the
  pending check.
- After a round in which no fork ran and no wait was released, the checker runs
  again one interval later with the same instructions.
- Each item in a round's list that sits under a goal carries the goal's id, title,
  priority and refs (its source thread), as the rows of the removed rounds did. A
  pending item with only a `release_hint` is not a waiting item: Work dispatch
  starts a fork for it.
- `work_gate_check_enabled` turns automatic rounds on and off, separately from SSE
  side intake. An operator run (`work_gate_check_run` from the web console, REST,
  `ciel-runtimectl` or the menu) works either way. It needs a prompt or main's
  stored instructions, and a running session picks it up at its next 60-second
  pump tick.
- Removed:
  - the mod's 60-second gate host round, including its re-pump, dispatch
    diagnosis notice and discovery request;
  - the periodic approval re-check, since the approval SSE event carries the
    approval;
  - the delegation to a main-model fork (`work_workflow_delegate_pending` and
    `work_workflow_delegate_minutes`);
  - the older automatic investigation rounds and their Walkie thread cursor;
  - the turn-end investigator (`work_side_investigation`,
    `work_turn_investigation_scopes`);
  - the stall, silent and parked-fork notices that only those rounds produced.

  `work_workflow_main_delegates` (main plans and reviews, forks execute) is
  unchanged.
- `work_side_gate_check(operation=status)` now always returns `version` and
  `instruction_epoch`. Before, `instruction_epoch` was missing until it first
  advanced, so main could not store its first instructions as the instruction text
  directs. The store was refused with "gate instructions require integer epoch".
- The mod now receives main's instruction request text (`gate_idle_instructions`)
  from `work_side_texts`. Before, it was never sent, so an edited text did not
  reach the mod.

### Beta: side actors cannot edit the Work board, and their gates keep decisions

- A side actor (SSE event processor) no longer changes the Work board itself. Its
  `work_*` router calls are refused except the reads (`work_status`,
  `work_parallel_status`, `work_proposal_status`, `work_side_code_read/search`);
  its decision JSON is what the host commits. A fresh side actor runs on main's
  system prompt, whose Work rules name `work_node_update`, and one such call
  replaced a Work item's progress and erased a person's recorded complaint.
- The ACK and wait-check gates ask once for what is missing, then the answer's
  decision commits. Before, a second answer without them failed the whole event
  as `invalid_answer`, and two Walkie approvals' wait releases were lost for
  twelve minutes. A gate correction no longer uses up the correction for an
  answer's shape.
- The prompt and the ACK correction carry one `client_id` per event, derived
  from its receipt, instead of leaving the model to invent a UUID (one reused a
  textbook UUID and Walkie answered 409).
- An unbound worker reservation of this process seen unbound for 15 minutes with
  no reserve call in flight and no fork of its name is released, so a rotation or
  reload no longer leaves a priority slot held (one held the only P3 slot for
  eight hours).
- `work_node_update` now says in its reply when a title or note edit returned the
  goal to the planning phase and no Work fork will be assigned until
  `work_execute` (managed text `scope_planning`).
- A side actor's decision is no longer lost when its claim lease lapsed just
  before the host saved it. On `side claim expired` at the understanding step the
  host renews the same claim once and retries; a claim another actor took is still
  refused. Two Walkie events whose actors had ACKed and decided were quarantined
  as `invalid_answer` this way.
- `work_status` (json) reports the calling conversation's parallel summary instead
  of one computed for an empty identity, which showed `runtime=codex` and no
  unfinished work.
- A side answer refused for its decision JSON now says which of three things went
  wrong: no JSON object with a decision was found, the JSON did not parse (with
  the parser's message), or the object has no decision object (with its top-level
  keys). The same sentence covered all three before.
- A decision that the ACK or wait-check gate held back is no longer lost when the
  answer to that correction reports its lookups in prose; the decision the actor
  already gave is committed, and the router still validates it.
- `work_parallel_item_review` names the field it refuses, for example
  `review evidence must be 1-2000 characters without NUL (got 2181)`, instead of
  `review decision` alone, and its schema advertises `evidence` `maxLength` 2000.


### Beta: the tool-guard Stop hook is removed

- Launches no longer register `ciel-runtime-tool-guard` for Claude Code's `Stop`
  event. A `Stop` entry for it left in `settings.json` by an older build is
  removed on the next launch; other `Stop` hooks are kept.
- Its only action was the plan-mode stall guard. When a plan-mode turn ended on
  a short acknowledgement, it blocked the stop and added a "Ciel Runtime plan
  guard" instruction to main's context. It is removed because that instruction
  pulled main away from the work in focus, and the Work side actor watches
  main's idle state.
- If an older settings file still calls the script on `Stop`, the script makes
  no decision. `SubagentStop` stays log-only, and ExitPlanMode auto-approval
  under bypass permissions is unchanged.

### Beta: the runtime's goal command is removed

- The `goal_clear` router MCP tool is gone. Goals are now set, updated and
  cleared only by each runtime's own `/goal` command (Codex, Claude Code).
  Ciel Runtime no longer types `/goal clear` into a terminal or sends
  `thread/goal/clear` to a Codex app-server.
- A `goal_clear` request that an older build left in the session-command slot is
  discarded when read (`channel_compact_request_discarded ... reason=retired`).
  It is never reinterpreted as `/compact`. A call to `goal_clear` now returns
  `Unknown ciel-runtime-router tool`.
- Unchanged: on an unattended restart, Codex's "Resume paused goal?" startup
  prompt is still answered "Leave paused", so a restart never resumes a goal.

### Beta: Work parallel shows native forks, not just reserved slots

- `FORKS` now counts only Work fork agents that the native agent list observed as
  pending or running within 30 seconds. The main session is explicitly the
  coordinator, and side actors remain separate.
- The terminal and `/work-mode parallel` identify each confirmed fork and Work
  item. The web Parallel tab shows confirmed, waiting, reserved, uncertain,
  validating and ended groups, plus device capacity aggregated across sessions.
- Native observations are stored in their own versioned file so heartbeat writes
  cannot conflict with lease admission. Browser projections omit raw leases,
  worker capabilities, process identity, workspace paths and other sessions'
  item data.
- A content-free `parallel.changed` SSE event refreshes the open Parallel tab.
  Assignment bodies are passed directly from the host to forks and are not
  echoed into the main coordinator transcript by parallel status.

### Beta: the Work web console shows every received SSE event, and side work is not redone by main

- The web console Side tab now opens on the received-event stream: newest first,
  with stage (received, processing, processed, failed, quarantined, duplicate),
  P1 badge, delivery result, Work item and time. All/P1, stage filter, search and
  Load older work across the whole inbox. Each event expands to a redacted detail:
  original, side decision, failure, fallback and source.
- New events and stage changes appear without a click through a content-free
  `side.changed` stream event. A handoff answer being typed is never overwritten;
  a refresh notice appears instead.
- Credentials, reply routes and tokens, claim and fallback generations, outbox
  attempt ids and main-context previews are never returned to the browser.
- The side actor must base its decision on the event it was given. In ciel-walkie
  two unrelated events were answered with an older event's content.
- An update the side already committed to an existing P1 item no longer wakes
  main to do the same work again. Main is still woken for a new P1 item, a
  priority change, advice, or a wait that is still recorded.
- Main's answer to a handoff is relayed back to the side, and so to the source,
  only when the side asked a question or advice. A P1 or resume acknowledgment
  no longer produces a second external reply.
- An answer given in the web console updates the receipt the same way as the
  tool path.

### Beta: the side actor claims SSE events at once and releases the waits they satisfy

- An SSE event reaches the side actor immediately. The router sends the live
  session a content-free receipt signal; the Work mod consumes it outside the
  main conversation and claims at once, idle or busy. A burst fills every free
  slot instead of one event per tick.
- Prody claimed once every ~30 s, because an empty claim returned every settled
  handoff with its full text (361K characters in 46 pages). Settled handoffs are
  no longer resent; quarantined events no longer hide fresh ones; the pane
  refresh no longer runs on the claim path.
- A session that waits on git, a build, a review or a person's approval records
  it in one line on its Work item. When an event is that signal, the side
  releases the wait under the board lock, with the exact recorded text, and wakes
  the waiter at once. A running fork gets a message; main gets it in its running
  turn or as a prompt when idle. Nobody has to acknowledge, and nothing grants
  execution approval.
- A handoff about a child step can now activate its goal, and a refused
  completion says that a wait cleared in the same call was not applied.

### Beta: shared API keys can no longer be wiped by a partial save or a test run

- Saving a config that lacks credentials no longer deletes the shared API keys and
  authorizations of every runtime on the machine. Only credentials the caller
  changed are written; a stale full config cannot undo a newer key rotation, and
  two conflicting key edits fail instead of one silently winning. The merge runs
  under a cross-process lock. Clearing a key from the menu still works.
- A test process never binds the real profile: a loose `python -m unittest` or
  `test_*.py` run, or `CIEL_RUNTIME_TEST_ISOLATED=1`, now gets its own temporary
  profile and router port even when it inherited `CIEL_RUNTIME_CONFIG_DIR` from a
  live session. On 2026-11-09 such a run replaced the shared config through a
  Codex launch test and every runtime here lost its keys and provider.

### Beta: Work web console, REST v1 and direct TLS

- `/ca/work/ui` is a responsive web console for the current session's Work. It
  shows the tree, queue, side reviews and handoffs, parallel leases, live
  settings and an audit list. It refreshes on Work SSE and resolves stale edits
  through the version check.
- Every console operation is current-session REST under `/ca/work/api/v1`. It
  publishes an OpenAPI document, and mutations take `expected_version` and an
  idempotency key. Queue position, sibling order and active selection are
  separate commands. The legacy `/ca/work` routes are unchanged.
- Access reuses the existing web login and the router administrator token; there
  is no new API key. A loopback peer that carries forwarding headers no longer
  skips authentication. A session cookie gets `Secure` only on a real TLS socket
  or from the managed local proxy.
- New `web_backend.tls_mode` values: `certificate` (operator PEM bundle) and
  `acme-ip` (stdlib ACME v2 with HTTP-01 on port 80, short-lived profile and
  atomic renewal). Both serve HTTPS on the router port, and plain HTTP only to
  this host, so local CLI clients are unchanged. A public-IP ACME issuance has
  not been run yet.
- Side actor replies to Walkie events no longer need a configured route. With no
  `reply_connectors`, a Walkie support event replies and prefetches its source
  through the session's `walkie` MCP server. Configured routes still decide.
  Previously every answer was committed but left `route_unavailable`.
- Main's side review states the real delivery of each reply: sent (review
  only), not sent (send the prepared answer once, with no ACK or new
  investigation) or still sending (do not send).
- Removed the side comparison experiment: the `work_side_compare` tool, the
  `comparison_enabled` and `comparison_model` settings, and their menu rows.
  It only made extra billed read-only calls and never produced a measurement.
  Values still saved in a config are ignored.

### Beta: independent SSE processing

- `btw_with_mcp` processes durable messages in a native side actor while the main
  turn runs, uses available MCP tools under native permissions, answers without
  adding Work roots, updates exact existing Work and submits bounded advice to
  main. Receipt, decision, Work change and reply submission are separate states.
- Routed `full` / provider-token-selected `recent` context preserves the parent
  system and always includes the whole current Work board. Optional separate
  models and read-only profile comparisons are selectable. Direct gateway
  history projection is unsupported; actual cache/cost savings are not claimed.
- Work controls are available in menus and `ciel-runtimectl work list/get/set`.
  Operator-bound external reply connectors include explicit uncertain-send retry.
  Main advice answers reconcile to the original durable receipt and display.
- Beta, nightly and stable updates remain on their own npm dist-tag, install the
  exact validated version and never silently fall back across channels. UTF8
  subprocess capture replaces locale-dependent startup/version decoding.

- Incomplete wake ownership history now holds external delivery with a rate-limited diagnostic instead of terminating the CLI at startup. Ownership and cursor checks remain fail-closed; history is not silently skipped or rewritten.

- External runtime wake delivery now excludes durable terminal inputs, atomically preflights ownership batches, preserves existing submitted ownership, and defers pre-submit ownership conflicts without crashing the terminal proxy or advancing the cursor.

- Codex app-server + remote TUI restarts explicitly propagate startup-answer
  policy, settle paused-goal controls independently of unrelated screen redraws,
  and hold the RPC channel client until rendered startup readiness. The paused
  goal is left paused; no goal activation or clearing is substituted for UI
  dismissal. Missing rendered state keeps automatic delivery held.

- External SSE receivers retain one reader across transport outages, recover from
  configuration/cleanup failures, and expose typed network/persistence diagnostics
  without exception messages or credentials. EOF participates in capped backoff;
  short heartbeat/EOF loops cannot reset it. Resume cursors are scoped to the
  endpoint and cursor configuration. External events menus expose live router
  status, reconnect and idle-timeout controls without opening another stream.

- Restart lifecycle hardening is under verification: Codex remote launches must
  release their owned app-server before replacement and authenticate the new
  server rather than treating any `/readyz` response as launch identity. External
  channel delivery must distinguish interrupted old-launch attempts from queues
  still owned by the current CLI. See the 2026-10-20 restart-delivery journal for
  the verified implementation and release evidence; historical failure causes
  not directly observed remain explicitly unresolved.

- Every routed `/v1/responses` request is logged on entry, before any route
  branch, and every upstream failure that becomes the client's HTTP error is
  recorded with provider, model, status, error type and a bounded message. A
  token-plan 503 previously left only an access line, so the request that
  produced it could not be identified. The Alibaba token plan's advertised
  `deepseek-v4.1-flash-1017` snapshot is kept in a saved catalog when it is
  already the selected model.

- Muse Code parity: `muse-wonder-1.0` joins the Meta provider catalog with the
  model card's 1,048,576-token context, text/image/video/audio input and
  reasoning effort from `minimal` to `max`. Muse Wonder Full is documented as
  Muse Code/subscription-only and has no Model API id, so it is not registered.
  Channel session commands now target Muse launches: `/compact`, `/new` and
  `/goal clear` are typed into the terminal, where they were previously
  deferred as an unknown runtime.

- Routed Claude and Codex native checkpoints now use bounded, lossless semantic
  map/reduce on Messages, chat and Responses wires. Large tool payloads are split
  without dropping fields; empty, truncated, cancelled or failed summaries cannot
  masquerade as successful checkpoints. The final response still passes through
  the native codec and the CLI persists its own checkpoint and real usage.
  Raw-history pressure holds external SSE/channel admission while durable input
  stays queued, with exact shared launch/session identity and bounded compaction
  attempts. Release requires a new native checkpoint and a smaller next raw
  request; subagent calls and outbound excerpt guards cannot supply that proof.
  Claude local preflight rejection can invoke its verified reactive compaction
  before any upstream generation, without inventing provider token counts.
  Native provider ownership and remote-client request boundaries are preserved.

- External SSE/channel input keeps its socket delivery loop when the Windows
  terminal proxy fails and the CLI falls back to a direct subprocess. The direct
  supervisor preserves inflight confirmation and never substitutes terminal
  typing for an unavailable socket. Transient Windows queue-lock acquisition
  failures defer a pre-submission scan instead of terminating the proxy; an
  uncertain send is not automatically replayed. Proxy failure diagnostics now
  include the operation stage, errno and traceback frame locations without
  prompt contents. This fixes the queued-input stall observed in Walkie after
  the proxy's `Errno 36`; the historical exception's exact raising call remains
  unconfirmed. Existing running launchers need a fresh launch to load the fix.

- Native Anthropic streaming: interrupted reads and EOF before upstream
  `message_stop` now emit an SSE `api_error` instead of inventing a successful
  ending or closing a partial tool call. Upstream errors are forwarded once;
  recovery tools wait for `message_stop`. A transport error after that terminal
  preserves the completed response. This does not fix or identify the cause of
  historical gateway interruptions.

- `/ImportSession` slash command: the arguments parser now stops at the blank
  line that ends the `Arguments:` block of the generated command. It used to
  read the explanatory sentence that follows as part of the transcript path,
  so every import through the shipped command failed with
  ``Transcript file not found: format and must be `Codex` or `Claude`.``, whether a path was given or
  the latest transcript was requested, in both the Claude-to-Codex and
  Codex-to-Claude directions. Accepted sources are unchanged.

- Upstream TLS EOF and truncated streams (CielAiRouter gateways, native
  Responses). A provider read failure after the native Responses passthrough
  has sent status 200 (TLS EOF, connection reset, timeout) now ends the started
  stream with `response.failed` (`upstream_stream_truncated`) instead of a
  second HTTP 502 written into the stream; an upstream reset is no longer
  recorded as a client disconnect, and downstream write failures still are.
  A request routed to a selected gateway is not replayed within the same call
  (initial-stream reconnect, collection truncation retry, buffered native
  Responses truncation retry): the replay would reach the same gateway, so the
  next request selects again. Requests without a selected gateway keep their
  retries. Gateway scoring reads the bytes carried by an `IncompleteRead`
  before scoring it, so a stream that delivered its completion event no longer
  counts against the gateway, and a dispatched provider `error` event is not a
  gateway failure. A discovery node whose endpoint is the configured central
  base is reported as central (`gateway endpoint is the central base`) and is
  not pinned to the session. router.log gains a metadata-only
  `provider_responses_failure` line for native Responses transport and
  truncation failures: request id, stage, exception class names,
  `downstream_started`, and the configured base URL reduced to scheme, host
  and port.

- Direct gateway safety: a launch whose channel messages reach the CLI only as
  typed `[ciel-wake]` markers, with no whole-message transport, stays on the
  router before any gateway selection, at launch and after a session restart:
  plain Codex TUI on every platform and Claude Code with session-socket input
  off. The launcher declares this (`ChannelDelivery`); the status and launch
  record name the reason. Claude Code with its messaging socket and Codex
  app-server/codex-remote can still go direct. Claude uses
  whole-message socket/TTY delivery and app-server/remote use RPC. Direct Codex
  uses a distinct `ciel-runtime-gateway` provider id. Restart rebuilds model
  snapshots. Request-level TUI observations are unavailable; transcript
  `agent.turn_ended` remains available.

- CielAiRouter can send Claude Code and Codex model requests directly to a
  gateway (opt-in `gateway_data_path=direct`; the default `router` launch is
  unchanged). Right before the CLI starts, the existing gateway selector picks
  a healthy gateway; Claude Code then gets the gateway as `ANTHROPIC_BASE_URL`
  with the router key and upstream model ids, and Codex (app-server and
  codex-remote) gets the gateway `/v1` with the key in
  `CIEL_RUNTIME_GATEWAY_API_KEY` and the upstream model and catalog slug. The
  local router still starts with its MCP endpoint, the channel proxy, the
  event receiver and session restart; router request handling (key rotation,
  failover, output caps, `[ciel-wake]` body injection) does not apply to
  direct requests. Selection off, discovery or probe failure, a
  degraded or central result, or plain HTTP to a non-loopback gateway keeps the
  router path with one log line. A running CLI keeps its gateway until it
  restarts; a session restart selects again. Set it with `provider-options
  cielairouter gateway_data_path=direct`, the LLM options panel or the external
  menu; `gateway-status` shows the setting and each CLI's last launch path.
  Other providers reject the option.

- Gateway discovery results are checked against failures reported while probes
  are running. Cooling or expired routes cannot be republished from an old
  snapshot, and concurrent first requests for one authenticated session share
  a selection. Healthy loopback gateways remain preferred after probing.
- Session supervisors check for a targeted restart request once more when a
  child exits, including requests deferred until turn completion. An ordinary
  exit without a restart request does not relaunch the session.
- Windows console input preserves UTF-16 surrogate pairs across reads. A
  parent-console output failure is logged and disables display mirroring
  without stopping the drain of the child's output. Failed Windows taskkill
  commands are no longer reported as successful termination.

- A CielAiRouter gateway running on the same computer is preferred. Gateway
  candidates are identified by node id and address, so several nodes may
  advertise the same loopback address (`http://127.0.0.1:20128`); the one
  whose `/healthz` reports the matching `nodeId` is the computer's own gateway
  and is chosen ahead of remote gateways, whatever their load. Previously the
  first node listed with that address hid the local one, and the router fell
  back to the central `base_url`. Discovery may take up to 5 s (was 2 s).

- Follow-up to the gateway/event-ack review: gateway addresses are validated
  independently, so an untrusted representative address no longer discards a
  usable alternate. Generation requests to selected gateways reject redirects
  rather than forwarding credentials to the redirect target. Re-sent decision
  notices use the original event identity for deduplication even when that
  original notice never reached this receiver.

- Decision notices are acknowledged per event (Walkie 49269, re-requested in
  56190). The SSE receiver now sends `Ciel-Receiver-Features: event-ack/1`
  and `Walkie-Client: ciel-runtime/<version> (<os>) runtime=python/<version>`.
  An event carrying `data.delivery_ack` is acknowledged `queued` once it has a
  runtime input row (`already_queued` when the same CloudEvent id or a re-sent
  event's first id is already queued, which is then not queued twice) and
  `injected` once the runtime input status store records it submitted. Posts go
  only to the SSE URL's own origin with its Authorization, never follow a
  redirect, retry after 1, 2, 4, 8 and 16 s, and an unsent one is sent again
  after a router restart or stream reconnect (until 24 h). Every step is kept in
  `event-acks.jsonl` for 14 days; the menu's external event panel shows the
  counts. Events without `delivery_ack` are handled as before.

- CielAiRouter requests go to the best available gateway. The router reads
  the central router's `/api/gateway/discovery` with the router key, probes
  each healthy gateway's `/healthz` without credentials, and ranks them by
  utilization, backlog and measured round trip. Each Claude Code or Codex
  session keeps the gateway it started on; a new session ranks again. When a
  gateway fails a request (connection error, timeout, HTTP 5xx, or a stream
  that ends before `message_stop`/`response.completed`), that request is not
  replayed, and later requests move to another healthy gateway while the
  failed one cools down for 60 s. With no usable gateway the configured
  `base_url` is used. The model catalog keeps using the configured `base_url`.
  `gateway_selection: "off"` in the CielAiRouter provider config turns it off.

- The external event SSE receiver reconnects a stalled stream. Once the
  stream has sent a heartbeat comment, 60 s without any line closes it and
  reconnects with the same Authorization and cursor (`idle_timeout_seconds`
  sets the limit, 1–300 s). Each receiver keeps one reader; stopping and
  starting no longer leaves a second reader on the old connection.

- A new company prompt reaches running agents. When a Walkie event's
  `agent_context.company_prompt` differs from the company prompt the
  workspace's `AGENTS.md`/`CLAUDE.md` were written with (Walkie's
  `X-Walkie-Company-Prompt-*` headers, else the `<!-- company-prompt -->`
  comment), the router queues one resumed session restart that waits for
  the running turn however long it takes. Every restart now fetches the
  remote instruction files again just before the CLI relaunches, so the
  conversation continues on the new prompt. On by default with Remote
  instructions; `remote_instructions.auto_reload` and the menu row
  "Reload session when the company prompt changes" turn it off.

- Turn ends reach Walkie straight from the router. Each `agent.turn_ended`
  is posted as a CloudEvent to Walkie's `/api/agent-runtime-events` with the
  agent credential the Walkie notification stream receiver already keeps, so
  Walkie no longer depends on the status observer installed on each PC. The
  event id is fixed per turn; network errors, 408, 425, 429 and 5xx are
  retried up to six times, other 4xx are not. `agent_runtime_events`
  (`enabled`, `url`, `credential_receiver`, `timeout_seconds`) overrides the
  endpoint or turns it off.
- A NUL run or a line over `max_record_bytes` in a transcript no longer stops
  transcript delivery, tool-call events and turn ends at that offset forever.
  Each is skipped once with a `transcript_record_skipped` warning (path,
  offset, length, reason) and the stored cursor moves past it.
- After a router restart, turn ends continue from a stored cursor. A
  transcript seen for the first time starts at its end unless it was created
  after the launch, so resuming a long session no longer re-reports every
  earlier turn.

- Remote Provision prepares a workspace before a session starts.
  `ciel-runtimectl remote-provision enabled=true manifest_url=...` points
  Ciel at an HTTP manifest. Before every runtime launch, Ciel places the
  manifest's files in the workspace and runs its PowerShell, bash or Python
  steps there, for example to install programs. Every file and script must
  match its sha256, and a failure blocks the launch. `once` steps rerun only
  when the script changes. `remote-provision run` provisions without starting
  a session, and `remote-provision status` shows each step's exit code and
  log. See docs/Remote-Provision.md.

- New provider `cielairouter` (CielAiRouter, aliases `ciel-ai-router` and
  `ciel-router`). Each runtime keeps its own protocol: Claude Code uses
  `/v1/messages`, Codex uses `/v1/responses`, everything else uses
  `/v1/chat/completions`. The model list is read the way CielAiRouter's VS Code
  extension reads it (only routable chat models, without duplicate prefixes)
  and is further limited to models that support both tool calling and
  thinking. The list is cached per API key. Selecting a model applies its
  catalog limits. Claude models keep Claude Code's own output limit and its
  own effort and thinking support. Other models get the catalog output limit
  and catalog-derived capabilities. Codex inherits the bundled model of the
  same name and the catalog's effort levels, but never its migration to
  another bundled model. Every launch re-applies and saves the current
  model's catalog profile. The readiness check allows 10 s for the catalog.

- When ciel cannot confirm that an injected channel message was submitted, the
  router log now says what the transcript check saw: the transcript it watched,
  where it started and stopped reading, the file size, how many user records
  it read and whether the file was replaced (`channel_input_receipt watching`
  at INFO, `channel_input_receipt_unmatched` at WARN). Delivery is unchanged.

- Channel messages injected into the Codex TUI on Windows no longer stay in
  the composer. Since Codex 0.157 turned the fullscreen transcript on by
  default, a slow Codex could still be counting the injected keys as a paste
  when the submit Enter arrived, so every Enter became a newline and the
  message was later sent together with the next one. Ciel now sends End
  before each Enter, which ends the paste in Codex, and keeps watching the
  transcript for 15 s after the last Enter before recording a failure.

- Session control works in every runtime. The router MCP tool `compact_session`
  was only carried out by terminal sessions (by typing `/compact`); the Codex
  app-server and desktop sessions queued it and never consumed it. A new
  `new_session` tool starts a fresh conversation: `/clear` in Claude Code,
  `/new` in the Codex TUI, `thread/start` for app-server and desktop sessions,
  and app-server sessions compact through `thread/compact/start`.

- `ciel-runtime codex-remote` (`--ca-runtime codex-remote`) runs the Codex TUI
  attached with `codex --remote` to a routed app-server. Channel messages and
  compaction go in over the app-server protocol instead of the console, and
  the channel client follows the TUI's own thread (including after `/new`).
  The bare `codex-app-server` runtime now delivers channel messages too.

- The first channel message of a fresh Codex session, and the first after
  `/new` or `/clear`, are no longer recorded `prompt_not_submitted` while the
  CLI shows them. The submission check watched only the transcript that
  existed when the prompt was typed; it now follows the session to the
  transcript the CLI creates next.

- Claude Code updates work with npm 12. npm 12 skips a package's install
  scripts unless it is listed in `allow-scripts`, so the automatic Claude Code
  update left the placeholder `bin/claude.exe` in place of the native binary
  and the launch failed with `Exec format error` (sarah-ai, 2026-09-28, npm
  12.1.0, Claude Code 2.1.284). Global installs and updates now pass
  `--allow-scripts=<package>` for the package being installed when npm is 12
  or newer.

- Terminal sessions with a long channel history no longer lag or stall. To
  recover its delivery cursor, the relay checked every queued message id in
  the transcript tail by re-reading the whole tail once per id; with 283 ids
  in an 8 MiB tail that took 24 s per check, inside the loop that relays the
  keyboard and the screen, and the check repeats every 5 s. The states are now
  read in one pass, with the same results (sarah-ai, 2026-09-28: 284 ids,
  25.8 s -> 0.19 s).

- Channel messages no longer quit Claude Code at startup on Linux/macOS. The
  PTY relay typed queued messages into the folder trust dialog, whose default
  is "No, exit", so the Enter closed the CLI with code 1. Channel and
  compaction input now waits while the CLI shows a dialog (sarah-ai,
  2026-09-27).

- Workspace OAuth token store for the Codex routed and Anthropic routed modes
  (`ciel-runtime tokens list|login|import|refresh|enable|disable|remove`). Stored
  ChatGPT/Claude subscription tokens replace the CLI's own sign-in on routed
  requests. A conversation keeps its token while usage remains; when a token's
  reported usage reaches `CIEL_RUNTIME_OAUTH_ROTATE_PERCENT` (default 95) the
  next user turn moves to another token, a usage-limit 429 retries on the next
  token before any output, limited tokens return at their reset, and a watcher
  refreshes tokens before they expire.

- POSIX terminal sessions no longer freeze when input and output back up at
  the same time. Writes into the child's PTY (typed keys, channel prompts,
  compaction, synthetic Enter) now drain the child's output while its input
  queue is full; before, the relay blocked in `write(ptmx)` while Codex blocked
  writing its screen, and neither side moved again (robert-ai, 2026-09-27).

- Startup self-update and `upgrade` now stay on the install's release channel:
  a nightly build (`X.Y.Z-nightly.*`) updates from the `nightly` dist-tag to the
  newest nightly instead of being replaced by the `latest` stable release.

- New runtime `codex-desktop` (`ciel-runtime codex-desktop`, `--ca-runtime
  codex-desktop`, or `Codex desktop app` in the launch menu) runs the Windows
  Codex desktop app behind the router. The app takes no `-c` overrides, so Ciel
  starts `codex app-server --listen ws://…` with the same routing arguments as
  the Codex App Server launcher, waits for `/readyz`, and starts the app with
  `CODEX_APP_SERVER_WS_URL` pointing at it plus an isolated `CODEX_HOME` and
  app profile (`--user-data-dir`), so the person's own app and `~/.codex` stay
  untouched and both can run at once. Channel messages enter as a second
  app-server client - `turn/start` when idle, `turn/steer` into a running turn -
  and are confirmed from `turn/completed` rather than a transcript scan. See
  docs/Codex-Desktop.md.

- Channel messages from external event streams (Walkie and similar) are no
  longer lost while the Claude session is busy. Every event of one type on one
  channel shared a single "superseded notice" key - message, room and
  `event_id` were not part of it - so only the newest message of a busy period
  was injected (one workspace skipped 138). External events that carry an
  `event_id` are never coalesced now. Session-socket input also no longer
  waits for the turn to end: the pre-injection poll gate predated the socket
  transport and held every input during a turn, although Claude Code queues a
  socket message itself; only terminal typing waits now. Inputs backed up
  together go in as one socket message, and each one sent during a turn is
  confirmed on its own.
- Delivery status matches what the session received. Session-socket input
  (recorded by Claude Code as `isMeta` with a peer origin) and a queued input
  handed into a running turn (`queued_command` after the queue removal) count
  as delivered, so answered messages are no longer marked
  `failed stale_unconfirmed`. Inputs skipped as superseded or duplicate end in
  the new terminal status `skipped` with the reason instead of staying
  `queued`.

- Claude Opus 5.5 (released 2026-09-22) is selectable again. The Anthropic
  model list served to the picker, the provider registry and the router's
  `/v1/models` is the docs-page scan intersected with a hand-maintained
  allow-list in `runtime_constants`, so a model Anthropic publishes before
  that tuple is edited disappeared the moment it shipped - the overview page
  listed `claude-opus-5-5` while every list stopped at `claude-opus-5`. The
  allow-list now carries `claude-opus-5-5` (and its `[1m]` alias, plus the
  migration that adds that alias to existing configurations), and the filter
  also accepts the ids the page's own embedded catalog marks as the current
  lineup, so the next release does not need a code change to appear.
  Metadata for 5.5 follows the published table: medium default effort, no
  fast mode, 1M context.

- Channel wake delivery no longer strands or mislabels busy-session messages.
  A scan that skipped a message still awaiting delivery (claimed for a later
  scan, or held while an in-flight wake owned the terminal) could commit the
  advanced cursor on the next successful injection, so the skipped messages
  fell behind the durable cursor and were never injected again - live
  2026-09-22 in G:\ciel-Walkie, 32 notifications sat at `queued` behind
  cursor 533 while the Walkie side had already recorded them as accepted.
  Scans now keep a deferral floor, a terminally failed message no longer
  stalls the scan at its cursor, and a `queued` command is treated as in
  flight instead of stale (a wake is released only when the transcript shows
  the CLI removed it from its input queue). Late completion evidence may also
  correct a `failed` runtime-input record, and the router log keeps writing
  when a rotation target is locked instead of going silent at its size cap.

- Restarting a session through the restart tool now injects a
  "재부팅 완료" notice into the resumed conversation. The launcher queues the
  notice as a normal runtime input while it relaunches the CLI with its
  session-continue argument (`--continue` for Claude Code, `resume --last`
  for Codex), so the restarted session's own console proxy delivers it after
  the startup grace - the caller does not have to poll for session readiness.

- Support Xiaomi's MiMo-V2.6 line-up (released 2026-09-21) on both Xiaomi
  providers: `mimo-v2.6-pro`, `mimo-v2.6-pro-ultraspeed` and `mimo-v2.6-flash`
  are bundled for `xiaomi-mimo` and `xiaomi-tokenplan` (model ids match the
  ones Xiaomi's own clients send to `api.xiaomimimo.com/v1`), and `mimo-v2.6-pro`
  is the default model the provider picks first. Existing configurations gain
  the three models without their selected model changing; the free gateways
  (`mimo-free`, `mmf`) are untouched.

- Repair tool schemas Meta's regex engine refuses instead of failing the whole
  request. Claude Code's Artifact tool ships `"pattern": "^[^ ]*$"` (a NUL
  escape in `file_paths`), and switching a Claude Code session to the meta
  provider failed every call with `Invalid JSON schema: ... is not valid under
  any of the schemas listed in the 'anyOf' keyword` (HTTP 400, live 2026-09-21
  in G:\ciel-Walkie). The meta adapter now rewrites such escapes to the
  equivalent ` ` form on both wires (Anthropic Messages and Responses)
  before the request goes out, leaving every other schema value - and every
  other provider - untouched.

- Muse Code now offers the same Native and Routed modes as Claude and Codex, and
  the launcher can inject credentials into the Muse process again. Select "Muse
  Native" or "Muse Routed" in the provider menu (`meta:native` / `meta:routed`)
  or use the launch menu's two Muse rows; routed mode is also the explicit
  `--ca-router` flag. Native launches hand Muse the configured Meta Model API
  key (Meta bills an API key ahead of the account login - pay-as-you-go), and a
  workspace without a key keeps the subscription login. Routed launches give
  Muse the router's token and pin the router base URL in Muse's settings
  (`endpoint_transport`, `auth = "bearer"`), because Muse 1.3.0 withholds its
  Meta bearer from a base URL that is off its sanctioned front door - a
  `--base-url` flag alone cannot be vouched, its own message says so. Native
  launches reset that pin again (the launcher's own entry only; every other
  setting, including the user's own MCP servers, is preserved). Credentials
  reach the Muse process inside WSL through `WSLENV` (Windows variables are
  otherwise invisible to `wsl -e`), and a Muse launch without `--ca-web-address`
  binds the router to the WSL-facing host address automatically. The API-key
  menu for the Meta provider also offers `muse login` (device code), status and
  logout, so the account token can be stored before the first session.

- Keep Claude Code's bypass permissions mode working for the Claude-in-Chrome
  MCP tools. Claude Code 2.1.278 gives that server a classifier "floor": in a
  bypassPermissions/auto session its tools are re-routed to the auto-mode
  classifier even though the session bypasses prompts, and when the classifier
  model cannot answer the call is denied fail-closed ("<model> is temporarily
  unavailable (rate-limited), so auto mode cannot determine the safety of
  mcp__claude-in-chrome__...", `toolDenialKind=automode-unavailable` — live
  2026-09-20 in G:\\ciel-Walkie, classifier model rate-limited through the
  router). The launcher now exports `CLAUDE_CHROME_CLASSIFIER_FLOOR=0` on every
  Claude Code launch (routed and Claude Native), since it always launches with
  `--dangerously-skip-permissions`; other MCP servers were never affected.
- Attach the router's MCP server to Muse Code launches so a Muse session can
  restart itself (`restart_session`), read channel inputs (`submit_input`) and
  report telemetry like a routed Claude/Codex launch does. Muse has no
  `--mcp-config` flag, so the launcher merges a `ciel-runtime-router` entry
  into `~/.config/muse/settings.json` - through WSL when Muse runs there - and
  removes it again on launches without a managed router. A loopback router uses
  the local token; a Muse session in WSL needs the router bound to a
  WSL-reachable address (`--ca-web-address`) and the launch log prints that
  remedy when the entry cannot be attached. `muse.router_mcp=false` disables
  the attach.
- Translate Claude-style session flags for Muse Code launches instead of
  handing them to Muse verbatim: `--continue`/bare `-c` becomes
  `muse resume --last`, `--resume`/`-r`/`--session-id <ref>` carry the
  reference into `resume <session-ref>`, and an argv that already names a
  subcommand keeps it and drops the flag; the launch log records the mapping.
  The prelaunch menu persists a Muse Code launch as the remembered choice, so
  the runtime used last stays the default selection, and the session-restart
  relaunch resumes Muse with `resume --last`.
- Resume the right session for Muse Code's `--continue`: Muse resolves
  `resume --last` through its session index, which can leave a real session
  invisible (`status=missing_metadata`), so the launch opened an empty session
  instead. The launcher now reads Muse's own TUI history (the
  `{"project": ..., "session": ...}` record the TUI writes on every submitted
  prompt) and resumes the session it names for this workspace, falling back to
  `--last`; history and settings reads decode as UTF-8 (the cp1252 default
  crashed the resolver on non-ASCII histories).
- Clear stale Muse Code session locks before a resume launch, resolve the
  session through the newest history entry whose directory still exists, and
  resolve a bare `muse resume` the same way. Muse answers a resume of a
  session whose `.session.lock` still names a pid that has died with "that
  session is already open in another window — pick another session" (live
  2026-09-19: after the WSL restart every killed session carried such a lock,
  so `--continue` could not restore the 15 MB omini-router session and landed
  in the empty session picker, which lists nothing on this host). The sweep
  removes locks whose pid is gone and whose host is this machine, and leaves
  locks held by a live pid alone; the history resolver skips session
  directories that no longer exist instead of resuming a dead reference.
- Support the several ways a message can be injected into Muse Code instead of
  a single terminal paste: an MSP session host (`muse serve`) the runtime owns,
  the interactive console proxy, headless `muse exec`, and Muse's cross-session
  message bus. Each path carries the parameters it can honour - busy
  disposition (`queue`/`steer`/`replace`), display-only text, reasoning effort,
  idempotent command ids, approval and user-input answers, prompt files, target
  sessions - and a path that cannot honour an option says so instead of
  degrading silently. Options come from `muse.injection` in the workspace
  config and can be overridden per message.
- Keep Responses Lite tool calls runnable end to end: a replayed call stored
  under its bare member name (`exec`) is now sent upstream under the aliased
  name the request declares (`functions__exec`), and a call that still comes
  back bare restores its namespace and custom-tool contract on the way to the
  client. Without this, a model echoing the history reached Codex as a plain
  function_call — "tool exec invoked with incompatible payload" for the
  code-mode tool and "unsupported call" for every other namespace member.
- Drop Codex's `additional_tools` input item before it reaches a provider even
  when the catalogue is empty: a resumed Codex turn can send `tools: []` at
  `input[0]`, and Meta rejects the item type itself, so the whole request
  answered 400 ``input[0]` did not match any supported type`. Definitions are
  still hoisted into `tools` when present.
- Stop transcript discovery from freezing a launch or the console proxy when
  the transcript store sits on a stalled relay: transcript scans (a WSL Muse's
  sessions live under `\\wsl.localhost\...` on Windows) run on one shared
  worker under a deadline and callers serve their cached view while a scan is
  stuck, and a relay error during glob iteration (WinError 995) is tolerated.
  A wedged WSL 9p relay made a `muse --continue` launch freeze right after the
  remote-instructions sync and, once launched, blocked the proxy poll loop in
  the same call.
- Bound the launcher's WSL probes so a wedged WSL mount fails fast instead of
  freezing a launch: `wsl.exe` translates the inherited workspace cwd before
  running anything, and that translation stalls indefinitely when a drvfs/9p
  mount is wedged (live: a `muse --continue` launch from `F:\aap.ezonebot` sat
  silently in `wsl -e sh -lc "command -v muse"` for 46 minutes). Muse
  discovery, the install check, a new pre-spawn workspace probe and the Muse
  settings sync now run from the user's home directory under a 20s deadline
  and report the `wsl --shutdown` remedy when WSL does not answer.
- Keep DeepSeek thinking-mode requests valid when the replayed history holds
  an assistant turn without a `thinking` block (a cross-provider turn, or a
  turn the router itself retried with thinking disabled): the adapter inserts
  a content-stable placeholder block instead of letting the upstream answer
  `The `content[].thinking` in the thinking mode must be passed back to the
  API` and kill the turn.
- Route Muse Code model traffic through the Ciel Router with
  `ciel-runtime muse --ca-router`: Muse receives `--base-url <router>/v1`
  (it posts OpenAI Responses to `/v1/responses`) plus the router's local token,
  so channel delivery, Web Chat, telemetry, live LLM options and the advisor
  apply to Muse sessions. This is the Model API (pay-as-you-go) path and needs
  a `meta` provider API key. On Windows, where Muse runs in WSL, the launch
  requires the router to be bound to a WSL-reachable address
  (`--ca-web-address`) and refuses with instructions otherwise.
- Keep the CLI profile out of isolated test runs: `CLAUDE_COMMANDS_DIR`,
  `CLAUDE_SETTINGS_PATH`, the gateway cache, the statusline script and the
  Codex prompts directory now resolve inside the isolated config directory, so
  a test sweep can no longer delete the user's slash commands (the unit group
  emptied ~/.claude/commands, /import-session included, on 2026-09-18).
- Restart the active CLI session with its session-continue argument:
  `ciel-runtime restart-session` and the `restart_session` tool on the
  `ciel-runtime-router` MCP server queue a request that the launcher owning the
  CLI child consumes - it terminates the CLI and relaunches it with
  `--continue` (Claude Code) or `resume --last` (Codex), so the conversation
  resumes instead of starting over. Routed launches attach the router MCP
  server by default so a session can restart itself
  (`claude_code.router_mcp=false` restores the previous behavior).
- Refresh the Alibaba Model Studio Singapore plan catalogs with
  `qwen3.8-flash`, `deepseek-v4.1-flash`, `deepseek-v4-pro-0813`,
  `deepseek-v4-flash-0731` and `glm-5.3`, and merge them into existing
  configurations (`alims-intl`, `alitoken`, `alitoken-individual`).
- Fix `install.sh` ignoring `$PREFIX` for Windows-style `CIEL_RUNTIME_HOME`
  paths: the snapshot guard now strips backslash separators, so an install no
  longer overwrites the pinned snapshot directory a running session uses.

## 0.2.47 — 2026-09-12

- Report non-native upstream authentication failures on Responses routes as
  HTTP 424 dependency failures, preserving the provider, upstream HTTP 401,
  error type and message. Prevent Codex from hiding these failures behind an
  unrelated ChatGPT token refresh. Native OpenAI and router access authentication
  retain their original HTTP semantics.

## Earlier unreleased changes

- Allow complete transcript records larger than the batch target (separate
  max_record_bytes memory bound, default 16 MiB, configurable up to 64 MiB).
- Forward structured runtime errors to the shared event stream and display
  received errors in Web Chat without feeding them back into CLI input.

## 0.2.43 — 2026-09-08

- Isolate child ConPTY Win32-input and mouse-reporting modes from the parent
  Windows terminal. Preserve display controls, bracketed paste and Unicode.
- Explicitly reset Win32-input mode on startup/shutdown and restore the parent
  console even if closing the pseudo-console fails.

## 0.2.42 — 2026-09-08

- Preserve fragmented OSC palette responses and other VT control strings as
  complete frames in the Windows input bridge. Prevent RGB palette replies
  from appearing in the Codex draft; retain literal text and bounded buffering.

## 0.2.41 — 2026-09-07

- Automatically authenticate Codex model and Ciel MCP requests to LAN-bound
  routers using a separate process-local header. Preserve native OpenAI
  authorization and strip Ciel credentials before forwarding upstream.
- Reassemble fragmented Windows console VT input sequences before forwarding
  them to ConPTY, preventing split paste boundaries from entering the Codex
  draft as text. Preserve literal text and standalone Escape (100ms idle bound).

## 0.2.40 — 2026-09-07

- Authenticate internal router health checks when the web backend uses a
  specific LAN address. Preserve the external listener and authentication
  requirements instead of reporting an authenticated running server as down.

## 0.2.39 — 2026-09-07

- Fix native Codex startup failing with `invalid transport` when DuckDuckGo or
  web_fetch is not registered. Inspect the effective workspace configuration
  before adding process-only disabling overrides; never modify global or
  workspace TOML. Concurrent non-native sessions retain their MCP settings.

## 0.2.38 — 2026-09-07

- Disable inherited DuckDuckGo and web_fetch MCP servers with per-launch
  overrides for native Codex (direct/routed and app-server), without editing
  global settings or changing non-native provider launches.
- Emit URL-only web search result events over the existing `tool.call` event
  stream, parsing Claude search result links and available Codex response
  sources. Persist bounded call correlation and result deduplication state.
- Select Ciel-managed MCP tools by native/non-native launch mode without
  filtering user MCP definitions. Keep generated DuckDuckGo/fetch tools out
  of Anthropic launches even when Ciel web search is explicitly enabled.
- Make Windows ConPTY prompt-render detection ANSI- and UTF-8-aware, and make
  unconfirmed TUI delivery fail closed without retyping, ASCII sentinel wakes,
  or automatic router fallback. Runtime Input requests now expose durable
  `queued -> submitted -> replied|failed` status queries and real-time events;
  unresolved earlier requests block later TUI drafts. ConPTY resize failures
  and post-resize redraw observations are logged explicitly.
- Add `raw_injection=true` to the Web Chat message APIs so a caller can inject
  only the exact `message` text without an envelope, attachment projection, or
  response-routing instruction, independently of input transport and response
  destination.
- Publish normalized Claude, Codex, Muse Code, and routed-provider tool-call
  starts as `tool.call` observability events, with incremental transcript cursors and
  duplicate call-ID suppression. Add authenticated WebSocket event streaming at
  `/ca/events/ws`, including `after`, `level`, and `category` filters.

- Repair resumed Codex Responses history whose item IDs contain characters the
  OpenAI backend rejects, and discard projected encrypted reasoning that the
  destination backend cannot authenticate instead of rejecting it one item per
  retry.

- Add Muse Code as a native Ciel runtime through `ciel-runtime muse`, including
  official installer discovery, Windows WSL2 execution, Muse 1.3 model and
  reasoning flags, launch-menu/CLI selection, channel-proxy input, and remote
  AGENTS.md synchronization. Native launches remove `META_API_KEY` and
  `MODEL_API_KEY` so Muse browser sign-in remains eligible for Muse Code
  subscription billing instead of silently switching to API pay-as-you-go.
  Normal Muse sessions now include the CLI's native `--yolo` option by default,
  while utility subcommands remain side-effect-free passthrough commands.
- Make `session_socket` the explicit default for Web Chat and every Runtime
  Input Gateway source. When a runtime has no usable Claude messaging socket,
  idle delivery now falls back to TTY; an active turn retains the durable input
  until terminal injection is safe. Explicit TTY and router selections remain.
- Improve Meta Muse Spark cache reuse for Codex Responses sessions by adding
  the provider-documented `24h` retention hint when Codex supplies a stable
  `prompt_cache_key`. Cache activity now records privacy-safe request-shape
  fingerprints so intermittent misses can be distinguished from prefix/tool
  changes without logging prompt contents.
- Complete Meta Muse Spark's native agent surface across Responses, Chat
  Completions, and Messages. Hosted `web_search`/`tool_search`, deferred tools,
  multimodal request blocks, and streaming `/v1/files` upload/list/download/
  delete routes now pass through without lossy protocol conversion; Muse
  compatibility probes reserve enough output budget for reasoning tool calls.
- Add Meta Muse Spark 1.3 and `muse-spark-1.3-contributor` as first-class
  Meta Model API models. New configurations default to 1.3, existing catalogs
  are migrated without overwriting the selected model, and Codex/Claude receive
  the documented 1M context and `minimal` through `xhigh` reasoning controls.
- Improve Alibaba Singapore Token Plan cache reuse for Codex: stateless
  full-history Responses requests now use Qwen's implicit prefix cache instead
  of forcing the response-ID session-cache header, while oversized requests
  align their summarized prefix to pair-safe 24-item checkpoints.
- Deliver Web Chat, configured external event streams/webhooks, and Ciel MCP
  `submit_input` calls to interactive Claude Code sessions through Claude's
  authenticated session socket by default. Windows named pipes and Unix
  AF_UNIX sockets are supported; explicit TTY and router overrides remain.
- Add Claude Fable 5.1 to the Anthropic catalog and model policy.
- Stop forcing current Anthropic 1M-default models down to a 200K Claude Code
  auto-compaction window when their configured model ID has no legacy `[1m]`
  marker. Routed Opus 4.6+ / Opus 5, Sonnet 4.6+ / Sonnet 5, and current
  Fable/Mythos models now follow Anthropic's documented default 1M capacity;
  their Claude-facing gateway aliases carry the local `[1m]` context hint even
  when the selected upstream ID does not. Legacy models such as Sonnet 4.5 and
  Haiku 4.5 remain at 200K.
- Advertise provider descriptions in the gateway model catalog for Claude Code
  2.1.257 and later model-picker discovery.
- Apply each routed provider's configured subagent model to every Claude Code
  2.1.257+ subagent with the new force-model environment switch.

## 0.2.37 — 2026-09-01

- Add the authenticated remote runtime bridge with shared OpenAI-compatible and
  Anthropic-compatible endpoints, router-host credential ownership, streaming
  conversion, and remote provider/model selection.
- Add durable OTLP log ingestion with appendable named files, cursor-based
  reads, rolling/TTL retention, and lightweight agent notifications.
- Harden external message delivery, Windows console input cleanup, Codex exit
  diagnostics, transcript memory bounds, and routed stream recovery.
- Add Alibaba Model Studio Kimi K3 metadata and correct Token Plan native
  Anthropic routing to `/apps/anthropic/v1/messages`.

- Neutralize stale Windows Console/ConPTY mouse, focus, and bracketed-paste
  modes at safe startup/cleanup boundaries without filtering F9 or normal
  bracketed-paste input. Legacy consoles receive no raw reset escape text when
  VT output activation fails, and all child/console cleanup steps remain
  best-effort after setup or runtime errors.
- Import the fresh Start Plan JWT written by the official ZCode 0.16.5 OAuth
  init/poll flow from its encrypted shared credential store. Start Plan login
  now delegates to that official flow instead of reusing a stale Desktop
  provider snapshot; the Desktop selection remains an import fallback.
- Separate Z.AI Start Plan from Coding Plan using the installed official ZCode
  Desktop 3.9.1 contract. Start Plan imports its selected Desktop JWT and sends
  Anthropic Messages to
  `https://zcode.z.ai/api/v1/zcode-plan/anthropic/v1/messages`; Coding Plan keeps
  its own CLI credential and documented `https://api.z.ai/api/anthropic` base.
- Rebuild the request-scoped Start Plan verification flow from the installed
  ZCode bundle: fetch the official client CAPTCHA configuration, use the
  official Aliyun SDK, and attach fresh verification, region, and session
  headers to each upstream attempt.

## 0.2.36 — 2026-08-24

- Align the Aliyun CAPTCHA page with the documented V3 callback contract:
  submit `CaptchaVerifyParam` only from `success`, ignore later callbacks once
  submission starts, and release the model request only after the accepted
  result socket has completed `shutdown_request`.

## 0.2.35 — 2026-08-24

- Finalize the state-bound Z.AI Start Plan CAPTCHA HTTP response before the
  one-shot local receiver releases the paused model request, preventing the
  browser from reporting `Failed to fetch` after Ciel Runtime accepted the
  verification result.

## 0.2.34 — 2026-08-24

- Match ZCode's request-time CAPTCHA interaction lifecycle: pause the active
  model request, expose the state-bound Aliyun verification URL in the attached
  Codex/Claude terminal, and continue the same request after verification.
- Keep CAPTCHA notices out of agent prompt input and channel wake submission;
  the common terminal proxy displays request, completion, failure, and timed
  reminders without synthesizing Enter.
- Persist only the short-lived interaction state in the workspace router
  instance and replace it atomically so remote/browserless hosts can surface a
  pending challenge without persisting the returned CAPTCHA header.

## 0.2.33 — 2026-08-24

- Send `User-Agent: ZCode/<configured app version>` for every Z.AI provider
  profile, not only Start Plan.
- Match ZCode's Anthropic Start Plan authentication wire contract by sending
  the same credential in both `Authorization: Bearer` and `x-api-key`.
- Allow an explicitly configured remote CAPTCHA receiver port to be reused by
  consecutive model requests after the prior receiver shuts down.

## 0.2.32 — 2026-08-24

- Keep Z.AI Start Plan wire identity aligned with the installed ZCode app:
  `User-Agent: ZCode/3.8.1` and the OAuth JWT in `Authorization: Bearer`, without
  adding `X-Api-Key`.
- Add opt-in remote CAPTCHA callback settings for browserless hosts: bind host,
  fixed/dynamic port, public HTTP(S) origin, and timeout are configurable through
  `ciel-runtimectl provider-options` or environment variables.
- Preserve loopback-only behavior by default and retain the state-bound,
  one-request CAPTCHA result receiver when remote callback access is enabled.

## 0.2.31 — 2026-08-24

- Force Z.AI Start Plan OAuth through the state-bound
  `http://localhost:9899/callback` authorization-code flow even when ZCode's
  hosted CLI init endpoint is available; Coding Plan keeps its hosted polling
  flow and existing 404 fallback.

## 0.2.30 — 2026-08-24

- Enabled Z.AI Start Plan routed clients by acquiring a fresh request-scoped
  verification value through the official Aliyun CAPTCHA browser SDK before
  every upstream attempt; verification results return only to a state-bound
  loopback receiver and are never persisted.
- Refresh Start Plan CAPTCHA headers independently for retries, serialize
  concurrent verification requests, and keep every other provider isolated
  from the Start Plan-only headers.
- Route Codex Responses through the Start Plan gateway's verified Anthropic
  Messages endpoint; the advertised OpenAI base currently exposes no standard
  Responses or Chat Completions route.
- Accept both native Win32 and ConPTY/SSH VT arrow-key sequences in Windows
  prelaunch menus, including the provider environment menu shown after OAuth.

## 0.2.29 — 2026-08-24

- Split Z.AI general API, Coding Plan, and Start Plan into independent provider
  profiles so OAuth login never overwrites the legacy/manual `zai` API key.
- Added the verified general API and Coding Plan OpenAI/Anthropic endpoints and
  plan-scoped `zai-oauth --profile coding-plan|start-plan` credential handling.
- Added official GLM-5.1, GLM-5.2, and GLM-5.3 context/output profiles.
- Registered the installed ZCode Start Plan endpoints and JWT credential shape,
  but fail launch explicitly because a live request proved that the private
  runtime's fresh Aliyun CAPTCHA header is required; Ciel does not fabricate or
  bypass it.

## 0.2.28 — 2026-08-24

- Replaced manual `zcode://` callback pasting in the Z.AI authorization-code
  fallback with a one-shot, state-bound listener at
  `http://localhost:9899/callback`.
- Validate the exact callback host, port, path, and state before token exchange;
  reject occupied ports, unrelated paths, oversized request targets, and stale
  callbacks without changing the stored credential.
- Use the same localhost redirect URI for authorization and token exchange, and
  return a secret-free browser completion page.

## 0.2.27 — 2026-08-24

- Repair Codex startup only when an invalid TOML file contains equivalent MCP
  `http_headers` in both a legacy child table and a managed inline table;
  preserve a timestamped backup before the atomic rewrite.
- Reject a pasted Z.AI authorization-page URL with explicit callback guidance
  and keep the prelaunch API-key panel alive when OAuth validation fails.

## 0.2.26 — 2026-08-24

- Added ZCode as a first-class launch client in the interactive menu,
  `ciel-runtime zcode`, `ciel-runtimectl launch-zcode`, and `--ca-runtime zcode`.
- Routes ZCode through the selected Ciel provider with a workspace-isolated
  ZCode home and custom Anthropic-provider configuration, without overwriting
  the user's normal ZCode configuration.
- Shares Z.AI OAuth Coding Plan credentials across ZCode, Claude, Codex, AGY,
  and other routed clients; ZCode TUI OAuth results are imported after exit.
- Added Z.AI OAuth login/status/logout actions to the provider API-key panel.
- Restores Windows bracketed-paste mode on runtime exit to prevent literal
  `ESC[200~` / `ESC[201~` markers from leaking into the parent prompt.

## 0.2.25 — 2026-08-23

- Added the ZCode wrapper's authorization-code contract as a cross-platform manual
  callback fallback when the ZCode CLI init endpoint returns HTTP 404.
- Validates the callback target and OAuth state before token exchange, retains
  transient tokens in memory, and leaves configuration unchanged on cancellation.

## 0.2.24 — 2026-08-23

- Added cross-platform Z.AI OAuth login through ZCode's CLI init/poll contract and
  Coding Plan API-key resolution. Transient OAuth tokens remain in memory; Ciel
  persists only the resolved API key through its existing credential store.
- Added `ciel-runtimectl zai-oauth login|status|logout` with `--no-browser` support,
  secret-free errors, and transaction-safe failure behavior.
- Added official `glm-5.3` model metadata: 1M context, 128K maximum output, mandatory
  thinking, and `low`/`high`/`max` reasoning-effort normalization.

## 0.2.23 — 2026-08-23

This release promotes 41 commits developed and validated after `0.2.22`. The
range changes 110 files with 9,990 insertions and 256 deletions.

### Workspace memory and remote context

- Isolated downloaded memory by launch workspace instead of sharing one global tree.
- Synchronized manifest-defined memory into the actual runtime working directory.
- Added atomic download/overwrite support for OKF, Markdown, JSON, YAML, TOML, and text files.
- Appended verified memory-root/index guidance to native instructions and routed system context.
- Kept the memory pointer last through instruction refresh and wire-level prompt truncation.
- Projected memory paths relative to the workspace so replicated projects remain portable.

### External messages and terminal delivery

- Restored complete routed SSE message bodies in Codex wake prompts.
- Added prompt-render detection and bounded retry for cold-start and deferred Windows ConPTY submissions.
- Preserved Unicode, whitespace, prompt offsets, and submitted-turn evidence across retries.
- Isolated Windows installer state and repaired stale temporary runtime pins.
- Preserved parallel tool results and rejected invalid replayed tool names before upstream submission.
- Recovered turns stopped by the repeated-tool guard without repeating the completed side effect.
- Restored Claude's stateless internal Ciel MCP launch configuration and `/ca/mcp` POST tool endpoint.

### Transcripts and compaction

- Added incremental transcript-delta webhooks with CloudEvents, durable cursors, retry, and compaction-boundary events.
- Sanitized legacy Anthropic history containing empty `tool_use.name` values so affected sessions can compact and continue.

### Providers and models

- Aligned Alibaba Model Studio Singapore `qwen3.8-max` context limits and workspace endpoint migration.
- Kept Alibaba OpenAI-compatible and Anthropic-compatible request wires distinct.
- Added OpenRouter and OpenCode Zen/Go routes for Ox Alpha/free catalog aliases.
- Forwarded supported OpenRouter reasoning-effort values instead of dropping them.
- Added the TaBiAI/Tabitoken provider with separate Anthropic Messages and OpenAI Chat endpoints and its verified model catalog.

### Usage observability

- Added a workspace-scoped SQLite usage ledger for routed requests.
- Added authenticated event, resumable SSE stream, and time-range snapshot endpoints.
- Added per-consumer API keys with scopes, expiry, digest-only storage, and revocation.
- Added outbound CloudEvent delivery with per-endpoint durable cursors, stable idempotency keys, and retry after failed delivery.
- Added interval audit snapshots, including a daily default, grouped by provider, model, and runtime.
- Added rotation-safe backfill from earlier workspace JSONL usage logs and explicit legacy paths.
- Added equivalent startup environment variables and persistent `ciel-runtimectl` configuration commands.

### Documentation and verification

- Added evidence journals for WING, delluhiold, Hyundai, Alibaba, OpenRouter,
  TaBiAI, remote memory, transcript delivery, and usage observability incidents.
- Made usage backfill tests platform-native so the same contract passes on Windows and Linux CI.

### Complete commit ledger

Every audited pre-release commit between `0.2.22` (`b7ea382`) and the release
preparation commit is listed below in chronological order.

- `60866dc` docs: trace external SSE wake-only delivery
- `13f5d91` fix: isolate remote memory to project workspaces
- `5e5bdec` fix: load remote memory from workspace state
- `6648365` fix: sync remote memory into launch workspace
- `21872ed` fix: keep memory pointer last in system prompt
- `c4071ef` fix: restore memory pointer after wire truncation
- `72a2474` fix: show routed SSE bodies in Codex wakes
- `98665f2` docs: record WING SSE wake verification
- `fc290a0` fix: retry Codex wake submission on ConPTY
- `b410b4c` fix: wait for Codex prompt render before submit
- `e4b86e6` docs: record Codex wake submit verification
- `fe7c4b0` feat: align Alibaba Singapore Qwen3.8
- `c8d920e` docs: record Qwen3.8 nightly verification
- `4eab5fb` docs: record runtime deployment diagnostics
- `5d24d79` fix: preserve parallel tool turns in routed sessions
- `5a43567` fix: repair stale Windows runtime pins
- `f6f7a27` fix: isolate Windows installer state
- `511148d` fix: drop invalid replayed tool names
- `87525c6` fix: wait for cold-start wake render
- `fad60f5` fix: track ConPTY prompt render offsets
- `f357b91` fix: retry deferred wake submissions
- `39f1119` fix: preserve wake render whitespace
- `46d0e4e` docs: record WING wake submission verification
- `bbf2181` fix: recover repeated tool guard turns
- `b70a228` feat: stream transcript deltas to webhooks
- `d7d9369` fix: sanitize invalid Anthropic tool history
- `5223153` docs: record delluhiold compaction verification
- `f62a72c` docs: record live compaction recovery
- `ce72ccc` fix: align Alibaba dual endpoint request wires
- `28ef138` feat: append remote memory guidance to system context
- `22a3006` fix: project remote memory paths relative to workspace
- `849814b` feat: add Ox Alpha provider routes
- `70c5d32` fix: sync OpenCode model endpoint catalog
- `65e69f1` docs: record Ox Alpha deployment evidence
- `c243e75` fix: forward OpenRouter reasoning effort
- `c37d0e4` docs: record OpenRouter effort deployment
- `d81eb00` feat: add Tabitoken provider
- `f98310b` docs: record Tabitoken deployment
- `4d1b68d` feat: add durable usage observability
- `45a9456` test: use platform-native backfill paths
- `549e6a6` docs: record usage observability deployment

## 0.2.22 — 2026-08-20

- Published the previous stable runtime baseline. See commit `b7ea382`.
