"""`python -m app.discovery` 진입점 — 배치 러너(LONG-RUN-01 PART D.1/D.2).

기본은 dry-run(외부 호출·실데이터 저장 없음). 실제 호출은 `--real-call`
(예산 `--budget` 필수), 저장은 `--store`(실호출 필요).
"""

from app.discovery.runner import main

raise SystemExit(main())
