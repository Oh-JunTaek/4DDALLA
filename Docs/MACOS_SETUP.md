# 4 DDALLA — Apple Silicon(Mac) 로컬 개발환경 가이드

- 상태: **준비 문서. MacBook에서 아직 실행하지 않았습니다.**
- 작성일: 2026-12-07

## 0. 목적과 범위

- Windows 환경의 실제 측정값을 `Docs/LOCAL_DEV.md`에서 기준으로 삼아, Apple Silicon(arm64) 장비를 동일한 저장소와 동일한 의존성 정책으로 재현하는 절차를 정리한다.
- 이 문서는 실행/검증 기록이 아니라 실행 계획 문서이며, 실행 결과는 기록하지 않는다. 실제 실행 시 추가할 검증 항목은 §9에 표시해 둔 체크리스트로 남긴다.
- 이 문서는 아키텍처 문서(`Docs/ARCHITECTURE.md`)나 개발 런타임 계약을 변경하지 않는다. 로컬 생산성/실행 환경만 다룬다.

## 1. 사전 확인

```bash
uname -m           # arm64 출력
sw_vers            # macOS 버전 확인
xcode-select -p    # 비어 있으면 Command Line Tools 미설치
```

Command Line Tools가 필요하면 최초 1회 설치한다.

```bash
xcode-select --install
```

이 저장소의 기본 실행에는 Xcode IDE(또는 Cocoa full) 전체가 필요하지 않으며, 위 Command Line Tools 수준으로 충분하다.

## 2. Python 3.11 가상환경

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

- 두 위치 중 무엇이 시스템 기본인지에 따라 경로가 달라질 수 있으므로 먼저 실제 인터프리터 위치를 확인한다(예: `command -v python3.11`).
- `source` 명령은 로그인 셸과 무관하게 현재 세션의 런타임 경로를 바꾸는 용도이므로, 모든 후속 실행에서도 활성화를 유지해야 한다.
- 이 저장소는 `.venv/`를 이미 `.gitignore` 영역으로 묶고 있어, 위치를 바꾸지 않거나 얕은 디렉터리 이동을 하더라도 추적 대상에 노출되지 않는다.

## 3. Node.js와 프런트엔드 재현

`frontend/package.json`의 engines 필드는 `22.12+`, `24`, `26+` 정도를 수용하므로, 이 문서에서는 Windows 시절과 동일하게 Node 24 계열을 사용하는 것을 기본값으로 한다.

```bash
node -v
npm -v
cd frontend
npm ci
npm test
npm run build
```

- Windows 캐리어에서 넘어온 `node_modules/`를 그대로 가져오지 않는다. lock 파일이 플랫폼 의존 선택을 이미 표현하고 있고, 실제 바이너리는 새 플랫폼에서 재생성하는 편이 안전하다.
- `dist/`는 빌드 산출물이므로 별도 백업 대상이 아니다.
- TypeScript 타입 검사는 별도 선택 단계로, 기존 CI 파이프라인이 요구하는 항목은 아니다.

## 4. Docker 및 로컬 DB

이 저장소는 로컬 PostgreSQL을 Docker Compose 스택으로 띄운다. 파일의 서비스 이름은 `db`이고, 로컬 환경용 컨테이너 이름은 `4ddalla-db`이다.

```bash
docker compose version
docker compose up -d db
```

실행 중인 이미지 태그는 `postgis/postgis:17-3.7`이다. 이 태그는 PostgreSQL 17 계열과 Postgis extension을 함께 공급하는 배포판이므로, 별도 Postgio 서버를 수동으로 초기화하는 대신 이 이미지를 그대로 사용한다.

Postgres 포트는 호스트의 `127.0.0.1:5432`에 고정된다. 그 결과 로컬에 별도로 설치된 PostgreSQL이 같은 포트에 바인딩되어 있으면 이 컨테이너는 기동 단계에서 충돌한다. 이 경우 이전에는 포트 유지를 우선하여 다른 서버를 중지한 뒤 재기동하고, 이 저장소의 Compose 파일을 수정하지 않는다.

volume 이름 `db-data`는 compose 스택 안에서 관리되며, 데이터가 물리적으로 호스트 파일의 특정 경로에 직접 노출된다고 가정하지 않는다. 백업/이관이 필요할 때에는 데이터베이스

이전에 따라야 한다.

## 5. 애플리케이션 실행 변수

애플리케이션은 `DATABASE_URL`로 접속 정보를 읽는다. 예시 형식은 다음과 같다.

```bash
export DATABASE_URL='postgresql+psycopg://<사용자>:<비밀번호>@127.0.0.1:5432/<DB명>'
```

이 변수는 애플리케이션 시작 시점(과 `alembic current`/`alembic upgrade` 실행 시점)에 모두 읽히므로, 두 작업 전에 동일한 셸 환경에 정의되어 있어야 한다. 실제 값은 사용 중인 `.env`와 같게 맞추고, 이 문서에는 기록하지 않는다.

## 6. 장기 동결 대상

이 문서에서 다룰 내용은 로컬 실행 환경에 한정한다. 다음은 변경하지 않는다.

- 의존성 선언 파일과 그 버전 (`requirements.txt`, `lockfile`)
- 테스트 스위트의 기대값
- 데이터 모델의 스키마 정의

이 항목들은 저장소의 다른 변경과

별도 승인 절차 없이 수정하지 않는다.

## 7. 실행 순서(요약)

```bash
# 1. Checkout/clone
git clone <remote> 4DDALLA
cd 4DDALLA

# 2. Python/venv
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt

# 3. Frontend (optional but recommended)
cd frontend
npm ci
npm test
npm run build
cd ..

# 4. DB
docker compose up -d db
```

Compose가 기동된 뒤야 DB를 사용할 수 있다. 애플리케이션을 실행하려면 별도로 import 자체가 성공하는지(설정 누락은 없는지도) 확인한다.

## 8. 검증 항목

이 명령들은 실제 장비에서 수행했을 때만 의미가 있는 항목이며, 수행 전에는 성공/실패로 단정하지 않는다.

- `python -c "import alembic, sqlalchemy, psycopg, pydantic, fastapi"` (가짜 URL이 아니라 정상 import 확인)
- 기본 테스트 스위트: `python -m pytest` (DB 미설정 상태의 skip 동작 포함)
- 프런트엔드: `npm test`와 `npm run build`
- `ruff check .` (정적 검사, 실행 성공/오류 메시지는 별도로 기록)
- `alembic current` (DB 연결 가능 상태에서, 실제 리비전 값 확인)
- DB가 올라간 상태에서 컨테이너 재기동 후에도 데이터가 유지되는지 여부(새로 만든 임시 DB로 테스트)

## 9. 이관/백업과의 관계

이 문서의 범위는 로컬 재현이다. 로컬 DB 보존·복원 절차를 이 문서에서 다루지 않으며, 그것이 필요한 경우 `Docs/MIGRATION_CHECKLIST.md`의 논리 덤프/복원 절차를 따른다. 볼륨 디렉터리의 직접 복사는 이 저장소의 관점에서는 보장되지 않는 방식으로 간주한다.

## 10. 실제 실행 결과 기록

- [ ] 이 절은 실구글/실제 실행 후 기록한다. (현재 비어 있음)
- [ ] OS 버전, `uname -m` 결과
- [ ] `python3.11` 및 `python --version` 결과
- [ ] `npm test`, `npm run build` 결과
- [ ] `docker compose up -d db` 결과
- [ ] `docker compose ps`로 본 컨테이너 이름/포트
