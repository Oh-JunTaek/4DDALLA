# 4 DDALLA — macOS(Apple Silicon) 마이그레이션 체크리스트

- 상태: Windows → MacBook(Apple Silicon) 이전을 위한 준비 문서. 실제 Mac에서의 실행/검증은 아직 수행되지 않았다.
- 기준: 현재 Windows 개발환경의 실측값(아래 표)과 저장소 문서(`LOCAL_DEV.md`, `MACOS_SETUP.md`)를 대조한다.
- 원칙: 의존성 버전(`requirements.txt`, `frontend/package-lock.json`)은 변경하지 않고, DB는 볼륨 물리 복사가 아닌 논리적 덤프/복원으로 옮긴다.

## 1. 이전 대상과 보존할 것

| 구분 | 내용 | 이전 방식 |
|---|---|---|
| 소스 코드 | Git 저장소 전체 이력 | Git remote에서 직접 clone (`git clone <repo>`) |
| Python 의존성 | `.venv/`와 `requirements.txt` 핀 고정 | 새로 생성 (`venv`, pip install). `.venv/`는 커밋하지 않음 |
| 프론트엔드 | `frontend/package-lock.json` (lockfile) | 새로 생성(락파일 유지); `node_modules/`는 복사하지 않음 |
| 로컬 DB | PostgreSQL 데이터 `4ddalla`, 테스트 DB `ddalla_e2e_test` | **논리 덤프/복원** (4장) |
| 비밀값 | `docker/.env` (POSTGRES_USER/PASSWORD/DB), 로컬 `DATABASE_URL` | 별도 보안 경로로 수동 이전. 절대 채팅/문서/커밋 금지 |
| 환경 문서 | `MACOS_SETUP.md`, 본 체크리스트 | 커밋 대상 아님(작업 트리 보호) |

참고: 개인정보·비밀번호·토큰은 절대 문서화하지 않는다. `.env`는 `.gitignore` 규칙으로 저장소에 올라가지 않는다.

## 2. Windows에서 사전 정리 (이전 준비)

```powershell
git status
git log --oneline -n 5
```

- 커밋되지 않은 변경이 있으면 이전을 시작하기 전에 별도 커밋/스태시 여부를 결정한다(force/reset 금지 원칙 유지).
- `git push` 대상은 현재 `origin/develop`이어야 하며, 새 Mac에서 바로 연결할 원격과 동일한 저장소인지 확인한다.
- protect 파일/트래킹되지 않는 로컬 전용 데이터(`brand-review/` 등)는 Git에 올라가지 않는 자산으로 취급하고, 필요 시 안전하게 업로드한 뒤 이전한다.

## 3. Mac 측 기본 준비

`Docs/MACOS_SETUP.md` 1~6장 순서로 진행한다. 이 문서는 그 실행 결과의 기록 위치를 제공한다.

- 셸: zsh
- Python 3.11 가상환경 생성 후 `requirements.txt` 설치
- Node.js 24 계열 설치, `frontend/node_modules` 재생성
- `sudo`(root) 권한 사용은 패키지 설치 등 시스템 범위로 한정한다.

## 4. DB 이전(권장: 논리 백업)

Docker 볼륨 디렉터리 복사는 컨테이너 파일시스템 버전과 결합되므로 이식하지 않는다. 대신 PostgreSQL 클라이언트 도구로 덤프/복원한다.

### 4.1 사전 조건

- Windows 쪽 백그라운드 스토어(`4ddalla`)는 그대로 유지한 채 진행한다.
- 현재 컨테이너는 `4ddalla-db`이므로, 필요 시 `docker exec`를 사용한다.
- 사이트 사이트 `localhost`가 아닌 `127.0.0.1:5432`을 사용하고, 외부 네트워크로 데이터를 내보내지 않는다.

### 4.2 덤프 생성 (Windows)

```bash
docker exec 4ddalla-db pg_dump -U <POSTGRES_USER> -d 4ddalla -Fc -f /tmp/4ddalla.dump
docker cp 4ddalla-db:/tmp/4ddalla.dump .
```

덤프 파일은 스키마와 데이터를 함께 담는다. `--create`는 생략해 대상 DB 이름을 직접 지정할 수 있게 둔다. PowerShell에서는 외부 리다이렉션 대신 위처럼 컨테이너 내부 임시 파일로 먼저 쓴 뒤 `docker cp`로 가져오는 방식을 권장한다.

복원 전 무결성 확인:

```bash
docker exec 4ddalla-db pg_restore -l /tmp/4ddalla.dump   # archive 구조/개체만 나열
```

### 4.3 Mac에서 읽기 (Docker 새로 기동 후)

```bash
docker compose -f docker/compose.yaml up -d db
docker cp 4ddalla.dump 4ddalla-db:/tmp/4ddalla.dump
docker exec -i 4ddalla-db pg_restore -U <POSTGRES_USER> -d 4ddalla --clean --if-exists /tmp/4ddalla.dump
```


- `--clean`은 대상 DB에 이미 객체가 있는 경우에 테이블을 대체하므로, **빈 새 DB에서만 사용한다**. 기존 DB에 덮어쓰는 옵션은 사용하지 않는다.
- 복원 후 기본 검증(예: 테이블 개수, Alembic 리비전)은 아래 5절의 절차와 동일하게 수행한다.

### 4.4 대안

데이터 이전이 불필요한 개발 환경이라면, 덤프 없이 스키마만 `alembic upgrade head`로 재생성하는 편이 단순하다. 기존 보관가치를 판단해 선택한다.

## 5. 이관 후 공통 검증

### 5.1 저장소/도구 버전

```bash
git --version
python --version   # .venv 안에서
pip -V
python -m alembic current   # DATABASE_URL 지정 후
```

기대 예시: Python 3.11.x, Alembic 1.20.1, SQLAlchemy 2.0.57, psycopg 3.3.9.

### 5.2 백엔드 품질 게이트

```bash
python -m ruff check .
python -m pytest -q   # DB 없는 기본 suite, 결과/스킵을 그대로 보고
```

### 5.3 프론트엔드 게이트

```bash
cd frontend
npm run test && npm run build
```

### 5.4 조건부 통합 테스트(실 DB)

DB 의존 테스트는 기본 실행에서 제외되도록 설계돼 있다. Alembic/DB 계층 테스트를 실행할 때는 임의의 값이 담긴 URL을 입력하지 말고, 보안을 위한 허용 범위(loopback/예약 포트 등)를 지키는 URL만 사용한다.

## 6. 실패한 단계 되돌리기

- 덤프/복원 과정에서 대상 스키마가 이미 구성된 상태에서 결과 불일치가 발견되면, 조치를 멈추고 Windows 쪽 원본 컨테이너/덤프를 보존한 채 보고한다.
- 복원 대상에 기존 데이터가 있다면 `--clean --if-exists`를 사용하지 않고, 별도 빈 새 DB(예: `staging`)에 먼저 복원하는 방식으로 격리한다.

## 7. 최종 상태

이전 완료 후 다음을 확인한다.

- [ ] 저장소 클론과 브랜치 상태 확인 (`git status`; 개발 브랜치에서 작업)
- [ ] `python -m ruff check .` 성공
- [ ] DB 없는 기본 테스트 결과/스킵 현황 기록
- [ ] `npm run test` 및 `npm run build` 성공
- [ ] 원본 서버에 대한 `docker ps` 동작 확인 및 반복 재시작 시 데이터 유지 확인
- [ ] 백업/덤프 파일이 복원 검증 후에도 남겨져 있는지(파일 복구용)
