"""Independent first-screen Work and side-intake selection panels."""
from .work_live_settings import UNREADABLE, settings
from .work_parallel_menu import RANGES as _PARALLEL_RANGES
from .recent_menu_text import menu_text


BOOLEANS = {'work_mode', 'work_plan_approval_ask', 'work_auto_continue',
            'work_completed_auto_delete', 'work_parallel_enabled', 'work_parallel_paused',
            'work_discovery_enabled', 'work_discovery_test_default_override', 'work_side_intake_enabled',
            'work_workflow_enabled', 'work_gate_check_enabled',
            'claude_dangerous_rm_auto_allow'}
# Numeric settings accept any integer in the shared validator range through
# Other (Edit). A fixed list alone made valid values such as P1=6 unreachable
# from the menu while ctl/REST accepted them. The bounds come from the write
# authorities (work_parallel_menu.RANGES) and only phrase the hint here.
NUMBER_RANGES = {**_PARALLEL_RANGES, 'work_gate_check_minutes': (0, 1440), 'work_worktree_retention_days': (0, 365),
                 'work_parallel_total_limit': (1, 80), 'work_sow_minutes': (0, 1440), 'work_fork_review_min': (0, 10),
                 **{f'work_fork_review_min_p{n}': (0, 10) for n in range(6)},
                 **{f'work_parallel_start_delay_p{n}': (0, 3600) for n in range(6)}}
NUMBER_PRESETS = {
    **{f'work_parallel_p{n}_limit': (1, 2, 3, 4, 5, 8, 10, 16) for n in range(1, 6)},
    'work_parallel_total_limit': (1, 2, 3, 4, 5, 8, 10, 16),
    'work_parallel_launches_per_minute': (1, 2, 4, 8, 16, 30, 60),
    **{f'work_parallel_start_delay_p{n}': (0, 30, 60, 180, 300, 420, 540, 900) for n in range(6)},
    'work_gate_check_minutes': (0, 1, 2, 5, 10, 15, 30, 60),
    'work_worktree_retention_days': (0, 1, 3, 7, 14, 30, 90),
    'work_sow_minutes': (0, 5, 10, 15, 20, 30, 60),
    'work_fork_review_min': (0, 1, 2, 3, 4, 5, 7, 10),
    **{f'work_fork_review_min_p{n}': (0, 1, 2, 3, 4, 5, 7, 10) for n in range(6)},
}
RANGE_HINT = {
    'en': 'Other: any integer from {low} to {high}.',
    'ko': '기타: {low}~{high} 사이의 정수를 입력할 수 있습니다.',
    'ja': 'その他: {low}〜{high} の整数を入力できます。',
    'zh': '其他：可输入 {low} 到 {high} 之间的整数。',
}
LANGUAGES = ('en', 'ko', 'ja', 'zh')


def panel_rows(config, *, side=False):
    state = settings(config, {}, None)
    # sse_injection_mode is projected by the shared settings path itself. Keep
    # raw compatibility keys out of the first-screen menu, but do not duplicate
    # or synthesize any row here.
    selected = [r for r in state['settings'] if r['key'] not in ('work_side_intake_enabled', 'work_side_intake_type')]
    info = [] if side else fork_watch_rows(config)
    # An operator action, not a setting (2026-11-18): discard failed side receipts.
    action = [DISCARD_TEXT[_language(config)][0]] if side else []
    storage_label = {'en': 'Work / Side SQLite storage', 'ko': 'Work / Side SQLite 저장소',
                     'ja': 'Work / Side SQLite ストレージ', 'zh': 'Work / Side SQLite 存储'}[_language(config)]
    return ([r['label'] + ': ' + shown_value(config, r) for r in selected] + info + action
            + [storage_label, menu_text('state_back', config.get('language', 'en'))],
            [r['key'] for r in selected] + ['__info__'] * len(info) + ['__discard_failed__'] * len(action)
            + ['__storage__', 'back'])


# The side settings panel's discard action and its confirmation (en, ko, ja, zh).
DISCARD_TEXT = {
    'en': ('Discard failed side receipts…', 'Discard every failed side receipt of this workspace '
           '(never retried, not forwarded to main, kept for audit)', 'Discarded {discarded} failed side receipt(s) in '
           '{sessions} session(s); {skipped_leased} held by a side actor were skipped.'),
    'ko': ('실패한 사이드 영수증 폐기…', '이 워크스페이스의 실패한 사이드 영수증을 모두 폐기 '
           '(재시도·메인 전달 없음, 감사용으로 보존)', '실패한 사이드 영수증 {discarded}건 폐기 ({sessions}개 세션), '
           '사이드 액터가 잡고 있던 {skipped_leased}건은 건너뜀.'),
    'ja': ('失敗したサイド受付を破棄…', 'このワークスペースの失敗したサイド受付をすべて破棄 '
           '(再試行・メインへの転送なし、監査用に保持)', '失敗したサイド受付 {discarded} 件を破棄 ({sessions} セッション)、'
           'サイドアクターが保持中の {skipped_leased} 件はスキップ。'),
    'zh': ('丢弃失败的侧边回执…', '丢弃本工作区所有失败的侧边回执 '
           '(不再重试、不转交主会话，保留供审计)', '已丢弃 {discarded} 条失败的侧边回执（{sessions} 个会话），'
           '侧边执行者持有的 {skipped_leased} 条已跳过。'),
}


def discard_failed_rows(config):
    text = DISCARD_TEXT[_language(config)]
    return [text[1], 'Isolate corrupt side state (exact originals archived; never replayed)',
            menu_text('state_back', config.get('language', 'en'))], ['__confirm_discard__', '__confirm_corrupt__', 'back']


def run_discard_failed(config, state_dir=None, *, category=None, session_id=None):
    from .runtime_paths import WORKSPACE_STATE_DIR
    from .side_intake_processing import discard_failed, discard_failed_workspace
    root = state_dir if state_dir is not None else WORKSPACE_STATE_DIR
    if session_id:
        result = {**discard_failed(root, session_id, category=category), 'sessions': 1}
    else:
        result = discard_failed_workspace(root, category=category)
    return DISCARD_TEXT[_language(config)][2].format(**result), result


# Read-only router fork watch rows (no setting): per persisted session, the
# counts, last notice time and its key; never transcript text or agent ids.
FORK_WATCH_TEXT = {
    'en': ('Fork watch', 'ended', 'active', 'unknown', 'orphaned', 'last notice', 'none', 'no observed session', 'more'),
    'ko': ('포크 감시', '종료', '진행', '알 수 없음', '고아', '마지막 알림', '없음', '관측된 세션 없음', '더 있음'),
    'ja': ('フォーク監視', '終了', '実行中', '不明', '孤立', '最終通知', 'なし', '観測済みセッションなし', '件以上'),
    'zh': ('分支监视', '已结束', '进行中', '未知', '孤立', '最近通知', '无', '没有已观测的会话', '更多'),
}


def fork_watch_rows(config):
    from pathlib import Path
    from .fork_turn_watch import status_rows
    from .runtime_paths import CONFIG_DIR
    title, ended, active, unknown, orphaned, last, none, empty, more = FORK_WATCH_TEXT[_language(config)]
    try:
        listing = status_rows(Path(CONFIG_DIR))
    except OSError:
        listing = {'sessions': [], 'more': 0}
    rows = []
    for view in listing['sessions']:
        counts = view['counts']
        notice = (f"{view['last_notice_at']} ({view['last_notice_key']})" if view['last_notice_at'] else none)
        rows.append(f"{title} {view['session'][:15]}…: {ended} {counts['ended']} · {active} {counts['active']} · "
                    f"{unknown} {counts['unknown']} · {orphaned} {counts['orphaned']}; {last} {notice}")
    if listing['more']:
        rows.append(f"{title}: +{listing['more']} {more}")
    return rows or [f'{title}: {empty}']


def shown_value(config, row):
    """Readable text for one typed settings row (menus and ctl text output)."""
    if row.get('status') == UNREADABLE:
        return UNREADABLE
    value = row.get('value')
    if isinstance(value, bool):
        return menu_text('state_on' if value else 'state_off', _language(config))
    return '' if value is None else str(value)


# Each row is English, Korean, Japanese and Chinese. Descriptions explain the
# effect of the setting; value-specific text is appended by description().
DESCRIPTIONS = {
    'work_side_intake_enabled': ('Enable durable side intake for external SSE events.', '외부 SSE 이벤트의 내구성 사이드 접수를 켭니다.', '外部 SSE イベントの永続サイド受付を有効にします。', '为外部 SSE 事件启用持久化侧边接收。'),
    'work_side_intake_type': ('session injects into the main conversation; btw_with_mcp admits the event to the durable side inbox.', 'session은 메인 대화에 주입하고 btw_with_mcp는 이벤트를 내구성 사이드 접수함에 등록합니다.', 'session はメイン会話へ注入し、btw_with_mcp はイベントを永続サイド受信箱へ登録します。', 'session 注入主对话；btw_with_mcp 将事件登记到持久化侧边收件箱。'),
    'work_side_intake_reply_connectors': ('Host-owned source reply routes. Walkie preset: {source, receiver_id, preset:"walkie", server}; source "*" covers every conversation of that receiver; other sources use server/tool/arguments. This route carries the host result reply; the side actor may also send a requested ACK or short answer itself through its Walkie tools.', '호스트가 소유하는 원문 응답 경로입니다. Walkie 프리셋: {source, receiver_id, preset:"walkie", server}; source "*"는 그 수신기의 모든 대화에 적용됩니다; 다른 소스는 server/tool/arguments를 사용합니다. 이 경로는 호스트의 결과 회신입니다. 사이드 액터도 요청받은 ACK나 짧은 답은 Walkie 도구로 직접 보낼 수 있습니다.', 'ホスト所有の返信経路です。Walkie プリセット: {source, receiver_id, preset:"walkie", server}。source "*" はその受信機の全会話に適用。他は server/tool/arguments。この経路はホストの結果返信です。サイドアクターも依頼された ACK や短い返答は Walkie ツールで直接送信できます。', '主机所有的源回复路径。Walkie 预设：{source, receiver_id, preset:"walkie", server}；source "*" 适用于该接收器的所有会话；其他源使用 server/tool/arguments。此路径是主机的结果回复；侧边执行者也可以通过 Walkie 工具直接发送被要求的 ACK 或简短回复。'),
    'work_side_intake_session': ("fork inherits main's whole conversation; fresh starts an empty conversation with main's system prompt and MCP tools. Applies from the next side event.", 'fork는 메인 대화 전체를 물려받고, fresh는 메인과 같은 시스템 프롬프트와 MCP 도구로 빈 대화에서 시작합니다. 다음 사이드 이벤트부터 적용됩니다.', 'fork はメインの会話全体を引き継ぎ、fresh はメインと同じシステムプロンプトと MCP ツールで空の会話から始めます。次のサイドイベントから適用されます。', 'fork 继承主会话全部内容；fresh 以与主会话相同的系统提示和 MCP 工具从空会话开始。从下一个侧边事件起生效。'),
    'work_side_intake_instruction': ('The whole instruction every native side fork receives. Empty uses the built-in default; a saved text replaces it, so edit the full text (the web editor opens with it). Each SSE fork inherits the main context, tools and permissions. Keep the JSON answer contract or side events fail; the text never grants execution approval.', '모든 네이티브 사이드 포크가 받는 지침 전문입니다. 비어 있으면 내장 기본값을 쓰고, 저장한 글은 기본값을 통째로 대체하므로 전문을 수정하십시오(웹 편집기는 전문을 띄워 줍니다). 각 SSE 포크는 메인 컨텍스트·도구·권한을 그대로 상속합니다. JSON 답변 규약은 유지해야 하며, 그렇지 않으면 사이드 이벤트가 실패합니다. 이 글은 실행 승인이 되지 않습니다.', '各ネイティブサイドフォークが受け取る指示の全文です。空の場合は内蔵の既定値を使い、保存した文は既定値全体を置き換えるため、全文を編集してください（Web エディタは全文を表示します）。各 SSE フォークはメインのコンテキスト・ツール・権限を継承します。JSON 回答規約は維持してください。維持しないとサイドイベントが失敗します。この文は実行承認にはなりません。', '每个原生侧边分叉收到的完整指令。为空时使用内置默认值；保存的文本会整体替换默认值，因此请编辑全文（网页编辑器会显示全文）。每个 SSE 分叉继承主会话的上下文、工具和权限。必须保留 JSON 回答约定，否则侧边事件会失败。此文本不构成执行批准。'),
    'work_mode': ('Plan and execute queued work in this workspace; disabling keeps existing records.', '이 작업공간의 작업 계획·실행을 관리합니다. 꺼도 기존 기록은 보존합니다.', 'このワークスペースのキュー済み作業を計画・実行します。無効にしても既存記録は保持します。', '规划并执行此工作区中的排队任务；关闭后仍保留现有记录。'),
    'sse_injection_mode': ('session injects normal conversation input. btw_with_mcp uses the durable disk inbox without interrupting the main turn; this is not execution approval.', 'session은 일반 대화 입력으로 주입합니다. btw_with_mcp는 메인 응답을 끊지 않고 내구성 디스크 접수함을 사용합니다. 실행 승인은 아닙니다.', 'session は通常の会話入力として注入します。btw_with_mcp はメインターンを中断せず永続ディスク受信箱を使います。実行承認ではありません。', 'session 作为普通对话输入注入；btw_with_mcp 使用持久化磁盘收件箱且不中断主轮次。这不是执行审批。'),
    'work_plan_approval_ask': ('ask requires manual user approval before executing a new plan. auto approves plans automatically; it does not mean “no approval”.', 'ask는 새 계획 실행 전에 사용자의 수동 승인을 요구합니다. auto는 계획을 자동 승인하며 “승인 없음”이라는 뜻이 아닙니다.', 'ask は新しい計画の実行前にユーザーの手動承認を求めます。auto は計画を自動承認し、「承認なし」という意味ではありません。', 'ask 要求用户在执行新计划前手动审批；auto 会自动审批计划，并不表示“无需审批”。'),
    'work_auto_continue': ('Continue runnable approved work automatically; explicit waits remain.', '승인된 실행 가능 작업을 자동으로 이어갑니다. 명시적 대기는 유지합니다.', '実行可能な承認済み作業を自動継続します。明示的な待機は維持します。', '自动继续可运行且已审批的任务；显式等待仍会保留。'),
    'work_completed_auto_delete': ('Expire completed records after 24 hours; unfinished work is preserved.', '완료 기록을 24시간 후 만료시킵니다. 미완료 작업은 보존합니다.', '完了記録を24時間後に失効させます。未完了の作業は保持します。', '已完成记录在 24 小时后过期；未完成任务会保留。'),
    'work_parallel_enabled': ('Allow concurrent workers; this is not a queue registration limit.', '병렬 작업자 실행을 허용합니다. 큐 등록 개수 제한이 아닙니다.', '並行ワーカーを許可します。キュー登録数の制限ではありません。', '允许并发工作器；这不是队列登记数量限制。'),
    'work_parallel_paused': ('Pause new worker launches without terminating running workers.', '새 작업자 실행만 일시정지하며 실행 중 작업자는 종료하지 않습니다.', '新しいワーカーの起動を一時停止し、実行中のワーカーは終了しません。', '暂停启动新的工作器，但不会终止正在运行的工作器。'),
    'claude_dangerous_rm_auto_allow': ("On by default: Claude Code's dangerous delete prompt is answered allow in bypass sessions, so an unattended session never waits on it. Off restores the prompt. Applies to Claude sessions launched afterwards.", '기본 켜짐: bypass 세션에서 Claude Code의 위험한 삭제 확인을 자동 허용해 무인 세션이 멈추지 않습니다. 끄면 확인이 다시 뜹니다. 이후 실행하는 Claude 세션부터 적용됩니다.', '既定オン: bypass セッションで Claude Code の危険な削除確認を自動許可し、無人セッションが止まりません。オフにすると確認が戻ります。以後起動する Claude セッションから適用されます。', '默认开启：在 bypass 会话中自动允许 Claude Code 的危险删除确认，无人值守会话不会停住。关闭后恢复确认。之后启动的 Claude 会话生效。'),
    'work_gate_check_enabled': ('Automatic gate checker rounds, separate from SSE side intake. An operator run (web, REST, ctl) works either way.', '자동 게이트 체커 회차입니다. SSE 사이드 접수와 별개입니다. 운영자 실행(웹, REST, ctl)은 이 설정과 무관하게 동작합니다.', '自動ゲートチェッカーの回です。SSE サイド受付とは別です。オペレーター実行（Web、REST、ctl）はこの設定に関係なく動作します。', '自动门控检查轮次，与 SSE 侧边接收相互独立。操作员运行（Web、REST、ctl）不受此设置影响。'),
    'work_gate_check_minutes': ('Default 10. After main\'s turn ends, with no native Work fork running and no activity for this many minutes, main is asked for blocker-check instructions and a side actor investigates every waiting and blocked item read-only; the report goes to main. It runs again after the same interval while no fork ran and nothing was released. No waiting item, no round. 0 turns automatic rounds off.', '기본 10분입니다. 메인 턴이 끝나고 실행 중인 네이티브 Work 포크 없이 이 시간 동안 활동이 없으면, 메인에게 차단 조사 지침을 받아 사이드 액터가 모든 대기·차단 아이템을 읽기 전용으로 조사하고 메인에게 보고합니다. 포크가 돌지 않았고 해제된 것이 없으면 같은 주기로 다시 돕니다. 대기 아이템이 없으면 돌지 않습니다. 0은 자동 회차를 끕니다.', '既定 10 分。メインのターン終了後、実行中のネイティブ Work フォークがなくこの分数だけ操作がなければ、メインから確認指示を受け、サイドアクターがすべての待機・ブロック項目を読み取り専用で調査してメインに報告します。フォークが動かず解除もなければ同じ間隔で再実行します。待機項目がなければ実行しません。0 で自動実行をオフにします。', '默认 10 分钟。主会话回合结束后，若没有运行中的原生 Work 分支且持续这么多分钟无活动，会先向主会话索取阻塞检查指令，再由侧边执行者只读调查所有等待和阻塞项并报告给主会话。若期间没有分支运行且没有解除任何项，会按同一间隔再次运行。没有等待项则不运行。0 关闭自动轮次。'),
    'work_gate_check_run': ('Run the gate checker once now in the chosen conversation, regardless of the setting: every waiting and blocked item is investigated read-only and the report goes to main. Edit adds a prompt: <conversation>=<instructions>; without one, main\'s current instructions are used.', '선택한 대화에서 설정과 무관하게 게이트 체커를 지금 한 번 실행합니다. 모든 대기·차단 아이템을 읽기 전용으로 조사해 메인에게 보고합니다. Edit로 지침을 붙일 수 있습니다: <대화>=<지침>. 없으면 메인의 현재 지침을 씁니다.', '選んだ会話で設定に関係なくゲートチェッカーを今すぐ一度実行します。すべての待機・ブロック項目を読み取り専用で調査し、メインに報告します。Edit で指示を付けられます: <会話>=<指示>。なければメインの現在の指示を使います。', '在所选会话中立即运行一次门控检查，不受设置影响：只读调查所有等待和阻塞项并报告给主会话。可用 Edit 附加指令：<会话>=<指令>；没有时使用主会话当前的指令。'),
    'work_worktree_retention_days': ('Remove clean owned worktrees of completed Work items after N days (default 7, 0 = off). The branch is kept at the worktree HEAD, so the work can be checked out again; active, dirty, untracked or ignored-file worktrees are never deleted.', '완료된 Work 아이템의 깨끗한 소유 워크트리를 N일 후 정리합니다(기본 7일, 0 = 끔). 브랜치는 워크트리 HEAD 그대로 유지되어 다시 체크아웃할 수 있으며, 활성·미커밋·추적 안 된 파일·무시된 파일이 있는 워크트리는 삭제하지 않습니다.', '完了した Work 項目のクリーンな所有ワークツリーを N 日後に整理します（既定 7 日、0 = オフ）。ブランチはワークツリーの HEAD のまま残り再チェックアウトできます。実行中・未コミット・未追跡・無視ファイルがあるものは削除しません。', '在 N 天后清理已完成 Work 项目的干净工作树（默认 7 天，0 = 关闭）。分支保留在工作树 HEAD，可重新检出；不删除活跃、含未提交、未跟踪或被忽略文件的工作树。'),
    'work_workflow_enabled': ('A goal the SSE side actor registers runs only after main\'s technical proposal is approved in Walkie by the requester (host-verified message.approved); forks then report QA evidence and main reviews each step. Off keeps today\'s behaviour.', '사이드 액터가 등록한 goal은 메인의 기술 제안을 요청자가 Walkie에서 승인(호스트가 검증한 message.approved)한 뒤에만 실행됩니다. 포크는 QA 증거를 보고하고 메인이 단계마다 리뷰합니다. 끄면 지금과 같습니다.', 'サイドアクターが登録した goal は、メインの技術提案を依頼者が Walkie で承認（ホストが検証した message.approved）した後にのみ実行されます。フォークは QA 証拠を報告し、メインが各段階をレビューします。オフなら現在と同じです。', '侧边执行者登记的 goal 只有在请求者于 Walkie 中批准主会话的技术提案（主机验证的 message.approved）后才执行；分支提交 QA 证据，主会话逐步评审。关闭则保持现状。'),
    'work_main_model': ('Model for the main session of this workspace, from the current provider. Applies from the next main turn and stays fixed for that whole turn; inherit keeps the model the session was launched with. The P0-P5 Work fork and SSE side fork models are separate settings and are not changed by this one.', '이 워크스페이스의 메인 세션이 쓸 모델입니다. 현재 프로바이더의 모델 중에서 고르며, 다음 메인 턴부터 적용되고 그 턴 동안은 바뀌지 않습니다. inherit은 세션을 시작한 모델을 그대로 씁니다. P0~P5 Work 포크와 SSE 사이드 포크 모델은 별도 설정이며 이 설정으로 바뀌지 않습니다.', 'このワークスペースのメインセッションが使うモデルです。現在のプロバイダーのモデルから選び、次のメインターンから適用され、そのターンの間は変わりません。inherit はセッション起動時のモデルを使います。P0〜P5 Work フォークと SSE サイドフォークのモデルは別の設定で、この設定では変わりません。', '此工作区主会话使用的模型，从当前提供方的模型中选择。从下一次主会话轮次起生效，并在该轮次内保持不变；inherit 沿用启动会话时的模型。P0-P5 Work 分支和 SSE 侧边分支模型是独立设置，不受此项影响。'),
    'work_parallel_model_p0': ('Model for P0 Work forks, from the current provider; inherit keeps the main model. Applies from the next model request of each fork.', 'P0 Work 포크가 쓸 모델입니다. 현재 프로바이더의 모델 중에서 고르며, inherit은 메인 모델을 그대로 씁니다. 각 포크의 다음 모델 요청부터 적용됩니다.', 'P0 Work フォークのモデルです。現在のプロバイダーのモデルから選び、inherit はメインのモデルを使います。各フォークの次のモデル要求から適用されます。', 'P0 Work 分支使用的模型，从当前提供方的模型中选择；inherit 沿用主会话模型。从每个分支的下一次模型请求起生效。'),
    'work_parallel_model_p1': ('Model for P1 Work forks, from the current provider; inherit keeps the main model. Applies from the next model request of each fork.', 'P1 Work 포크가 쓸 모델입니다. 현재 프로바이더의 모델 중에서 고르며, inherit은 메인 모델을 그대로 씁니다. 각 포크의 다음 모델 요청부터 적용됩니다.', 'P1 Work フォークのモデルです。現在のプロバイダーのモデルから選び、inherit はメインのモデルを使います。各フォークの次のモデル要求から適用されます。', 'P1 Work 分支使用的模型，从当前提供方的模型中选择；inherit 沿用主会话模型。从每个分支的下一次模型请求起生效。'),
    'work_parallel_model_p2': ('Model for P2 Work forks, from the current provider; inherit keeps the main model. Applies from the next model request of each fork.', 'P2 Work 포크가 쓸 모델입니다. 현재 프로바이더의 모델 중에서 고르며, inherit은 메인 모델을 그대로 씁니다. 각 포크의 다음 모델 요청부터 적용됩니다.', 'P2 Work フォークのモデルです。現在のプロバイダーのモデルから選び、inherit はメインのモデルを使います。各フォークの次のモデル要求から適用されます。', 'P2 Work 分支使用的模型，从当前提供方的模型中选择；inherit 沿用主会话模型。从每个分支的下一次模型请求起生效。'),
    'work_parallel_model_p3': ('Model for P3 Work forks, from the current provider; inherit keeps the main model. Applies from the next model request of each fork.', 'P3 Work 포크가 쓸 모델입니다. 현재 프로바이더의 모델 중에서 고르며, inherit은 메인 모델을 그대로 씁니다. 각 포크의 다음 모델 요청부터 적용됩니다.', 'P3 Work フォークのモデルです。現在のプロバイダーのモデルから選び、inherit はメインのモデルを使います。各フォークの次のモデル要求から適用されます。', 'P3 Work 分支使用的模型，从当前提供方的模型中选择；inherit 沿用主会话模型。从每个分支的下一次模型请求起生效。'),
    'work_parallel_model_p4': ('Model for P4 Work forks, from the current provider; inherit keeps the main model. Applies from the next model request of each fork.', 'P4 Work 포크가 쓸 모델입니다. 현재 프로바이더의 모델 중에서 고르며, inherit은 메인 모델을 그대로 씁니다. 각 포크의 다음 모델 요청부터 적용됩니다.', 'P4 Work フォークのモデルです。現在のプロバイダーのモデルから選び、inherit はメインのモデルを使います。各フォークの次のモデル要求から適用されます。', 'P4 Work 分支使用的模型，从当前提供方的模型中选择；inherit 沿用主会话模型。从每个分支的下一次模型请求起生效。'),
    'work_parallel_model_p5': ('Model for P5 Work forks, from the current provider; inherit keeps the main model. Applies from the next model request of each fork.', 'P5 Work 포크가 쓸 모델입니다. 현재 프로바이더의 모델 중에서 고르며, inherit은 메인 모델을 그대로 씁니다. 각 포크의 다음 모델 요청부터 적용됩니다.', 'P5 Work フォークのモデルです。現在のプロバイダーのモデルから選び、inherit はメインのモデルを使います。各フォークの次のモデル要求から適用されます。', 'P5 Work 分支使用的模型，从当前提供方的模型中选择；inherit 沿用主会话模型。从每个分支的下一次模型请求起生效。'),
    'work_side_intake_model': ('Model for side actors — the SSE actor and the gate checker — from the current provider; inherit keeps the main model. Context, tools and permissions stay those of the main session.', '사이드 액터(SSE 사이드, 게이트 체커)가 쓸 모델입니다. 현재 프로바이더의 모델 중에서 고르며, inherit은 메인 모델을 그대로 씁니다. 컨텍스트·도구·권한은 메인과 같습니다.', 'サイドアクター (SSE サイド・ゲートチェッカー) のモデルです。現在のプロバイダーのモデルから選び、inherit はメインのモデルを使います。コンテキスト・ツール・権限はメインと同じです。', '侧边执行者 (SSE 侧边·闸门检查器) 使用的模型，从当前提供方的模型中选择；inherit 沿用主会话模型。上下文、工具和权限仍与主会话相同。'),
    'work_parallel_start_delay_p0': ('Seconds a dispatched P0 fork waits before it starts; its slot stays reserved meanwhile. Default 0; 0 starts at once. Applies to the next dispatch.', '디스패치된 P0 포크가 시작하기 전에 기다리는 초입니다. 기다리는 동안 슬롯은 예약된 채로 유지됩니다. 기본 0, 0이면 즉시 시작합니다. 다음 디스패치부터 적용됩니다.', 'ディスパッチされた P0 フォークが開始前に待つ秒数です。待機中もスロットは予約されたままです。既定 0、0 で即時開始。次のディスパッチから適用されます。', '已调度的 P0 分支启动前等待的秒数；等待期间槽位保持预留。默认 0，0 表示立即启动。从下一次调度起生效。'),
    'work_parallel_start_delay_p1': ('Seconds a dispatched P1 fork waits before it starts; its slot stays reserved meanwhile. Default 60; 0 starts at once. Applies to the next dispatch.', '디스패치된 P1 포크가 시작하기 전에 기다리는 초입니다. 기다리는 동안 슬롯은 예약된 채로 유지됩니다. 기본 60, 0이면 즉시 시작합니다. 다음 디스패치부터 적용됩니다.', 'ディスパッチされた P1 フォークが開始前に待つ秒数です。待機中もスロットは予約されたままです。既定 60、0 で即時開始。次のディスパッチから適用されます。', '已调度的 P1 分支启动前等待的秒数；等待期间槽位保持预留。默认 60，0 表示立即启动。从下一次调度起生效。'),
    'work_parallel_start_delay_p2': ('Seconds a dispatched P2 fork waits before it starts; its slot stays reserved meanwhile. Default 180; 0 starts at once. Applies to the next dispatch.', '디스패치된 P2 포크가 시작하기 전에 기다리는 초입니다. 기다리는 동안 슬롯은 예약된 채로 유지됩니다. 기본 180, 0이면 즉시 시작합니다. 다음 디스패치부터 적용됩니다.', 'ディスパッチされた P2 フォークが開始前に待つ秒数です。待機中もスロットは予約されたままです。既定 180、0 で即時開始。次のディスパッチから適用されます。', '已调度的 P2 分支启动前等待的秒数；等待期间槽位保持预留。默认 180，0 表示立即启动。从下一次调度起生效。'),
    'work_parallel_start_delay_p3': ('Seconds a dispatched P3 fork waits before it starts; its slot stays reserved meanwhile. Default 300; 0 starts at once. Applies to the next dispatch.', '디스패치된 P3 포크가 시작하기 전에 기다리는 초입니다. 기다리는 동안 슬롯은 예약된 채로 유지됩니다. 기본 300, 0이면 즉시 시작합니다. 다음 디스패치부터 적용됩니다.', 'ディスパッチされた P3 フォークが開始前に待つ秒数です。待機中もスロットは予約されたままです。既定 300、0 で即時開始。次のディスパッチから適用されます。', '已调度的 P3 分支启动前等待的秒数；等待期间槽位保持预留。默认 300，0 表示立即启动。从下一次调度起生效。'),
    'work_parallel_start_delay_p4': ('Seconds a dispatched P4 fork waits before it starts; its slot stays reserved meanwhile. Default 420; 0 starts at once. Applies to the next dispatch.', '디스패치된 P4 포크가 시작하기 전에 기다리는 초입니다. 기다리는 동안 슬롯은 예약된 채로 유지됩니다. 기본 420, 0이면 즉시 시작합니다. 다음 디스패치부터 적용됩니다.', 'ディスパッチされた P4 フォークが開始前に待つ秒数です。待機中もスロットは予約されたままです。既定 420、0 で即時開始。次のディスパッチから適用されます。', '已调度的 P4 分支启动前等待的秒数；等待期间槽位保持预留。默认 420，0 表示立即启动。从下一次调度起生效。'),
    'work_parallel_start_delay_p5': ('Seconds a dispatched P5 fork waits before it starts; its slot stays reserved meanwhile. Default 540; 0 starts at once. Applies to the next dispatch.', '디스패치된 P5 포크가 시작하기 전에 기다리는 초입니다. 기다리는 동안 슬롯은 예약된 채로 유지됩니다. 기본 540, 0이면 즉시 시작합니다. 다음 디스패치부터 적용됩니다.', 'ディスパッチされた P5 フォークが開始前に待つ秒数です。待機中もスロットは予約されたままです。既定 540、0 で即時開始。次のディスパッチから適用されます。', '已调度的 P5 分支启动前等待的秒数；等待期间槽位保持预留。默认 540，0 表示立即启动。从下一次调度起生效。'),
    'work_parallel_p1_limit': ('Maximum P1 Work items this session runs at once, each in its own fork session; P1-P5 together also stay within the P1-P5 total. Queued items are not limited.', '이 세션에서 P1 Work 아이템을 동시에 실행할 최대 포크 세션 수입니다. P1~P5를 합친 수는 P1~P5 합계 제한도 넘지 않습니다. 대기 아이템 수는 제한하지 않습니다.', 'このセッションで P1 の Work 項目を同時実行する最大フォークセッション数です。P1〜P5 の合計は P1〜P5 合計上限も超えません。キュー済み項目は制限しません。', '本会话同时运行的 P1 Work 项目的最大分支会话数；P1–P5 合计也不超过 P1–P5 总上限。不限制排队项目。'),
    'work_parallel_total_limit': ('Maximum P1-P5 Work forks this session runs at once, all priorities together. P0 is never limited. Where fewer slots are free than items wait, higher priority runs first. Default 2. Applies to the next dispatch.', '이 세션에서 P1~P5 Work 포크를 모두 합쳐 동시에 실행할 최대 수입니다. P0은 제한하지 않습니다. 빈 자리보다 기다리는 아이템이 많으면 높은 우선순위부터 실행합니다. 기본 2. 다음 디스패치부터 적용됩니다.', 'このセッションで P1〜P5 の Work フォークを合計で同時実行する最大数です。P0 は制限しません。空きより待機項目が多いときは高い優先度から実行します。既定 2。次のディスパッチから適用されます。', '本会话同时运行的 P1–P5 Work 分支合计最大数。P0 不受限制。空位少于等待项目时，优先级高的先运行。默认 2。从下一次调度起生效。'),
    'work_parallel_p2_limit': ('Maximum P2 Work items this session runs at once, each in its own fork session; P1-P5 together also stay within the P1-P5 total. Queued items are not limited.', '이 세션에서 P2 Work 아이템을 동시에 실행할 최대 포크 세션 수입니다. P1~P5를 합친 수는 P1~P5 합계 제한도 넘지 않습니다. 대기 아이템 수는 제한하지 않습니다.', 'このセッションで P2 の Work 項目を同時実行する最大フォークセッション数です。P1〜P5 の合計は P1〜P5 合計上限も超えません。キュー済み項目は制限しません。', '本会话同时运行的 P2 Work 项目的最大分支会话数；P1–P5 合计也不超过 P1–P5 总上限。不限制排队项目。'),
    'work_parallel_p3_limit': ('Maximum P3 Work items this session runs at once, each in its own fork session; P1-P5 together also stay within the P1-P5 total. Queued items are not limited.', '이 세션에서 P3 Work 아이템을 동시에 실행할 최대 포크 세션 수입니다. P1~P5를 합친 수는 P1~P5 합계 제한도 넘지 않습니다. 대기 아이템 수는 제한하지 않습니다.', 'このセッションで P3 の Work 項目を同時実行する最大フォークセッション数です。P1〜P5 の合計は P1〜P5 合計上限も超えません。キュー済み項目は制限しません。', '本会话同时运行的 P3 Work 项目的最大分支会话数；P1–P5 合计也不超过 P1–P5 总上限。不限制排队项目。'),
    'work_parallel_p4_limit': ('Maximum P4 Work items this session runs at once, each in its own fork session; P1-P5 together also stay within the P1-P5 total. Queued items are not limited.', '이 세션에서 P4 Work 아이템을 동시에 실행할 최대 포크 세션 수입니다. P1~P5를 합친 수는 P1~P5 합계 제한도 넘지 않습니다. 대기 아이템 수는 제한하지 않습니다.', 'このセッションで P4 の Work 項目を同時実行する最大フォークセッション数です。P1〜P5 の合計は P1〜P5 合計上限も超えません。キュー済み項目は制限しません。', '本会话同时运行的 P4 Work 项目的最大分支会话数；P1–P5 合计也不超过 P1–P5 总上限。不限制排队项目。'),
    'work_parallel_p5_limit': ('Maximum P5 Work items this session runs at once, each in its own fork session; P1-P5 together also stay within the P1-P5 total. Queued items are not limited.', '이 세션에서 P5 Work 아이템을 동시에 실행할 최대 포크 세션 수입니다. P1~P5를 합친 수는 P1~P5 합계 제한도 넘지 않습니다. 대기 아이템 수는 제한하지 않습니다.', 'このセッションで P5 の Work 項目を同時実行する最大フォークセッション数です。P1〜P5 の合計は P1〜P5 合計上限も超えません。キュー済み項目は制限しません。', '本会话同时运行的 P5 Work 项目的最大分支会话数；P1–P5 合计也不超过 P1–P5 总上限。不限制排队项目。'),
    'work_parallel_launches_per_minute': ('Worker launch rate per minute; queued requests remain stored.', '분당 작업자 시작 횟수입니다. 대기 요청은 저장된 상태를 유지합니다.', '1分あたりのワーカー起動数です。キュー済み要求は保存されたままです。', '每分钟启动工作器的速率；排队请求会继续保存。'),
    'work_parallel_orphans': ('Slots held by leases whose owning session is gone. Each choice releases one lease from the preview shown now: Release for an owner process verified gone, Legacy for a lease from an older build without an owner record (choose it only after confirming that session is shut down). If anything changed since the preview, nothing is released. Live or unknown owners are never released; the Work item stays queued. Close unreviewed ends one idle submitted result that has no review or stranded record, pinned to the ledger version shown: it is not approved, the board is unchanged and the workspace is retained.', '소유 세션이 사라진 lease가 잡고 있는 슬롯입니다. 각 선택지는 지금 표시된 미리보기의 lease 하나만 해제합니다. Release는 소유 프로세스 종료가 확인된 lease, Legacy는 소유 기록이 없는 이전 빌드의 lease입니다(그 세션이 종료된 것을 확인한 뒤에만 선택). 미리보기 이후 바뀐 것이 있으면 아무것도 해제하지 않습니다. 살아 있거나 확인할 수 없는 소유자는 해제하지 않으며 Work 아이템은 큐에 남습니다. Close unreviewed는 리뷰·stranded 기록이 없는 idle submitted 결과 하나를 표시된 ledger 버전에 고정해 종료합니다. 승인하지 않고 보드는 바꾸지 않으며 workspace는 보존합니다.', '所有セッションが消えた lease が保持するスロットです。各選択肢は今表示しているプレビューの lease を一つだけ解放します。Release は所有プロセスの終了が確認された lease、Legacy は所有記録のない旧ビルドの lease です（そのセッションの終了を確認してから選択）。プレビュー後に変化があれば何も解放しません。生存中または不明な所有者は解放せず、Work 項目はキューに残ります。Close unreviewed はレビュー・stranded 記録のない idle submitted 結果を一つ、表示中の ledger バージョンに固定して終了します。承認せず、ボードは変更せず、workspace は保持します。', '所属会话已不存在的 lease 占用的槽位。每个选项只释放当前预览中的一个 lease：Release 用于已确认所属进程结束的 lease，Legacy 用于没有所属记录的旧版本 lease（仅在确认该会话已关闭后选择）。若预览之后有任何变化，则不释放任何内容。存活或无法确认的所属者不会被释放，Work 项目仍在队列中。Close unreviewed 按当前显示的 ledger 版本结束一个没有审查或 stranded 记录的 idle submitted 结果：不批准、不修改看板，并保留 workspace。'),
    '__info__': ('Read only. The router watches every native fork of each session and tells main once when all of their turns have ended. Counts per state, last notice time and its key; no fork content.', '읽기 전용입니다. 라우터가 각 세션의 모든 네이티브 포크를 감시하고, 모든 포크의 턴이 끝나면 메인에 한 번 알립니다. 상태별 개수, 마지막 알림 시각과 키만 표시하며 포크 내용은 없습니다.', '読み取り専用です。ルーターは各セッションの全ネイティブフォークを監視し、全ターンが終わるとメインに一度通知します。状態別の件数、最終通知時刻とキーのみで、フォーク内容は含みません。', '只读。路由器监视每个会话的所有原生分支，所有分支回合结束时通知主会话一次。仅显示各状态数量、最近通知时间及其键，不含分支内容。'),
    'work_discovery_enabled': ('Look for outstanding work when execution slots are available.', '실행 슬롯에 여유가 생기면 미결 작업을 탐색합니다.', '実行枠が空いたとき未処理の作業を検索します。', '有可用执行名额时查找未完成任务。'),
    'work_discovery_test_default_override': ('Use the default discovery instruction instead of custom text.', '사용자 지정 문구 대신 기본 작업 탐색 지시를 사용합니다.', 'カスタム文ではなく既定の検索指示を使用します。', '使用默认查找指令而不是自定义文本。'),
    'work_discovery_instruction': ('Instruction used to discover outstanding requests; not approval to execute.', '미결 요청 탐색에 사용할 지시입니다. 실행 승인이 아닙니다.', '未処理要求の検索に使う指示であり、実行承認ではありません。', '用于查找未完成请求的指令；不是执行审批。'),
    'work_fork_review_min': ('How many times a Work fork reviews its own result before it submits it to main (all priorities at once; unset = per-priority defaults P0-P2 1, P3-P5 5; 0 = off), with different conditions each time; reworks too. A completion with fewer review records comes back to the fork; it can add them or submit with a reason, and after 3 returns it is taken as it is. Main sees the count and the reason. Questions and handoffs are never returned. Applies to the next completion report.', 'Work 포크가 결과를 메인에 제출하기 전에 스스로 리뷰하는 최소 횟수입니다(전체 우선순위 공통, 미설정 시 우선순위별 기본 P0-P2 1·P3-P5 5, 0 = 끔). 회차마다 조건을 달리해야 세며 리워크도 같습니다. 리뷰 기록이 모자란 완료 보고는 포크에 되돌아가며, 포크는 리뷰를 더 하거나 이유를 적어 제출할 수 있습니다. 3번 되돌린 뒤에는 그대로 받습니다. 횟수와 이유는 메인에 표시됩니다. 질문과 인계는 되돌리지 않습니다. 다음 완료 보고부터 적용됩니다.', 'Work フォークが結果をメインに提出する前に自分でレビューする最小回数です（全優先度共通、未設定なら優先度別の既定 P0-P2 1・P3-P5 5、0 = オフ）。毎回条件を変えたものだけを数え、やり直しも同じです。記録が足りない完了報告はフォークに戻り、レビューを追加するか理由を書いて提出できます。3 回戻した後はそのまま受け取ります。回数と理由はメインに表示されます。質問と引き継ぎは戻しません。次の完了報告から適用されます。', 'Work 分支向主会话提交结果前自查的最少次数（所有优先级共用，未设置时按优先级默认 P0-P2 1、P3-P5 5，0 = 关闭）。每次条件不同才计数，返工同样适用。记录不足的完成报告会退回分支，分支可以补充自查，或写明原因后提交；退回 3 次后按原样接收。主会话会看到次数和原因。提问和交接不会退回。从下一次完成报告起生效。'),
    'work_fork_review_min_p0': ('How many times a Work P0 fork reviews its own result before it submits it (default 1, 0 = off). Overrides the all-priority setting above; a fork given its own review_min keeps that. Applies to the next completion report.', 'Work P0 포크가 결과를 제출하기 전에 스스로 리뷰하는 횟수입니다(기본 1, 0 = 끔). 위의 전체 설정보다 우선하며, 포크에 개별 review_min이 있으면 그 값을 씁니다. 다음 완료 보고부터 적용됩니다.', 'Work P0 フォークが提出前に自分でレビューする回数です（既定 1、0 = オフ）。上の全体設定より優先され、個別 review_min があればそれを使います。次の完了報告から適用されます。', 'Work P0 分支提交前自查的次数（默认 1，0 = 关闭）。优先于上面的全局设置；分支有单独 review_min 时以其为准。从下一次完成报告起生效。'),
    'work_fork_review_min_p1': ('How many times a Work P1 fork reviews its own result before it submits it (default 1, 0 = off). Overrides the all-priority setting above; a fork given its own review_min keeps that. Applies to the next completion report.', 'Work P1 포크가 결과를 제출하기 전에 스스로 리뷰하는 횟수입니다(기본 1, 0 = 끔). 위의 전체 설정보다 우선하며, 포크에 개별 review_min이 있으면 그 값을 씁니다. 다음 완료 보고부터 적용됩니다.', 'Work P1 フォークが提出前に自分でレビューする回数です（既定 1、0 = オフ）。上の全体設定より優先され、個別 review_min があればそれを使います。次の完了報告から適用されます。', 'Work P1 分支提交前自查的次数（默认 1，0 = 关闭）。优先于上面的全局设置；分支有单独 review_min 时以其为准。从下一次完成报告起生效。'),
    'work_fork_review_min_p2': ('How many times a Work P2 fork reviews its own result before it submits it (default 1, 0 = off). Overrides the all-priority setting above; a fork given its own review_min keeps that. Applies to the next completion report.', 'Work P2 포크가 결과를 제출하기 전에 스스로 리뷰하는 횟수입니다(기본 1, 0 = 끔). 위의 전체 설정보다 우선하며, 포크에 개별 review_min이 있으면 그 값을 씁니다. 다음 완료 보고부터 적용됩니다.', 'Work P2 フォークが提出前に自分でレビューする回数です（既定 1、0 = オフ）。上の全体設定より優先され、個別 review_min があればそれを使います。次の完了報告から適用されます。', 'Work P2 分支提交前自查的次数（默认 1，0 = 关闭）。优先于上面的全局设置；分支有单独 review_min 时以其为准。从下一次完成报告起生效。'),
    'work_fork_review_min_p3': ('How many times a Work P3 fork reviews its own result before it submits it (default 5, 0 = off). Overrides the all-priority setting above; a fork given its own review_min keeps that. Applies to the next completion report.', 'Work P3 포크가 결과를 제출하기 전에 스스로 리뷰하는 횟수입니다(기본 5, 0 = 끔). 위의 전체 설정보다 우선하며, 포크에 개별 review_min이 있으면 그 값을 씁니다. 다음 완료 보고부터 적용됩니다.', 'Work P3 フォークが提出前に自分でレビューする回数です（既定 5、0 = オフ）。上の全体設定より優先され、個別 review_min があればそれを使います。次の完了報告から適用されます。', 'Work P3 分支提交前自查的次数（默认 5，0 = 关闭）。优先于上面的全局设置；分支有单独 review_min 时以其为准。从下一次完成报告起生效。'),
    'work_fork_review_min_p4': ('How many times a Work P4 fork reviews its own result before it submits it (default 5, 0 = off). Overrides the all-priority setting above; a fork given its own review_min keeps that. Applies to the next completion report.', 'Work P4 포크가 결과를 제출하기 전에 스스로 리뷰하는 횟수입니다(기본 5, 0 = 끔). 위의 전체 설정보다 우선하며, 포크에 개별 review_min이 있으면 그 값을 씁니다. 다음 완료 보고부터 적용됩니다.', 'Work P4 フォークが提出前に自分でレビューする回数です（既定 5、0 = オフ）。上の全体設定より優先され、個別 review_min があればそれを使います。次の完了報告から適用されます。', 'Work P4 分支提交前自查的次数（默认 5，0 = 关闭）。优先于上面的全局设置；分支有单独 review_min 时以其为准。从下一次完成报告起生效。'),
    'work_fork_review_min_p5': ('How many times a Work P5 fork reviews its own result before it submits it (default 5, 0 = off). Overrides the all-priority setting above; a fork given its own review_min keeps that. Applies to the next completion report.', 'Work P5 포크가 결과를 제출하기 전에 스스로 리뷰하는 횟수입니다(기본 5, 0 = 끔). 위의 전체 설정보다 우선하며, 포크에 개별 review_min이 있으면 그 값을 씁니다. 다음 완료 보고부터 적용됩니다.', 'Work P5 フォークが提出前に自分でレビューする回数です（既定 5、0 = オフ）。上の全体設定より優先され、個別 review_min があればそれを使います。次の完了報告から適用されます。', 'Work P5 分支提交前自查的次数（默认 5，0 = 关闭）。优先于上面的全局设置；分支有单独 review_min 时以其为准。从下一次完成报告起生效。'),
    'work_sow_minutes': ('Default minutes main may spend from the request to work_parallel_run writing the SOW (default 10, 0 = unlimited). Guidance only: nothing is stopped, and a time the user names wins. Applies to the next prompt.', '요청부터 work_parallel_run까지 메인이 SOW 작성에 쓰는 기본 시간(분, 기본 10, 0 = 제한 없음)입니다. 안내일 뿐 멈추거나 막지 않으며 사용자가 시간을 말하면 그 시간을 따릅니다. 다음 프롬프트부터 적용됩니다.', '依頼から work_parallel_run までメインが SOW 作成に使う既定の時間（分、既定 10、0 = 無制限）です。案内のみで停止せず、ユーザーが時間を指定すればそれに従います。次のプロンプトから適用。', '从请求到 work_parallel_run，主会话编写 SOW 的默认时间（分钟，默认 10，0 = 无限制）。仅为提示，不会中止；用户指定时间时以其为准。下一次提示起生效。'),
    'work_sow_requirement': ('optional (default) allows new items without SOW; required needs an own or inherited SOW reference at creation only. No file/format check; existing work is unaffected.', 'optional(기본)은 SOW 없이 생성합니다. required는 신규 생성 시 자체 또는 상위 SOW 참조를 요구합니다. 파일·형식은 검사하지 않고 기존 작업은 막지 않습니다.', 'optional（既定）は SOW なしで作成可能。required は新規作成時のみ自身または祖先の SOW 参照を要求。ファイル・形式検査なし、既存作業は変更なし。', 'optional（默认）允许无 SOW 创建；required 仅在新建时要求自身或祖先 SOW 引用。不检查文件或格式，不影响现有任务。'),
    'work_sow_dir': ('Folder agents are told to keep SOW (Statement of Work) documents in, one folder per request, shared by its child items. A suggestion only. Empty uses <workspace root>/SOW.', '에이전트에게 SOW(작업 명세서) 문서를 두라고 안내하는 폴더입니다. 요청마다 폴더 하나를 쓰고 하위 아이템의 문서도 그 안에 모으도록 권합니다. 안내일 뿐입니다. 빈 값이면 <워크스페이스 루트>/SOW.', 'エージェントに SOW（作業記述書）を置くよう案内するフォルダーです。依頼ごとに 1 つのフォルダーを使い、子アイテムの文書も同じ場所にまとめるよう勧めます。案内のみです。空欄なら <ワークスペースルート>/SOW。', '提示代理将 SOW（工作说明书）文档放在此文件夹，每个请求使用一个文件夹，其子项目的文档也放在其中。仅为建议。为空时使用 <工作区根目录>/SOW。'),
    'work_sow_template': ('Template file agents are pointed to as a reference when they write a SOW; its form is never checked. Empty uses <SOW folder>/sow-template.md, holding the default and replaced by a newer default while nobody edits it.', '에이전트가 SOW를 쓸 때 참고하도록 경로를 알려 주는 템플릿 파일입니다. 형식은 검사하지 않습니다. 빈 값이면 <SOW 폴더>/sow-template.md이며, 고치지 않은 기본 파일은 새 버전의 기본 내용으로 바뀝니다.', 'エージェントが SOW を書くときに参考にするよう案内するテンプレートファイルです。形式は検査しません。空欄なら <SOW フォルダー>/sow-template.md。未編集の既定ファイルは新しい版の既定内容に置き換わります。', '代理编写 SOW 时作为参考的模板文件；从不检查格式。为空时使用 <SOW 文件夹>/sow-template.md；未修改的默认文件会换成新版本的默认内容。'),
    'work_discovery_file_path': ('Load discovery instructions from this file; empty clears the path.', '이 파일에서 탐색 지시를 읽습니다. 빈 값으로 경로를 해제합니다.', 'このファイルから検索指示を読み込みます。空欄でパスを解除します。', '从此文件加载查找指令；留空会清除路径。'),
}

VALUE_PREFIX = {
    'en': 'Selected value: {value}.',
    'ko': '선택 값: {value}.',
    'ja': '選択値: {value}。',
    'zh': '所选值：{value}。',
}
APPLIED = {
    'en': '{label} set to {value}.',
    'ko': '{label}을(를) {value}(으)로 설정했습니다.',
    'ja': '{label} を {value} に設定しました。',
    'zh': '已将{label}设置为 {value}。',
}


def _language(config):
    language = config.get('language', 'en')
    return language if language in LANGUAGES else 'en'


def description(config, key, value=None):
    language = _language(config)
    texts = DESCRIPTIONS.get(key)
    if texts is None:
        texts = ('Select a value; changes apply to this setting only.', '값을 선택하면 해당 설정에만 반영됩니다.',
                 '値を選択すると、この設定だけに反映されます。', '选择一个值；更改仅应用于此设置。')
    text = texts[LANGUAGES.index(language)]
    if value is not None and value not in ('back', '__edit__', '__refresh_models__'):
        raw = value
        if key == 'work_plan_approval_ask':
            raw = 'ask' if value in (True, 'true', 'on', 'ask') else 'auto'
        elif isinstance(value, bool):
            raw = 'on' if value else 'off'
        shown = menu_text('state_' + str(raw), language) if str(raw) in ('on', 'off', 'ask', 'auto') else str(raw)
        text += ' ' + VALUE_PREFIX[language].format(value=shown)
    if key == 'work_mode':
        try:
            import json
            from .runtime_paths import ROUTER_INSTANCE_DIR, WORKSPACE_STATE_DIR
            from .work_mode_health import public_view
            scope = json.loads((ROUTER_INSTANCE_DIR / 'compaction-scope.json').read_text(encoding='utf8'))
            if not isinstance(scope, dict):
                raise ValueError('invalid runtime scope')
            identity = str(scope.get('runtime') or '') + ':' + str(scope.get('session_id') or '')
            health = public_view(WORKSPACE_STATE_DIR, identity)
            text += ' CLI Work: ' + health['state'] + ' (' + health['reason'] + ').'
        except (OSError, ValueError):
            text += ' CLI Work: unknown (not_reported).'
    if key in NUMBER_RANGES:
        low, high = NUMBER_RANGES[key]
        text += ' ' + RANGE_HINT[language].format(low=low, high=high)
    return text


def apply_feedback(config, key, value):
    language = _language(config)
    return APPLIED[language].format(label=menu_text(key, language), value=value)


def choices(config, key):
    language = _language(config)
    if key == '__storage__':
        return (['Status', 'Integrity check', 'Retention policy', 'Backups', 'Archived records',
                 'Open archived record… (type archive-get:workspace|device:ID)',
                 'Preview completed-history and worktree cleanup',
                 'Apply cleanup now (confirmed; open/referenced state and dirty worktrees kept)', 'Back up databases now (confirmed)',
                 'Checkpoint WAL (confirmed)', 'Reclaim free pages (confirmed)',
                 'Preview JSON to SQLite migration', 'Migrate JSON to SQLite now (confirmed; other routers must be stopped)',
                 menu_text('state_back', language)],
                ['status', 'integrity', 'policy', 'backups', 'archives', '__edit__', 'maintenance-preview',
                 'confirm:maintenance-apply', 'confirm:backup', 'confirm:checkpoint', 'confirm:reclaim',
                 'migration-preview', 'confirm:migration-apply', 'back'])
    if key == 'work_sow_requirement':
        values = ('optional', 'required')
    elif key == 'work_plan_approval_ask':
        values = ('ask', 'auto')
    elif key in BOOLEANS:
        values = ('on', 'off')
    elif key in ('sse_injection_mode', 'work_side_intake_type'):
        values = ('session', 'btw_with_mcp')
    elif key == 'work_side_intake_session':
        values = ('fork', 'fresh')
    elif key.startswith('work_parallel_model_') or key in ('work_side_intake_model', 'work_main_model'):
        # The current provider's models only; inherit keeps the main model.
        from .work_fork_models import model_ids
        values = ('inherit', *model_ids(config))
        return (list(values) + [menu_text('state_back', language)], list(values) + ['back'])
    elif key in ('work_workflow_actions', 'work_workflow_prompts'):
        # Approval workflow (spec 9): one choice per operation on each goal, or
        # per stage prompt; Edit enters escalate_model=<model> or name=<text>.
        from .work_workflow_menu import action_choices, prompt_choices
        try:
            pairs = (action_choices if key == 'work_workflow_actions' else prompt_choices)(lambda: config)
        except (ValueError, OSError, RuntimeError):
            pairs = []
        return ([label for label, _ in pairs] + [menu_text('settings_edit_text', language), menu_text('state_back', language)],
                [value for _, value in pairs] + ['__edit__', 'back'])
    elif key == 'work_gate_check_run':
        # One choice per Work conversation of this workspace; Edit enters
        # <conversation>=<prompt>. The same REST command as the web and ctl.
        try:
            sessions = _gate_run_sessions(config)
        except (ValueError, OSError, RuntimeError):
            sessions = []
        return ([session + ' → run now' for session in sessions]
                + [menu_text('settings_edit_text', language), menu_text('state_back', language)],
                sessions + ['__edit__', 'back'])
    elif key == 'work_parallel_orphans':
        # Each value embeds the digest of the preview that produced it. Apply
        # therefore releases only the exact lease the person selected, against
        # the exact observations they saw; no bulk "apply" exists.
        from .work_parallel_menu import orphan_choices
        try:
            pairs = orphan_choices()[1]
        except (ValueError, OSError):
            pairs = []
        return ([label for label, _ in pairs] + [menu_text('state_back', language)],
                [value for _, value in pairs] + ['back'])
    elif key in NUMBER_RANGES:
        # Common values for one keystroke, plus Other (Edit) that accepts every
        # integer in the shared validator range.
        low, high = NUMBER_RANGES[key]
        values = tuple(str(n) for n in NUMBER_PRESETS[key] if low <= n <= high)
        return (list(values) + [menu_text('settings_edit_text', language), menu_text('state_back', language)],
                list(values) + ['__edit__', 'back'])
    else:
        # File paths and instructions are inherently text; enter only after
        # explicitly choosing Edit, never as a toggle/enum interaction.
        return ([menu_text('settings_edit_text', language), menu_text('state_back', language)], ['__edit__', 'back'])
    localized = {'on', 'off', 'ask', 'auto'}
    return ([menu_text('state_' + v, language) if v in localized else v for v in values]
            + [menu_text('state_back', language)], list(values) + ['back'])


def _gate_run_sessions(config):
    from .work_ctl import WorkCtl, state_dir
    ctl = WorkCtl(lambda: config, lambda _config: None, state_dir())
    return [row['session'] for row in ctl.sessions() if row.get('session') and row.get('work_state')]


def apply(config, key, value, save, *, expected_fingerprint=None, load=None):
    """One shared write path for menu, ctl and REST (sse_injection_mode included).

    With ``expected_fingerprint`` (the settings_fingerprint read before the
    edit) and ``load``, the write is a compare-and-set: a change made elsewhere
    in between is refused with SettingsConflict and nothing is saved.
    """
    from .work_live_settings import FINGERPRINT_FIELD
    from .work_workflow import MENU_KEYS
    if key == '__storage__':
        import json
        from .work_storage_application import READ_ACTIONS, WRITE_ACTIONS, WorkStorageApplication
        from .runtime_paths import WORKSPACE_STATE_DIR, CONFIG_DIR
        confirmed = isinstance(value, str) and value.startswith('confirm:')
        action = value[len('confirm:'):] if confirmed else value
        options = {}
        target = 'all' if action != 'maintenance-apply' else 'workspace'
        if isinstance(action, str) and action.startswith('{'):
            request = json.loads(action)
            if not isinstance(request, dict) or set(request) - {'action', 'target', 'options'}:
                raise ValueError('storage request JSON accepts action, target and options only; confirm: prefix confirms writes')
            action = request.get('action', 'status')
            target = request.get('target', 'workspace')
            options = request.get('options', {})
            if not isinstance(options, dict):
                raise ValueError('storage request options must be an object')
        if isinstance(action, str) and action.startswith('archive-get:'):
            parts = action.split(':')
            if len(parts) != 3 or parts[1] not in ('workspace', 'device') or not parts[2].isdigit():
                raise ValueError('type archive-get:workspace:ID or archive-get:device:ID '
                                 '(IDs come from the Archived records row)')
            action, target, options = 'archive-get', parts[1], {'archive_id': int(parts[2])}
        if action not in READ_ACTIONS + WRITE_ACTIONS:
            raise ValueError('storage menu action must be one of ' + ', '.join(READ_ACTIONS + WRITE_ACTIONS))
        result = WorkStorageApplication(WORKSPACE_STATE_DIR, CONFIG_DIR).execute(
            action, target=target, options=options, confirmed=confirmed)
        return json.dumps(result, ensure_ascii=False, indent=1)
    if key == 'work_gate_check_run':
        from .work_ctl import WorkCtl, state_dir
        session, _, prompt = str(value or '').partition('=')
        if not session.strip():
            raise ValueError('choose a conversation, or enter <conversation>=<prompt> with Edit')
        ctl = WorkCtl(load or (lambda: config), save, state_dir())
        result = ctl.post(ctl.require_session(session.strip()), 'gate-check-run', {'prompt': prompt.strip()}, None)
        return json.dumps(result, ensure_ascii=False, indent=1)
    if key in MENU_KEYS:
        # Approval workflow rows run the REST operator commands through ctl.
        from .work_workflow_menu import apply as workflow_menu_apply
        return workflow_menu_apply(load or (lambda: config), save, key, value)
    args = {'key': key, 'value': value}
    if expected_fingerprint is not None:
        args[FINGERPRINT_FIELD] = expected_fingerprint
    return settings(config, args, save, load=load)


CONFLICT_RELOADED = {
    'en': 'settings changed elsewhere; reloaded',
    'ko': '다른 곳에서 설정이 바뀌어 다시 불러왔습니다',
    'ja': '別の場所で設定が変更されたため再読み込みしました',
    'zh': '设置已在其他地方更改，已重新加载',
}


def menu_pin(config):
    """The settings_fingerprint of the configuration a menu shows a person."""
    from .work_live_settings import settings_fingerprint
    return settings_fingerprint(config)


def apply_choice(load, save, key, value, pin):
    """The prelaunch menu's write: pinned to the settings the person saw.

    Returns ``(feedback lines, retry value)``. On a change made elsewhere since
    the menu read ``pin`` nothing is saved, the feedback says the settings were
    reloaded, and the retry value is the entered value so the next prompt for
    the same key can offer it again; it is None otherwise.
    """
    from .work_live_settings import SettingsConflict
    config = load()
    try:
        apply(config, key, value, save, expected_fingerprint=pin, load=load)
    except SettingsConflict:
        return [CONFLICT_RELOADED[_language(config)]], value
    except (ValueError, OSError, RuntimeError) as error:
        return [str(error)], None
    return [apply_feedback(config, key, value)], None
