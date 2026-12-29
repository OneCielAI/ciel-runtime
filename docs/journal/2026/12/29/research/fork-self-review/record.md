---
type: research
title: 포크가 보고 전에 QA 결과를 반복 리뷰하게 하는 방법
description: Work 포크가 완료 보고 전에 스스로 결과를 검토·수정하는 절차를 외부 자료와 로컬 검수 기록으로 조사하고 적용안을 비교한다. 코드 변경 없음.
tags: [ciel-work, fork, review, qa, research]
timestamp: 2026-12-29T00:00:00Z
---

# 목표

포크가 일을 끝낸 뒤 메인에 보고하기 전에 QA 결과를 여러 번 검토해 완성도를 높이는 방법을 찾아 제안한다. 이번에는 조사와 제안만 하고 구현하지 않는다.

# 로컬 기록

네 워크스페이스의 `work-parallel-finalization.json`을 읽기 전용으로 집계했다. 같은 기록이 여러 워크스페이스에 복사돼 있어 리스·세대·완료 영수증으로 중복을 제거했다.

- 승인 615, 재작업 16(12개 아이템), 종료 195. 재작업 비율은 승인+재작업의 2.5%.
- 이 수치는 메인이 찾은 결함만 센다. 메인이 놓친 결함은 알 수 없다.
- 재작업 사유(직접 읽고 분류, 한 아이템이 둘 이상에 해당할 수 있음)
  - 완료 조건이 남았는데 제출: n2886, n4131, n637, n767, n3270, n194, n3195
  - 보고 내용이 실제 증거와 다름: n3240(저널의 검사 통과 주장과 달리 exit 1), n698(제외 사유가 사실과 다름), n2886(증거보다 넓은 결론), n194(제출한 스크린샷에 대화상자가 없음)
  - QA는 전부 통과했지만 결함이 있음: n753(56/56 통과, 권한 결함), n758(51/51 통과, 기본 기간이 원본과 다름)

# 외부 자료

| 출처 | 확인한 내용 |
| --- | --- |
| [Anthropic, Harness design for long-running apps (2026-03-24)](https://www.anthropic.com/engineering/harness-design-long-running-apps) | 에이전트는 자기 결과를 후하게 평가한다. 만드는 쪽과 평가하는 쪽을 나누는 것이 효과적이다. 평가자는 모델이 혼자 안정적으로 못 하는 작업에서만 비용값을 한다. 예시의 QA 3회는 전체 $124.70 중 $10.39 |
| [Claude Code Best practices](https://code.claude.com/docs/en/best-practices.md) | 통과·실패가 나오는 검사를 주고, 스펙 대비 검토를 새 컨텍스트의 서브에이전트에 맡긴다. 문제를 찾으라고 하면 항상 무언가를 찾으므로 정확성 문제만 보고하게 한다 |
| [Managed Agents outcomes](https://platform.claude.com/docs/en/managed-agents/define-outcomes.md) | 별도 컨텍스트의 채점자가 기준표로 평가하고 되돌린다. 반복 기본 3회, 최대 20회 |
| [Claude Code hooks](https://code.claude.com/docs/en/hooks.md) | `SubagentStop`에서 `decision: block`과 사유를 돌려주면 서브에이전트가 계속 일한다 |
| [Sub-agents](https://code.claude.com/docs/en/sub-agents.md) | 서브에이전트는 메인 아래 3단계까지 하위 에이전트를 만들 수 있고, 띄운 쪽이 결과를 기다린다 |
| [arXiv 2310.01798](https://arxiv.org/abs/2310.01798) | 외부 피드백 없는 자기 교정은 어렵고 성능이 떨어지기도 한다 |
| [arXiv 2305.11738 (CRITIC)](https://arxiv.org/abs/2305.11738) | 도구로 확인한 피드백이 있으면 자기 교정이 일관되게 좋아진다 |
| [arXiv 2306.09896](https://arxiv.org/abs/2306.09896) | 자기 수리의 이득은 비용을 고려하면 작을 때가 많고, 더 강한 모델의 피드백을 쓰면 커진다 |
| [arXiv 2506.18403](https://arxiv.org/abs/2506.18403) | 대부분의 모델이 2~3회 시도 안에 디버깅 능력의 60~80%를 잃는다 |
| [arXiv 2303.17651 (Self-Refine)](https://arxiv.org/abs/2303.17651) | 반대 방향의 결과: 같은 모델의 반복 피드백만으로 7개 과제 평균 약 20%p 향상 |

논문은 초록만 읽었고, 대상 모델은 지금 쓰는 모델보다 오래됐다.

# 현재 코드

- 포크 규칙(`work_texts.py` `mod_fork_rules`)은 QA별 실제 결과 보고를 요구하지만, 보고 전 재검토는 요구하지 않는다.
- `work_parallel_report`의 completion은 `summary`, `coverage`, `verification`(선택 `workspace`)만 받는다. 리뷰 결과는 `verification`과 저널에 적을 수 있어 새 필드가 필요 없다.
- `ciel-work-gate`의 `tool.call` 훅은 포크의 Work 도구 호출을 이미 보고 거부 사유를 돌려줄 수 있다. 완료 보고를 한 번 되돌리는 것은 시험하지 않았다.
- 포크가 띄운 하위 에이전트는 그 포크의 우선순위 모델을 쓴다(`aabfcbb`).

# 제안

1. 문구만 추가: 포크 규칙과 스킬에 보고 전 리뷰 절차를 넣는다.
2. 1에 더해, 리뷰 기록이 없는 첫 완료 보고를 한 번만 되돌리고 두 번째는 그대로 받는다.
3. 호스트가 평가자를 띄워 통과할 때까지 돌린다.

1을 먼저 적용하고, 포크가 절차를 건너뛰는 것이 확인되면 2를 검토하는 순서를 제안한다.

# 완료 상태

- 조사와 제안 완료. 구현, 배포, 효과 측정은 하지 않았다.
