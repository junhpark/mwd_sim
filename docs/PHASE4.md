# Phase 4 작업 지시서 — 화면과 활용

Claude Code에서 "docs/PHASE4.md를 읽고 Phase 4를 구현해 줘"라고 요청하면 이 문서대로 진행한다.

## 목표

두 엔진과 데이터 계약은 그대로 두고, 그 위에 다섯 가지를 올린다.

1. 웹 화면과 API: 실행 결과를 3차원 지질, 공 궤적, 깊이·시간 로그로 본다. 화면에서 시나리오를 고쳐 실행한다.
2. 수동 조작: 시간 영역 엔진의 공 하나를 화면에서 직접 운전한다. 조작 기록은 시나리오로 저장되어 다시 실행하면 같은 결과가 나온다.
3. 전략 비교: 같은 암반과 시드에 제어 모드와 설정값을 달리해 생산성, 에너지, 공구 소모를 비교한다.
4. 실제 로그 재생: 계약 형식으로 가져온 현장 로그를 같은 화면에서 본다.
5. 데이터셋 묶음: 시드, 장비, 기록 방식을 바꾼 실행 묶음과 분할 목록을 만든다(가상 실험 T12).

화면과 API는 물리를 계산하지 않는다. 계산은 모두 패키지 `mwd_sim`의 함수가 한다.

## 출발점

Phase 3이 끝난 `main`(2026-12-22 기준)의 상태다.

| 항목 | 지금 있는 것 | 이번 단계에서 할 일 |
|---|---|---|
| 엔진 | 준정적(L0)과 시간 영역(L1). `HoleRun`에 `advance(until_t_s)`, `command(kind, duration_s, reason)`, 콜백 `on_sample`·`on_interval`이 있다 | 실행 중에 설정값과 모드를 바꾸는 입력, 시각으로 주는 명령, 공 하나씩 진행하는 실행 뼈대 |
| 알려진 문제 | 정지 뒤 피드가 돌아올 때 비트가 뒤로 튄다(작업 1) | 고친다 |
| 출력 | 계약 1판의 `log/`, `truth/`와 matplotlib 그림 | 같은 표를 API와 화면으로 낸다 |
| `prediction` | 문서에 열 목록만 있고 스키마와 읽기가 없다 | 스키마, 읽기, 화면에 겹쳐 보기 |
| 가져오기 | 깊이 로그 CSV만 | 시간 로그 CSV도 |
| 가상 실험 | T01~T11 | T12 |
| CLI | `run`, `validate`, `presets`, `equipment`, `check`, `import-csv`, `version` | `serve`, `bundle` |
| 화면 | 없음. `.gitignore`에 `node_modules/`, `web/dist/`가 있다 | `web/` |
| 테스트 | 643개. 코어 2개 환경에서 약 2분 50초 | 기존 테스트는 그대로 통과해야 한다 |

설계의 전제로 삼은 것은 `main`의 코드로 미리 확인했다.

- 공을 0.5초씩 끊어 `advance`를 불러도 한 번에 실행한 것과 CSV가 바이트 단위로 같다(시간 영역 예시 둘과 T11). 속도는 실시간의 330~410배이고, 0.5초 한 토막의 계산은 가장 길 때 15 ms였다.
- 공 시계의 정한 시각에 설정값을 바꾸고 `command`를 부르는 대본을 두 번 실행하면 결과가 같고, 벽시계 토막 길이를 바꿔도 같다.
- 브라우저 시험: Playwright의 브라우저 내려받기는 작업 환경에서 막힐 수 있다. 설치된 Chrome(`/usr/bin/google-chrome`)을 `channel: 'chrome'`으로 쓰면 창 없이 WebGL까지 그리고 화면을 찍을 수 있었다.

## 시작 전

1. [ARCHITECTURE.md](ARCHITECTURE.md), [DATA_CONTRACT.md](DATA_CONTRACT.md), [SCENARIOS.md](SCENARIOS.md), [PHASE3.md](PHASE3.md)의 "구현하면서 정한 것"을 읽는다. `engine/time_domain.py`의 `HoleRun`, `engine/run.py`의 `run_scenario`, `contract/reader.py`의 `read_run`, `io/plots.py`의 트랙 목록과 색을 읽는다.
2. `main`에서 `git switch -c phase4`로 브랜치를 만든다. 세션에 브랜치가 지정되어 있으면 그 브랜치를 쓴다.
3. `pip install -e ".[dev]"` 후 `pytest`가 통과하는지 확인한다. `node --version`(20 이상)과 `google-chrome --version`을 확인한다.
4. 고치기 전에 예시 네 개(`scenarios/*.yaml`)와 가상 실험 전부(`scenarios/experiments/*.yaml`)를 저장소 밖의 임시 디렉터리에 `--no-plots`로 실행해 둔다. 작업 1과 2의 비교 기준이다.

## 지켜야 할 것

- 화면과 API는 계산하지 않는다. 물리, 환산 채널, 운전 지표는 패키지 함수가 낸 값을 그대로 쓴다. 화면이 하는 계산은 표시 단위 환산과 그리기뿐이고, 환산 계수는 서버가 준다(`measurement/channels.py`의 `field_unit`).
- 측정 자료와 정답 자료의 구분을 화면까지 지킨다. API는 `truth=1`을 준 요청에만 정답을 싣는다. 수동 조작에서 정답 보기를 끄면 서버가 정답을 보내지 않는다. 가져온 로그에는 정답이 없고, 화면은 그 상태를 정상으로 다룬다.
- 암반 물성을 추정·분류·보정하지 않는다(`CLAUDE.md`의 범위 규칙). 저장소 밖의 도구가 만든 `prediction` 표는 읽어서 그리기만 한다. 발파 설계도 넣지 않는다.
- L0의 출력은 바이트 단위로 유지한다. L1의 출력은 작업 1에서 한 번 바뀌고, 그 뒤로는 명령이 없는 시나리오의 출력이 바뀌지 않는다.
- 서버는 한 사람이 자기 컴퓨터에서 쓰는 도구다. 기본 주소는 `127.0.0.1`이고 인증은 없다. 작업 공간 밖의 파일을 읽거나 쓰지 않는다(경로를 해석한 뒤 검사한다). YAML은 `safe_load`로 읽고, 올리는 파일의 크기를 제한한다.
- 실제 광산 자료를 커밋하지 않는다. 시험 자료와 화면 그림은 시뮬레이터 출력으로 만든다.
- 그림의 규칙은 `io/plots.py`와 같게 한다: 명령은 점선, 측정값은 파란 선, 정답은 검은 선. 트랙의 순서와 색은 서버가 준다.
- 화면의 글은 한국어이고 한 파일(`web/src/strings.ts`)에 모은다. 코드와 주석은 영어다.
- 의존성을 늘리지 않는다. 파이썬은 선택 사양 `web`(fastapi, uvicorn, python-multipart)과 개발용 httpx만 더한다. 화면은 아래 "구성"의 목록만 쓴다.
- `pytest` 전체가 4분 안에 끝나게 한다. API 시험은 공 한두 개짜리 작은 시나리오로 한다.

## 미리 정한 설계

구현하면서 바꿔야 하면 바꾸고, 이 절과 해당 문서를 같은 커밋에서 고친다.

### 1. 구성

```
src/mwd_sim/
├─ engine/session.py     수동 조작 세션: 공 하나씩 진행, 명령 기록, 시나리오로 내보내기 (웹 없이 쓸 수 있다)
├─ store.py              작업 공간: 실행 디렉터리 목록, 만들기, 읽기(캐시), 지우기
├─ report/
│  ├─ view.py            계약 표 → 화면에 보낼 자료(열 단위 배열, 표시 단위, 구간 상세)
│  └─ kpi.py             운전 지표(설계 6)
├─ dataset/bundle.py     실행 묶음과 분할 목록(설계 7)
└─ api/
   ├─ app.py             create_app(작업 공간): 라우터, 오류 처리, 정적 파일
   ├─ schemas.py         응답 모형(pydantic)
   ├─ routes_*.py        meta, runs, scenarios, compare, imports, sessions
   ├─ jobs.py            오래 걸리는 실행을 뒤에서 돌리는 작업
   └─ live.py            세션과 웹소켓
web/                     화면(Vite, React, TypeScript)
├─ src/api/              API 호출과 응답 형(서버의 OpenAPI에서 생성)
├─ src/pages/            Runs, Viewer, Scenario, Manual, Compare
├─ src/tracks/           로그 트랙(캔버스에 직접 그린다)
├─ src/scene/            3차원(three.js)
├─ src/state/            화면 상태
├─ src/strings.ts        화면의 글
└─ e2e/                  Playwright 시험
Dockerfile, docker-compose.yml
docs/USER_GUIDE.md
```

화면의 의존성은 다음으로 한정한다: react, react-dom, react-router-dom, zustand, three, @react-three/fiber, @react-three/drei, d3-scale, d3-array, d3-scale-chromatic, 그리고 개발용 vite, typescript, vitest, eslint, @playwright/test, openapi-typescript. UI 프레임워크와 차트 라이브러리는 쓰지 않는다. 로그 트랙은 캔버스에 직접 그린다(세로 깊이 축, 상태 띠, 사건 표시, 여러 트랙의 십자선 맞춤을 마음대로 다루기 위해서다).

### 2. 작업 공간

`mwd-sim serve --workspace DIR`(기본 `./workspace`)가 쓰는 디렉터리다.

```
<작업 공간>/
├─ runs/<run_id>/        계약 형식의 실행 디렉터리. 시뮬레이션, 수동 조작, 가져온 로그가 모두 여기에 놓인다
├─ scenarios/            사용자가 저장한 시나리오(프리셋 목록에 함께 나온다)
├─ compare/<id>.json     전략 비교의 구성과 실행 목록
└─ bundles/<name>/       데이터셋 묶음
```

- `run_id`는 `<이름>-<YYYYMMDD-HHMMSS>-<4자리>`다. `manifest.json`에 `kind`(`simulated`, `manual`, `imported`)를 더한다.
- `serve`에 실행 디렉터리나 그 상위 디렉터리를 더 줄 수 있다(읽기 전용으로 목록에 넣는다).
- 프리셋은 저장소의 `scenarios/`(`cli._scenario_dir`가 찾는 곳)와 작업 공간의 `scenarios/`에서 읽는다.
- 실행 디렉터리는 `read_run`으로 읽어 최근 몇 개를 메모리에 둔다.

### 3. API

경로는 모두 `/api` 아래다. 표는 열 단위 JSON으로 보낸다: `{"columns": {"md_m": [...], "rop_m_s": [...]}}`. 값은 저장 단위(SI) 그대로, 빈칸은 `null`이다. 응답은 gzip으로 줄인다.

| 경로 | 내용 |
|---|---|
| `GET /meta` | 채널 사전(이름, 단위, 종류, 표시 단위와 계수), 품질 비트, 운전 상태, 사건 종류, 트랙 목록과 색, 패키지·계약 판 |
| `GET /presets`, `GET /presets/{name}` | 프리셋 목록, YAML과 기본값을 채운 시나리오 |
| `GET /equipment` | 장비 프로파일과 공구(편집 화면용) |
| `POST /scenarios/validate` | YAML → 오류 목록(필드 경로와 글), 기본값을 채운 시나리오, 공 수, 설정판별 운전 한계 |
| `POST /scenarios/geology-preview` | YAML → 암반 격자만 만든다(지질 시드) |
| `POST /runs` → `GET /jobs/{id}` | 시나리오를 뒤에서 실행한다. 진행(끝난 공 수 / 전체), 끝나면 `run_id` |
| `GET /runs`, `GET /runs/{id}`, `DELETE /runs/{id}` | 목록, 요약(공 표, 설정판, 공구 이력, 가진 표와 채널, 정답 유무), 지우기 |
| `GET /runs/{id}/scenario`, `GET /runs/{id}/download` | 실행한 시나리오(YAML), 실행 디렉터리(zip) |
| `GET /runs/{id}/holes/{hole}/interval` | 깊이 로그. `truth=1`이면 정답 열을 함께 |
| `GET /runs/{id}/holes/{hole}/sample` | 시간 로그. `columns`로 채널을 고른다 |
| `GET /runs/{id}/holes/{hole}/events` | 사건. `truth=1`이면 정답 사건을 함께 |
| `GET /runs/{id}/holes/{hole}/detail` | 구간 하나의 상세(설계 4) |
| `GET /runs/{id}/holes/{hole}/prediction` | 그 공의 `prediction` 행 |
| `GET /runs/{id}/paths` | 3차원용: 공별 구간 중심 좌표와 고른 채널의 값 |
| `GET /runs/{id}/geology`, `GET /runs/{id}/geology/{field}.bin` | 격자의 원점·간격·크기·암종 이름과 구조 목록, 필드 하나의 원시 배열(리틀 엔디언, C 순서, `unit_id`와 `is_void`는 uint8, 나머지는 float32) |
| `GET /runs/{id}/kpi` | 운전 지표(설계 6) |
| `POST /compare` → `GET /compare/{id}` | 기준 시나리오와 변형 목록을 실행하고 지표를 모은다 |
| `POST /imports` | CSV와 대응표를 올려 실행 디렉터리로 만든다 |
| `POST /sessions`, `WS /sessions/{id}/ws`, `POST /sessions/{id}/finish` | 수동 조작(설계 5) |

- 정답이 없는 실행에 `truth=1`을 주면 정답 없이 답하고 `has_truth: false`를 싣는다.
- 오류는 `{"detail": {"code": ..., "message": ..., "errors": [...]}}` 한 가지 모양으로 낸다. 설정 오류는 pydantic의 필드 경로를 그대로 싣는다.
- 시간 로그는 공 하나를 통째로 보낸다. 15 m 공 하나가 약 1만 7천 행이고, 표준 `json`으로 2.6 MB를 약 0.2초에 만들며 gzip으로 0.35 MB가 된다(`main`의 출력으로 잰 값). 행이 20만을 넘으면 일정 간격으로 줄이고 `decimated: true`를 싣는다.
- JSON에 `NaN`을 쓰지 않는다. 빈칸은 `null`이고 부동소수는 유효숫자 6자리로 줄인다.

### 4. 화면

다섯 화면을 둔다. 위쪽 띠에서 오간다.

| 화면 | 내용 |
|---|---|
| 실행 목록 | 작업 공간의 실행(이름, 종류, 엔진, 공 수, 정답 유무, 만든 때). 열기, 내려받기, 지우기, 로그 가져오기 |
| 보기 | 3차원과 공 로그, 구간 상세(아래 그림) |
| 시나리오 | 프리셋에서 시작해 지질, 장비와 제어, 패턴, 엔진과 기록을 폼으로 고친다. YAML 탭에서는 전체를 직접 고친다. 고칠 때마다 검증하고, 지질은 미리 본다. 실행하면 진행을 보이고 끝나면 보기 화면을 연다 |
| 수동 조작 | 설계 5 |
| 전략 비교 | 기준 시나리오와 변형 2~4개의 지표 표와 막대 그림, 같은 공의 로그 겹쳐 보기 |

보기 화면의 배치:

```
┌─ 실행 이름 · 엔진 │ 공 ▾ │ 축: 깊이 | 시간 │ □ 정답 □ 예측 │ ▶ 재생 ──────────────────┐
├──────────────────────────┬────────────────────────────────────────────────────────┤
│ 3차원                     │ 트랙                                                    │
│  암반 단면 3장(정답)        │  암종(정답) │ 천공속도 │ 피드 압력 │ 회전 압력 │ 회전수 │    │
│  구조: 파쇄대, 공동,        │  타격압·공압 │ 축력 │ 토크 │ 상태 │ 사건 │ 품질           │
│        절리면, 얇은 층      │                                                        │
│  공 궤적(채널 값으로 색)     │  십자선을 모든 트랙과 3차원의 비트 표시가 함께 따라간다      │
├──────────────────────────┴────────────────────────────────────────────────────────┤
│ 구간 상세: 값과 종류(측정·환산·명령) │ 설정판·공구·교정 │ 품질 비트 │ 값이 빈 이유       │
└───────────────────────────────────────────────────────────────────────────────────┘
```

- 트랙: 깊이 축에서는 깊이가 아래로 늘고 트랙이 옆으로 놓인다. 시간 축에서는 시간이 옆으로 가고 트랙이 위아래로 놓인다. 시간 로그가 없는 실행은 깊이 축만 쓴다. 바퀴와 끌기로 확대하고 옮긴다.
- 명령이 있는 채널(피드, 회전수)은 명령을 점선으로 함께 그린다. 정답을 켜면 짝이 되는 정답 열(`rop_true_m_s`, `wob_true_N` 등)과 암종 열, 정답 사건을 더한다.
- 예측을 켜면 `prediction/`의 표를 해당 트랙에 겹친다(값과 `lower`~`upper` 띠, 보류한 구간은 `withheld_reason`).
- 구간 상세는 고른 구간의 값마다 채널 사전의 종류(센서, 환산, 명령)를 붙이고, 그 구간에 적용된 `config_id`, `run_id`, 교정 여부, 품질 비트의 이름을 보인다. 값이 비었으면 이유를 적는다(설치하지 않음, 교정 없음, 포화, 신규 굴진 없음).
- 3차원: 좌표는 ENU다(동 → x, 위 → y, 북 → −z). 암반은 세 방향의 단면에 암종이나 강도를 색으로 입히고, 단면 위치를 옮길 수 있다. 구조는 도형으로 그린다. 공은 구간 값으로 색을 입힌 선이고, 누르면 그 공을 고른다. 정답을 끄면 암반과 구조를 숨긴다.
- 재생: 십자선을 시간(없으면 깊이)을 따라 움직인다. 속도를 고를 수 있다.

### 5. 수동 조작

엔진 쪽(작업 2). 웹 없이 파이썬에서 쓸 수 있어야 한다.

- `HoleRun`에 실행 중 입력을 더한다: 설정값(`feed_pressure_pa`, `omega_rad_s`, `percussion_pressure_pa`)과 제어 모드. 설정값은 그때부터 계획값(운전 변동 포함) 대신 쓰이고, 운전 한계 안으로 자른다. 기존 `command`와 함께 입구를 하나로 모은다.
- 시나리오에 시각으로 주는 명령을 더한다.

```yaml
operation:
  commands:
    - {hole_id: H001, t_s: 62.0, type: set, feed_pressure_bar: 50, rpm: 160, percussion_pressure_bar: 150}
    - {hole_id: H001, t_s: 100.0, type: flush_only, duration_s: 10}
    - {hole_id: H001, t_s: 180.0, type: mode, mode: const_rop, rop_m_per_min: 1.0}
    - {hole_id: H001, t_s: 240.0, type: abort, reason: stopped}
```

- `t_s`는 그 공을 시작한 뒤의 시간이다. 명령은 그 시각 이후 첫 제어 주기에 적용한다. 받을 수 없는 상태에서 온 명령은 버리고 그 사실을 남긴다.
- `engine/run.py`의 공 반복을 "시작, 공 하나 더하기, 끝내기"로 나눠 `run_scenario`와 세션이 함께 쓴다. `run_scenario`에 공이 끝날 때마다 부르는 진행 콜백을 더한다.
- `engine/session.py`의 `ManualSession`: 시나리오의 공을 순서대로 뚫는다. `advance(초)`, `submit(명령)`, `finish()`, `scenario()`.
  - `submit`은 명령에 지금의 공 시계를 찍어 기록하고, 대본의 명령과 같은 길로 적용한다.
  - `finish`는 진행 중인 공을 `abort`(`reason: stopped`)로 끝내고 결과 표를 만든다.
  - `scenario()`는 세션을 다시 만드는 시나리오를 준다: 원래 시나리오에 기록한 명령을 `operation.commands`로 넣고, 시작하지 않은 공이 있으면 패턴을 뚫은 공만의 `hole_list`로 바꾼다.
  - 엔진이 `time_domain`이고 설정판이 하나인 시나리오에서만 연다.
- 세션이 쓴 결과와, `scenario()`를 `run_scenario`로 다시 실행한 결과는 CSV가 바이트 단위로 같아야 한다.

서버와 화면 쪽(작업 10).

- 웹소켓으로 주고받는다. 서버는 벽시계 0.1초마다 `배속 × 0.1초`만큼 `advance`하고 그동안 나온 표본, 닫힌 구간, 사건, 상태를 보낸다.

| 방향 | 메시지 |
|---|---|
| 화면 → 서버 | `start`, `pause`, `speed`(1, 5, 20, 최대), `set`(설정값), `mode`, `command`(`flush_only`, `stop`, `reenter`, `abort`), `next_hole`, `finish` |
| 서버 → 화면 | `hello`(공 목록, 운전 한계, 처음 설정값, 채널), `samples`, `interval`, `event`, `status`(공, 상태, 시각, 깊이, 받은 명령과 버린 명령), `hole_done`, `finished`(`run_id`), `error` |

- 화면의 배치: 왼쪽에 조작(모드, 설정값 세 개의 슬라이더와 운전 한계 표시, 세척만·정지·재진입·중단 단추), 가운데에 계기(깊이 막대, 천공속도, 압력, 회전수의 숫자와 최근 60초 곡선, 운전 상태), 오른쪽에 사건 목록, 아래에 닫힌 구간이 쌓이는 깊이 로그.
- 정답 보기는 세션을 만들 때 정한다. 끄면 운전자가 실제로 볼 수 있는 것만 보인다. 끝낸 뒤 보기 화면에서는 정답을 볼 수 있다.
- 끝내면 실행 디렉터리(`kind: manual`)로 저장하고, 그 `scenario.yaml`이 위의 `scenario()`다.

### 6. 운전 지표

`report/kpi.py`. 측정 자료만으로 계산하므로 가져온 로그에도 쓴다. 실행 전체, 설정판별, 공별로 낸다.

| 지표 | 정의 | 쓰는 표 |
|---|---|---|
| 신규 굴진 길이 (m) | `new_length_m`의 합 | `interval` |
| 총 시간, 굴진 시간 (h) | 공의 끝 시각 − 시작 시각의 합(시각이 없으면 빈칸), `t_valid_s`의 합(없으면 길이 / 천공속도의 합) | `hole`, `interval` |
| 생산성 (m/h) | 신규 길이 / 총 시간, 신규 길이 / 굴진 시간 | |
| 에너지 (kWh/m) | 구간 일과 `work_lost_J`의 합 / 신규 길이. 환산할 수 없으면 빈칸 | `interval` |
| 공구 | 비트 교체 횟수, 비트당 굴진 길이 | `tool_run` |
| 개입 횟수 | `limit`, `anti_jam`, `flush_only`, `stop`, `reentry`, `fault` 사건 수 | `event` |
| 깨끗한 길이 비율 | `quality`가 0인 구간 길이 / 전체 | `interval` |
| 마모 (정답이 있을 때) | 마모도 증가 / 신규 길이 | `tool_truth` |

- 타격 일은 착암기 쪽 에너지다([DATA_CONTRACT.md](DATA_CONTRACT.md) §3.7). 방식이 다른 설정판의 에너지를 나란히 놓을 때는 그 사실을 화면에 적는다.
- 전략 비교의 변형은 시나리오의 값 몇 개를 바꾸는 목록이다(`{"equipment.0.control.mode": "const_rop", ...}`). 시드는 기준과 같다.

### 7. 데이터셋 묶음

`mwd-sim bundle SPEC.yaml --out DIR`. 기준 시나리오를 변형해 여러 번 실행하고 분할 목록을 쓴다.

```yaml
name: demo_bundle
base: scenarios/bench_rotary.yaml
variants:
  seeds: {geology: [1, 2, 3], operation: [1], sensor: [1]}
  equipment: [{label: tool_a, patch: {...}}, {label: tool_b, patch: {...}}]
  logging: [{label: d05, patch: {logging.depth_interval_m: 0.05}}]
split:
  group_by: bench                 # 나누지 않는 단위: hole 또는 bench
  fractions: {train: 0.7, val: 0.15, test: 0.15}
  holdout:
    - {name: ood_tool, by: tool, values: [tool_b]}
    - {name: ood_rock, by: unit, values: [hard], min_fraction: 0.05}
  seed: 0
```

```
<묶음>/
├─ bundle.yaml          기본값을 채운 명세
├─ variants.csv         variant_id, 시드, 변형 이름
├─ splits.csv           variant_id, hole_id, site, bench, split, reason
└─ runs/<variant_id>/   계약 형식의 실행 디렉터리
```

- 위계는 현장 → 벤치(라운드) → 공이다. 현장은 기준 시나리오, 벤치는 지질 시드 하나다.
- 한 공의 구간은 모두 같은 분할에 들어간다. `group_by: bench`이면 한 벤치의 공이 모두 같은 분할에 들어간다.
- `holdout`에 걸린 공은 학습·검증·시험 어디에도 넣지 않고 따로 둔다. 공구는 설정판의 공구로, 암상은 정답 자료에서 그 공이 지난 길이 비율로 판정한다.
- `splits.csv`는 정답 자료를 써서 만든 목록이다. 측정 자료 쪽에 두지 않는다.
- 같은 명세는 같은 묶음을 만든다.

### 8. 스키마와 계약에 더하는 것

| 대상 | 더하는 것 | 작업 |
|---|---|---|
| 시나리오 `operation.commands[]` | 설계 5의 명령. 시간 영역 엔진에서만 | 2 |
| `prediction/<model_id>.csv` | 실행 디렉터리의 최상위에 둔다. 열은 [DATA_CONTRACT.md](DATA_CONTRACT.md) §3.9. `log/`도 `truth/`도 아니다 | 3 |
| `manifest.json` | `kind` | 3 |
| 가져오기 대응표 | 시간 로그(`table: sample`, 시각 열, `md_m`) | 12 |
| 묶음 명세와 `splits.csv` | 설계 7 | 13 |

계약 판은 1판 그대로다. 표의 열은 바꾸지 않는다.

### 9. 확인 방법

- 파이썬: `pytest`. API는 `fastapi.testclient`로 시험한다(웹소켓 포함).
- 화면: `npm run typecheck`, `npm run lint`, `npm test`(vitest, 그리기와 무관한 함수), `npm run build`.
- 브라우저: Playwright. `channel: 'chrome'`과 `--enable-unsafe-swiftshader`로 설치된 Chrome을 쓴다. 시험 서버는 작은 시나리오를 미리 실행해 둔 임시 작업 공간으로 띄운다.
- 화면을 찍어 직접 본다. 작업 6부터는 작업마다 그 화면의 그림을 찍어 보고, 트랙이 비었거나 축과 단위가 틀리지 않았는지 확인한다. 대표 그림은 `docs/images/ui_*.png`에 둔다.
- CI에 화면 작업(`web`: 형 검사, 린트, 단위시험, 빌드)과 브라우저 작업(`e2e`: `npx playwright install --with-deps chromium` 뒤 같은 시험, 그림을 산출물로 올림)을 더한다. 작업 환경에 Chrome이 없으면 CI의 그림을 내려받아 확인한다.

## 진행 상황

작업 하나를 커밋할 때마다 표시한다. 작업 번호는 가상 실험 번호(T01~T12)와 다른 것이다. 세션이 끊기거나 대화가 요약되면 이 목록과 `git log`로 이어 갈 곳을 찾는다.

- [x] 작업 1: 정지 뒤 복귀 때의 비트 반동 수정
- [x] 작업 2: 실행 중 입력과 수동 세션
- [x] 작업 3: 작업 공간, 보기 자료, 운전 지표
- [x] 작업 4: API 서버 — 읽기
- [x] 작업 5: API 서버 — 검증, 실행, 미리보기
- [x] 작업 6: 화면 뼈대와 실행 목록
- [x] 작업 7: 보기 화면 — 로그 트랙과 구간 상세
- [ ] 작업 8: 보기 화면 — 3차원 (끝나면 초안 PR)
- [ ] 작업 9: 시나리오 화면
- [ ] 작업 10: 수동 조작 화면
- [ ] 작업 11: 전략 비교
- [ ] 작업 12: 실제 로그 가져오기와 재생
- [ ] 작업 13: 데이터셋 묶음(T12)
- [ ] 작업 14: 배포, 설명서, 문서

## 작업 순서

각 작업은 구현, 테스트, 커밋을 한 묶음으로 한다. 작업마다 `pytest`, `ruff check .`, `ruff format --check .`를 통과시키고, 작업 6부터는 `web/`의 형 검사, 린트, 단위시험, 빌드도 통과시킨다.

### 작업 1. 정지 뒤 복귀 때의 비트 반동 수정

- 현상(`main`에서 확인). `scenarios/drift_percussive_time.yaml`의 수평 탑해머 공에 1.0 m에서 10초 `stop`이나 `flush_only`를 넣으면, 피드가 램프로 돌아오는 동안 비트가 약 22 mm 뒤로 물러났다가 돌아온다. 뒤로 가는 속도는 0.13 m/s로 이송 속도 상한(0.10 m/s)보다 빠르다. 타격압을 0.7배로 낮춘 같은 조건에서는 0.17 m/s가 되어 로거가 깊이 점프로 판정하고, 공이 끝날 때까지 품질 비트 2가 서며 `bottom_m`이 `md_m`보다 12 mm 앞선다.
- 원인. 접촉 스프링에 눌려 있던 변위(약 1 mm)의 탄성 에너지가 피드 힘이 없는 동안 움직이는 질량의 속도로 바뀐다. `engine/step.py`의 `step`은 전진 속도만 상한으로 막고 후진은 막지 않는다.
- 고칠 것. 피드가 전진 구동하는 걸음(`step`)에서는 비트가 뒤로 가지 않게 한다. `v_new < 0`이면 0으로 두고, 접촉 중이면 접촉력을 그 속도로 다시 풀고, 실린더가 받친 힘을 `p_feed_A`에 반영한다(이송 속도 상한에 걸렸을 때와 같은 처리다). 후진은 정한 속도의 이동(`idle_step`)으로만 한다.
- [PHYSICS.md](PHYSICS.md) §2의 식 A6 아래와 §14에 "피드 실린더는 전진 구동 중에 뒤로 밀리지 않는다(가정)"를 적는다.
- 시험 구현에서는 이 수정으로 기존 테스트 643개가 그대로 통과했다. 출력은 정지가 있는 시나리오(`bench_rotary_time`, `T02_rod_joints_time`, `T07_flush_only`)에서만 바뀌었고 `drift_percussive_time`과 `T11_reentry`는 바이트 단위로 같았다.
- 테스트
  - 수평 탑해머 공에서 `stop`, `flush_only`, 로드 연결 뒤에 `md_m`이 표본 사이에 깊이 분해능의 2배 넘게 줄지 않는다. 타격압을 0.7배로 낮춘 조건을 포함한다.
  - 주입하지 않은 `depth_jump` 사건이 없고, 공이 끝날 때 `bottom_m`과 `md_m`이 같다.
  - L0 출력은 시작 전에 만든 것과 바이트 단위로 같다.
- README의 시간 영역 그림을 다시 만든다. 바뀐 시나리오 목록을 커밋 메시지에 적는다.
- 구현하면서 정한 것
  - 후진을 막은 걸음은 이송 속도 상한에 걸린 걸음과 같은 식으로 실린더가 받친 압력을 구한다. 받친 힘이 구동력보다 크면 공급압이 그대로 기록된다.
  - 테스트는 `tests/test_pause_recovery.py`에 둔다. 막장 예시의 공 하나를 2 m로 줄이고 1.0 m에서 10초 멈춘다(`stop`, `flush_only`, 로드 연결 × 타격압 1.0배, 0.7배). 수정 전 코드에서는 13개 가운데 10개가 실패한다.
  - 출력이 바뀐 시나리오는 `bench_rotary_time`, `T02_rod_joints_time`, `T07_flush_only` 셋이다. 나머지 15개(L0 전부, `drift_percussive_time`, `T11_reentry` 포함)는 바이트 단위로 같다.

### 작업 2. 실행 중 입력과 수동 세션

- `HoleRun`: 설정값과 모드를 바꾸는 입력, 시각으로 주는 명령의 적용(설계 5). 모드를 바꿀 때는 `ModeController.switch`를 쓴다(출력이 튀지 않는다).
- `config.py`: `operation.commands`. `hole_id`가 패턴에 없거나, `quasi_static`과 함께 주거나, 설정값이 운전 한계 밖이면 구성 오류다.
- `engine/run.py`: 공 반복을 나누고 진행 콜백을 더한다. `engine/session.py`: `ManualSession`.
- 테스트
  - 명령이 없는 시나리오의 출력이 작업 1을 마친 때와 바이트 단위로 같다(예시 넷과 가상 실험 전부).
  - 설정값을 바꾸면 그 뒤의 명령 채널과 천공속도가 따라 바뀐다. 운전 한계 밖의 값은 한계로 잘린다.
  - `set`, `mode`, `flush_only`, `stop`, `reenter`, `abort`를 섞은 대본으로 세션을 돌리고, `scenario()`를 `run_scenario`로 다시 실행하면 CSV가 바이트 단위로 같다. 공 둘 가운데 하나만 뚫고 끝낸 경우도 같다.
  - `advance`를 부르는 토막 길이를 바꿔도 결과가 같다.
  - 받을 수 없는 상태의 명령은 버려지고, 다시 실행해도 똑같이 버려진다.
- 구현하면서 정한 것
  - 실행 중 입력의 입구는 `HoleRun.submit(CommandConfig)` 하나다. 시나리오의 `operation.commands`와 세션의 `submit`이 같은 대기열에 들어가고, 같은 주기의 명령은 넣은 순서대로 적용한다. 깊이로 주는 `operation.actions`는 전처럼 `command`로 바로 적용한다.
  - `flush_only`, `stop`, `reenter`는 깊이 조작과 같이 `COLLAR`, `DRILL`, `LIMIT`에서만 받는다. 시각으로 주는 `abort`는 공이 끝나지 않았으면 어느 상태에서든 받는다(세션의 `finish`가 로드 연결 중에도 공을 끝낼 수 있어야 한다). `set`과 `mode`는 상태와 무관하게 받는다.
  - `mode` 명령에 `rot_pressure_bar`를 더했다. `rot_pressure_feed` 모드는 기준 회전압이 있어야 하고, 장비 설정에 없으면 명령으로 줘야 한다. `const_rop`의 `rop_m_per_min`도 같다. 둘 다 없으면 구성 오류다.
  - 설정값의 운전 한계는 `equipment/rig_config.py`의 `setting_window`가 준다: 피드압은 피드력 한계를 공칭 기구로 환산한 값, 회전수와 타격압은 한계 그대로다. 타격이 없는 공법에 타격압을 주면 구성 오류다.
  - 시나리오의 설정값이 한계 밖이면 구성 오류이고, 세션의 `submit`은 한계로 자른 값을 기록한다(그래야 `scenario()`가 유효하다). 엔진도 적용할 때 한 번 더 자르고 그 사실을 명령 기록에 남긴다.
  - 명령이 어떻게 됐는지는 `RunResult.commands`(`hole_id`, `t_s`, `type`, `taken`, `note`)에 남는다. 공이 먼저 끝나 적용하지 못한 명령도 버린 것으로 남는다. 작업 3에서 `manifest.json`에 싣는다.
  - 시간 로그의 `mode` 열은 모드를 바꾼 표본부터 새 모드를 적는다.
  - 세션은 `advance`가 다음 공을 스스로 시작한다. `auto_next=False`로 열면 `next_hole()`을 불러야 시작한다(작업 10의 서버가 쓴다).
  - `fan` 패턴은 공의 방향을 각도가 아니라 벡터로 만들어서, `hole_list`로 옮기면 마지막 자리가 달라질 수 있다. 세션은 열 때 `hole_list`로 옮긴 공이 원래 공과 똑같은지 보고, 다르면 처음부터 `hole_list`로 뚫는다.
  - 작업 1을 마친 때와의 비교는 예시 넷과 가상 실험 열넷을 `--no-plots`로 실행해 CSV를 견줬다(18개 모두 같다). 기준 출력은 저장소에 두지 않으므로, 저장소의 테스트는 명령 없는 세션이 `run_scenario`와 같은 파일을 내는지를 본다.
  - `mwd-sim validate`가 공 이름과 명령의 한계까지 검사한다(`engine/run.py`의 `plan_holes`).
  - 시나리오를 YAML로 쓸 때는 키 순서를 지킨다(`sort_keys=False`). 암종 번호가 `geology.units`의 순서를 따르기 때문이다.

### 작업 3. 작업 공간, 보기 자료, 운전 지표

- `store.py`(설계 2), `report/view.py`, `report/kpi.py`(설계 6).
- `contract/tables.py`에 `PREDICTION` 스키마, `reader.py`가 `prediction/*.csv`를 읽는다. `writer.py`가 `manifest.json`에 `kind`를 적는다. [DATA_CONTRACT.md](DATA_CONTRACT.md) §2, §3.9를 고친다.
- `report/view.py`: 공 하나의 깊이 로그·시간 로그·사건을 열 단위로 내는 함수, 구간 상세, 3차원용 공 경로, 표시 단위 표. 트랙 목록과 색은 `io/plots.py`의 것을 함께 쓴다(한 곳에서 정의).
- 테스트
  - 예시 넷의 출력으로 지표를 계산한다. 신규 길이, 총 시간, 사건 수가 표에서 직접 센 값과 같다. 가져온 로그(정답 없음)에서도 계산된다.
  - 구간 상세가 값의 종류, 설정판, 공구 이력, 품질 비트 이름을 준다. 교정이 없는 설정판의 환산 채널은 "교정 없음"으로 나온다.
  - 작업 공간 밖을 가리키는 `run_id`(`..`, 절대 경로)는 거절된다.
  - 손으로 만든 `prediction` 표를 읽는다. 모르는 열은 검사기가 보고한다.
- 구현하면서 정한 것
  - 트랙 목록과 색은 `report/tracks.py`에 두고 `io/plots.py`가 가져다 쓴다. API가 matplotlib을 불러오지 않게 하기 위해서다. 암종처럼 이름으로 나누는 색은 같은 파일의 `CATEGORICAL`(8색, 순서 고정)을 쓴다.
  - 표시 단위 표(`view.display_units`)는 채널 사전에 없는 열 몇 개(`rop_true_m_s`, `wob_true_N`, `feed_cmd` 등)의 단위도 함께 준다. 환산 계수는 모두 `measurement/channels.py`의 `FIELD_UNITS`에서 온다.
  - `prediction`은 `log`도 `truth`도 아닌 세 번째 자리(`RunData.prediction`)에 둔다. `prediction/` 아래의 CSV를 모두 읽어 한 표로 합친다. `value` 말고는 선택 열이다. `mwd-sim check`는 이 표의 형식만 본다.
  - 구간 상세에서 값이 빈 이유는 `not_installed`, `no_calibration`, `no_new_depth`, `saturated`, `missing` 가운데 하나다. 설정판 문서에 있지만 기록하지 않은 채널은 열이 없어도 `not_installed`로 나열한다. `work_impact_J`는 타격압 센서가 없으면 `not_installed`다.
  - 비트 교체 횟수는 `tool_run`에서 교체 사유(`change_reason`)가 적힌 이력의 수다. 마지막 공 뒤에 바꾼 비트는 새 이력이 없으므로 이력 수에서 설정판 수를 빼면 하나가 빠진다. 사유 열이 없는 표에서만 그렇게 센다.
  - 가져온 로그처럼 `new_length_m`이 전부 빈 깊이 로그는 공별 첫 통과의 구간 길이를 신규 길이로 쓰고, 결과의 `notes`에 `length_from_interval_span`을 싣는다. 시각, 일, 사건, 공구 이력이 없으면 그 지표는 빈칸이다(0이 아니다).
  - 공별 지표에는 공구 지표와 마모를 넣지 않는다(비트 이력은 공 하나의 값이 아니다).
  - 지표와 구간 상세의 값은 유효숫자 6자리로 줄여서 낸다. 실행 디렉터리에서 읽은 표는 이미 6자리라 그대로 보낸다.
  - 작업 공간의 실행 이름은 영문자·숫자·`.`·`_`·`-`만 받는다. 바깥 실행 디렉터리(읽기 전용)는 디렉터리 이름이 `run_id`이고, 겹치면 `~2`를 붙인다.
  - `manifest.json`에 `kind`와 함께 명령 기록(`commands`)을 싣는다(작업 2의 기록).
  - 예시 시나리오의 결과는 `tests/conftest.py`의 `example`이 한 번만 계산해 여러 테스트가 함께 쓴다.

### 작업 4. API 서버 — 읽기

- `api/app.py`의 `create_app`, `routes_meta.py`, `routes_runs.py`(설계 3의 `GET` 경로). `pyproject.toml`에 선택 사양 `web`과 개발용 httpx.
- `mwd-sim serve [DIR...] --workspace DIR --host --port --scenarios DIR --static DIR --build --open`. `web` 사양이 없으면 설치 방법을 알려 주고 끝난다. 화면 묶음(`web/dist`)이 없으면 API는 그대로 돌고 `/`에 빌드 방법을 보인다. `--build`는 묶음이 없을 때 `npm ci`와 `npm run build`를 돌린다.
- 테스트(작은 시나리오를 실행해 둔 임시 작업 공간)
  - 경로마다 응답의 모양과 값이 표와 같다. `truth`를 주지 않으면 정답 열이 하나도 없다.
  - 필드 배열의 바이트 수가 격자 크기와 맞고, 다시 읽으면 `geology.npz`와 같다.
  - 없는 실행과 공은 404, 모양은 설계 3의 오류 형식이다.
  - 응답 시간: 공 하나의 깊이 로그 50 ms, 15 m 공의 시간 로그 500 ms(정답 포함), 공 96개 실행의 요약 200 ms 안(실행을 이미 읽어 둔 두 번째 요청 기준).
- 구현하면서 정한 것
  - 큰 표는 모형을 거치지 않고 바로 JSON으로 쓴다(`api/common.py`의 `fast_json`, `allow_nan=False`). 응답 모형(`api/schemas.py`)은 OpenAPI 문서와 화면의 형을 위해 경로에 적어 둔다.
  - gzip은 4단계로 줄인다. 15 m 공의 시간 로그(정답 포함 4.1 MB)가 0.05초에 0.78 MB가 된다. 9단계는 0.75초가 걸려 500 ms 기준을 넘는다.
  - 암반 격자는 전부 정답 자료다. `/runs/{id}/geology`와 `geology/{field}.bin`은 `truth=1`이 없으면 400(`truth_required`)으로 답한다. `truth=1`인데 격자가 없는 실행은 `{"has_truth": false}`(목록)와 404(필드)다.
  - 구조 목록은 실행의 `scenario.yaml`에 있는 `geology.features`에서 만든다. 면 구조마다 위쪽 단위 법선(ENU)을 함께 보내 화면이 주향·경사를 다시 풀지 않게 한다.
  - `/runs/{id}/kpi`도 `truth=1`일 때만 마모를 싣는다.
  - 구간 상세는 `index`(그 공의 깊이 로그 행 번호)로 고른다.
  - 오류 코드: `not_found`(404), `bad_name`(400, 받지 않는 이름), `invalid_request`(422, `errors`에 `query.index` 같은 경로), `truth_required`(400).
  - `/api`가 아닌 경로는 화면 묶음의 파일이고, 파일이 없으면 `index.html`이다(화면 안의 경로). 묶음이 없으면 빌드 방법을 적은 쪽을 보인다.
  - 개발용 사양 `dev`가 `web` 사양을 함께 깐다(`mwd-sim[web]`). 웹소켓을 위해 `web`은 `uvicorn[standard]`를 쓴다.
  - `serve`는 `127.0.0.1`이 아닌 주소로 열면 인증이 없다는 경고를 낸다.

### 작업 5. API 서버 — 검증, 실행, 미리보기

- `routes_scenarios.py`, `jobs.py`: 검증, 지질 미리보기, 실행 작업(한 번에 하나씩 뒤에서 실행), 프리셋, 장비 목록, 내려받기, 지우기.
- 테스트
  - 잘못된 시나리오는 필드 경로가 붙은 오류 목록으로 돌아온다. 운전 한계 밖의 설정값도 같다.
  - API로 실행한 결과의 `scenario.yaml`을 내려받아 `mwd-sim run`으로 다시 실행하면 CSV가 바이트 단위로 같다.
  - 작업의 진행이 공 수만큼 오르고 끝나면 실행이 목록에 나온다. 실패한 작업은 오류를 남기고 실행 디렉터리를 남기지 않는다.
  - 지질 미리보기의 격자가 같은 시드로 실행한 `geology.npz`와 같다.
- 구현하면서 정한 것
  - 요청 본문은 `{"yaml": "..."}`이고 1 MB까지 받는다. `POST /runs`는 `name`(실행 이름, 기본값은 시나리오 이름)도 받는다.
  - 검증은 `mwd_sim/validation.py`가 한다. 검사 자체는 `mwd-sim validate`와 같고, 결과를 `{"loc": "equipment.0.control.rpm", "msg": ...}` 목록으로 모은다. 시나리오 전체에 걸린 오류(운전 한계, 공 이름)는 글 앞의 경로를 떼어 `loc`으로 옮긴다. 이를 위해 피드 한계 오류는 준 필드(`control.feed_force_kn` 또는 `control.feed_pressure_bar`)를, 모르는 프로파일과 공구는 `profile`, `tool.id`를 글 앞에 적는다.
  - `POST /scenarios/validate`는 검증 결과가 본문이므로 문제가 있어도 200이다(`ok: false`). `POST /runs`는 같은 문제를 422(`invalid_scenario`)의 `errors`로 돌려주고 작업을 만들지 않는다.
  - 운전 한계(`limits`)는 시나리오가 맞을 때만 온다. 설정판마다 `control.feed_force_kn`, `control.feed_pressure_bar`, `control.rpm`, `control.percussion_pressure_bar`의 하한·상한을 그 필드의 단위로, 출처와 함께 준다. 화면이 단위를 바꾸지 않는다.
  - 지질 미리보기는 `geology`와 시드만 맞으면 된다(편집 중인 시나리오의 나머지는 보지 않는다). 응답은 `GET /runs/{id}/geology`와 같은 꼴에 `preview_id`와 `seed`가 붙고, 필드 배열은 `GET /scenarios/geology-preview/{preview_id}/{field}.bin`으로 읽는다. 서버는 마지막 미리보기 4개를 메모리에 둔다. 설계 3의 표에 없는 경로 하나가 늘었다.
  - 작업은 스레드 하나가 온 순서대로 처리한다(`api/jobs.py`). 상태는 `queued`, `running`, `done`, `failed`이고 `GET /jobs`가 목록을 준다. 서버를 다시 켜면 작업 목록은 비워진다.
  - 실행은 작업 공간의 `.tmp/` 아래에 쓰고, 다 쓴 뒤에 `runs/<run_id>`로 옮긴다. 실패하면 임시 디렉터리를 지운다. 내려받는 zip도 `.tmp/`에 만들고 보낸 뒤 지운다.
  - API로 만든 실행은 확인 그림을 그리지 않는다(화면이 그린다).
  - 시나리오 저장은 `PUT /presets/{name}`이다(작업 9에서 쓴다). 검증에 걸리는 초안도 저장한다. 예제와 같은 이름은 409(`name_taken`)다.
  - 읽기 전용 실행을 지우려 하면 403(`read_only`)이다.

### 작업 6. 화면 뼈대와 실행 목록

- `web/`: Vite, React, TypeScript. 개발 서버는 `/api`를 백엔드로 넘긴다. 응답 형은 `openapi-typescript`로 서버의 OpenAPI에서 만들고 저장소에 둔다(만드는 명령을 `package.json`에 둔다). CI의 `e2e` 작업에서 다시 만들어 저장된 것과 차이가 없는지 본다.
- 틀(위쪽 띠, 화면 전환, 오류 표시), 실행 목록 화면, `/meta`를 읽어 두는 상태.
- Playwright 설정과 첫 시험, CI의 `web`·`e2e` 작업(설계 9).
- 테스트: 실행 목록에 미리 만든 실행이 나오고, 누르면 보기 화면으로 간다. 브라우저 콘솔에 오류가 없다.
- 구현하면서 정한 것
  - 설계 1의 목록에 더해 `typescript-eslint`(ESLint가 TypeScript를 읽는 데 필요)와 형 꾸러미(`@types/react`, `@types/react-dom`, `@types/three`, `@types/d3-*`, `@types/node`)를 개발용으로 넣었다. `@vitejs/plugin-react`는 넣지 않았다(Vite가 JSX를 직접 바꾼다).
  - TypeScript는 5.9다. `openapi-typescript` 7과 `typescript-eslint` 8이 그 위 판을 아직 받지 않는다.
  - `@playwright/test`는 1.63.0으로 고정한다. 브라우저는 Playwright가 설치한 Chromium을 쓰고(`npx playwright install chromium`), `PW_CHANNEL=chrome`이나 `PW_CHROMIUM_PATH`로 설치된 브라우저를 쓸 수도 있다. 설계 9의 `channel: 'chrome'`을 기본으로 하지 않은 것은 CI와 작업 환경이 같은 설정으로 돌게 하기 위해서다.
  - 응답 형은 `npm run gen:api`가 만든다: `python -m mwd_sim.api.openapi`가 OpenAPI 문서를 내고 `openapi-typescript`가 `src/api/schema.d.ts`로 바꾼다.
  - 브라우저 시험의 서버는 `web/e2e/serve.py`다. 예제 셋(`bench_rotary_time`, `drift_percussive_time`, `bench_rotary`)을 실행하고 가져오기 예제를 더한 작업 공간을 새로 만들어 `web/dist`와 함께 띄운다.
  - 시험마다 브라우저 콘솔 오류, 화면 오류, 5xx 응답을 모아 하나라도 있으면 실패로 본다(`e2e/helpers.ts`).
  - 화면 주소는 `/`(실행 목록), `/runs/<run_id>`(보기), `/scenario`, `/manual`, `/compare`다. 위쪽 띠의 "보기"는 마지막으로 연 실행으로 간다.
  - 지우기는 한 번 더 물어본다(단추가 "지움 / 취소"로 바뀐다).

### 작업 7. 보기 화면 — 로그 트랙과 구간 상세

- `web/src/tracks/`: 축과 눈금, 곡선, 상태 띠, 사건 표시, 품질 표시, 십자선과 값 읽기, 확대와 이동, 깊이 축과 시간 축. 그리기와 무관한 부분(축척, 눈금, 구간 찾기, 단위 환산, 품질 비트 풀이)은 순수 함수로 두고 vitest로 시험한다.
- 공 고르기, 정답·예측 켜고 끄기, 구간 상세, 재생.
- 테스트(브라우저)
  - 시간 영역 예시의 공을 열면 트랙이 그려지고, 축을 시간으로 바꾸면 로드 연결 구간의 상태 띠가 보인다.
  - 정답을 끄면 정답 곡선과 암종 열이 없고, 서버에 `truth=1` 요청이 가지 않는다.
  - 구간을 누르면 상세에 값의 종류와 `config_id`가 나온다.
  - 가져온 로그(정답 없음)에서도 화면이 열리고 정답 단추가 꺼져 있다.
  - 찍은 그림을 `io/plots.py`가 그린 같은 공의 그림과 나란히 보고 값과 모양이 맞는지 확인한다.
- 구현하면서 정한 것
  - 한 공의 트랙은 캔버스 하나에 그리고, 십자선과 읽은 값은 그 위에 겹친 캔버스에 그린다(마우스를 움직일 때 곡선을 다시 그리지 않는다).
  - 트랙 순서는 `/api/meta`의 목록을 따른다. 그 공에 값이 없는 채널은 건너뛴다. 암종(정답) 열이 맨 앞, 상태·사건·품질이 맨 뒤다. 시간 축에서는 사건, 상태, 비트 깊이(센서, 신뢰 공저, 정답 위치), 채널, 품질 순서로 쌓는다. 시간 축에는 암종 열과 정답 사건이 없다(정답 사건 표에 시각이 없다).
  - 값 축은 확인 그림과 같이 0부터 99번째 백분위수의 1.25배까지다. 센서 스파이크는 위로 잘린다.
  - 깊이 로그는 구간마다 값이 하나이므로 계단으로 그린다(확인 그림은 구간 중심을 잇는다). 시간 로그는 화면 한 점마다 처음·최소·최대·마지막 표본만 남겨 그린다.
  - 측정 선이 가장 굵다. 정답 선이 겹쳐도 측정 선이 가장자리에 보인다.
  - 같은 종류의 사건 이름은 70픽셀 안에서 되풀이하지 않는다(센서 이상처럼 많은 사건).
  - 품질 트랙은 그 공에 세워진 비트마다 줄 하나를 쓴다. 이름은 십자선을 대면 머리에 나오고, 구간 상세에 뜻과 구간 안 비율이 나온다.
  - 정답 단추는 켜진 채로 시작한다. 끄면 요청에 `truth`를 붙이지 않으므로 서버가 정답을 보내지 않는다. 정답이 없는 실행에서는 단추가 꺼져 있고 눌리지 않는다.
  - 예측의 `target`이 트랙의 채널이나 그 정답 열이면 그 트랙에 겹치고, 아니면(암반 물성 등) 그 이름의 트랙을 하나 만든다. 정답을 켜면 같은 이름의 정답 열을 함께 그린다. 모형(`model_id`)마다 범주 색의 셋째 칸부터 차례로 쓴다.
  - 재생은 공의 시간을 따라간다. 깊이 축에서는 시간 로그의 `md_m`만 받아(`columns=md_m`) 그 시각의 비트 깊이로 십자선을 옮긴다. 시간 로그가 없으면 구간의 `t_total_s`를 쌓아 쓰고, 그것도 없으면 구간마다 1초로 본다. 속도는 1, 10, 60, 300배다.
  - 구간을 고르지 않았을 때 구간 상세는 한 줄짜리 안내로 줄어든다(트랙에 자리를 준다).
  - 십자선 위치와 그 자리의 상태·암종은 트랙 아래에 글로도 적는다(시험과 화면 읽기 도구가 읽는다).

### 작업 8. 보기 화면 — 3차원

- `web/src/scene/`: 격자 필드를 받아 단면 세 장에 입힌다. 구조(파쇄대, 공동, 절리면, 얇은 층), 공 궤적, 고른 공과 비트 위치, 범례, 보는 방향 단추.
- 테스트(브라우저): 캔버스가 비어 있지 않다(찍은 그림의 색 수로 확인). 공을 누르면 트랙이 그 공으로 바뀐다. 정답을 끄면 암반이 사라진다. 공 96개 실행에서도 열린다.
- 여기까지 끝나면 `main`으로 초안 PR을 열고 화면 그림을 본문에 넣은 뒤 다음 작업을 이어 간다.

### 작업 9. 시나리오 화면

- 프리셋 고르기, 폼(지질: 격자·층·암종 단위의 강도·구조 목록, 장비와 제어: 프로파일·공구·모드·설정값과 운전 한계 표시, 패턴, 엔진과 기록, 시드), YAML 탭, 검증 결과를 해당 입력에 표시, 지질 미리보기(작업 8의 3차원), 실행과 진행, 작업 공간에 시나리오 저장.
- 폼에 없는 필드는 YAML 탭에서 고친다. 폼과 YAML은 같은 시나리오 객체를 본다.
- 테스트(브라우저): 프리셋을 열어 층 두께와 피드 설정값을 바꾸고 실행하면 보기 화면이 열린다. 한계 밖의 설정값을 넣으면 그 입력에 오류가 붙고 실행 단추가 꺼진다. 저장한 시나리오가 프리셋 목록에 나온다.

### 작업 10. 수동 조작 화면

- `api/live.py`와 `routes_sessions.py`(설계 5의 메시지), 수동 조작 화면.
- 동시에 여는 세션 수를 제한하고, 연결이 끊긴 세션은 일정 시간 뒤 닫는다.
- 테스트
  - 파이썬: 웹소켓으로 `start`, `set`, `command`, `finish`를 보내면 표본과 상태가 오고, 저장된 실행의 `scenario.yaml`을 다시 실행한 결과가 저장된 CSV와 같다. 정답 보기를 끈 세션의 메시지에 정답 값이 없다.
  - 브라우저: 세션을 열어 시작하고, 피드 설정값을 낮추면 천공속도 숫자가 내려가고, 세척만 단추를 누르면 상태가 바뀐다. 끝내면 실행 목록에 `manual` 실행이 생긴다.
  - 배속 20에서 화면이 밀리지 않는다(서버가 한 토막을 0.1초 안에 계산한다).

### 작업 11. 전략 비교

- `routes_compare.py`: 기준 시나리오와 변형 목록을 차례로 실행해 지표를 모은다. 전략 비교 화면.
- 예시로 `scenarios/compare/`에 비교 구성 하나를 둔다(같은 암반에 정피드, 정관입률, 회전압 연동 피드).
- 테스트: 변형들의 `geology.npz`가 같다. 지표 표의 값이 `report/kpi.py`를 직접 부른 값과 같다. 화면에 변형 수만큼 행이 나온다.

### 작업 12. 실제 로그 가져오기와 재생

- `contract/importer.py`: 시간 로그 가져오기. 시각 열과 `md_m`으로 `seq`, `bottom_m`, 표본의 천공속도와 품질 비트를 만들고, 로거의 집계기(식 L1)로 깊이 로그를 만든다. 공칭 기구 치수가 없으면 환산 채널은 비운다.
- `routes_imports.py`와 가져오기 창(CSV와 대응표 올리기, 검사기 결과 보이기).
- `examples/import/`에 시간 로그 예시(시뮬레이터 출력을 현장 단위 CSV로 바꾼 가상 자료)와 대응표를 더한다.
- 테스트
  - 시간 영역 예시의 `sample`을 현장 단위 CSV로 내보냈다가 다시 가져오면 `md_m`, 압력, 회전수가 유효숫자 6자리에서 같고, 상태 열을 함께 가져오면 만든 깊이 로그의 구간별 천공속도가 원래 깊이 로그와 1% 안에서 같다.
  - 가져온 실행이 보기 화면에서 시간 축으로 열리고 재생된다. 정답 단추는 꺼져 있다.
  - 단위가 틀린 대응표(bar 값을 Pa 열에)는 검사기 오류로 화면에 나온다.

### 작업 13. 데이터셋 묶음(T12)

- `dataset/bundle.py`, `mwd-sim bundle`(설계 7). 예시 명세 `scenarios/bundles/T12_holdout.yaml`: 공구 둘, 지질 시드 셋, 암상 하나를 뺀다.
- 테스트(`tests/test_experiments.py`의 T12)
  - 한 공의 구간이 두 분할에 나뉘지 않는다. `group_by: bench`이면 한 벤치의 공이 한 분할에 있다.
  - 학습·검증·시험 분할에 뺀 공구의 공과, 뺀 암상을 정한 비율 넘게 지난 공이 없다. 따로 둔 분할에는 그런 공만 있다.
  - 같은 명세로 두 번 만든 `splits.csv`와 실행의 CSV가 바이트 단위로 같다.
- [SCENARIOS.md](SCENARIOS.md) §2에 T12의 구성을 적는다.

### 작업 14. 배포, 설명서, 문서

- `Dockerfile`(화면을 빌드하는 단계와 파이썬 단계), `docker-compose.yml`(작업 공간을 볼륨으로, 포트는 로컬로만). `docker compose up` 하나로 화면이 뜬다.
- `docs/USER_GUIDE.md`(새 문서): 설치와 실행, 화면별 사용법, 시나리오 만들기, 새 장비 프로파일 추가(공개 수치와 출처가 있을 때 `data/equipment.csv`에, 없으면 프로파일 없이 한계와 가정값을 시나리오에), 지질 프리셋 추가, 로그 가져오기와 대응표, 수동 조작과 기록 재생, 전략 비교, 묶음, 저장소 밖 도구의 `prediction` 표 놓는 법.
- 문서: [ARCHITECTURE.md](ARCHITECTURE.md)(§3, §7, §9, §11, §13, §14), [DATA_CONTRACT.md](DATA_CONTRACT.md), [ROADMAP.md](ROADMAP.md), `README.md`(화면 그림과 실행 방법), `CLAUDE.md`(명령과 현재 단계).
- PR 본문에 완료 기준 표, 화면별 그림, 확인이 필요한 점을 적는다.

## 완료 기준

- [ ] `docker compose up` 또는 `mwd-sim serve --build` 하나로 백엔드와 화면이 뜨고, 예시 실행 넷이 보기 화면에서 열린다
- [ ] 화면에서 고쳐 실행한 시나리오를 내려받아 `mwd-sim run`으로 실행하면 CSV가 바이트 단위로 같다
- [ ] 수동 조작으로 뚫은 실행의 `scenario.yaml`을 다시 실행하면 CSV가 바이트 단위로 같다
- [ ] 정답을 끈 화면과 정답 보기를 끈 세션에는 정답 값이 전달되지 않는다
- [ ] 가져온 로그(깊이 로그, 시간 로그)가 시뮬레이터 출력과 같은 화면에서 열리고 재생된다
- [ ] 전략 비교가 같은 암반에서 변형별 지표를 내고, 값이 `report/kpi.py`와 같다
- [ ] 가상 실험 T12가 통과한다
- [ ] 정지 뒤 복귀에서 비트가 뒤로 튀지 않고, 주입하지 않은 깊이 점프가 없다
- [ ] L0의 출력이 Phase 3과 바이트 단위로 같다
- [ ] `pytest`(4분 안), `ruff check .`, `ruff format --check .`, 화면의 형 검사·린트·단위시험·빌드, 브라우저 시험이 통과한다
- [ ] 설명서만 보고 새 지질 프리셋과 장비 설정판을 더해 실행할 수 있다(설명서의 예를 그대로 따라 해 확인한다)
- [ ] 문서 갱신(작업 14)

## 이번 단계에서 하지 않는 것

- 천공 로그에서 암반 물성을 추정·분류·보정하는 코드, 발파 설계와 장약량 계산
- 실제 로그의 명령을 시뮬레이터에 넣어 맞춰 보는 일(암반 계수를 로그에 맞추는 것은 추정이다)
- 사용자 계정, 인증, 여러 사람이 함께 쓰는 서버, 인터넷 공개 배포
- 화면에서 장비 프로파일 표(`data/*.csv`)를 고치는 기능
- 확공(`REAM`), 여러 붐의 공급 공유, 여러 공을 동시에 운전하는 수동 조작
- 화면 묶음을 파이썬 휠에 넣어 배포하는 일(Docker와 `--build`로 대신한다)
- 영어 화면. 글은 한 파일에 모아 두기만 한다

## 판단이 필요한 경우

- 문서에 없는 세부 사항은 가장 단순한 쪽으로 정하고, 정한 내용을 해당 작업 아래 "구현하면서 정한 것"에 한 줄로 적는다.
- 계약의 열, API의 경로와 응답 모양, 완료 기준을 바꿔야 하면 사용자에게 묻는다. 물을 수 없는 실행 환경이면 바꾼 이유를 적고 PR의 "확인이 필요한 점"에 올린다.
- 화면의 배치와 모양은 이 문서의 그림을 따르되, 찍은 그림을 보고 읽기 어려우면 고친다. 고친 것은 PR에 그림과 함께 적는다.
- 엔진의 결과가 이상해 보이면 화면에서 가리지 말고 엔진을 고치거나 PR에 적는다(작업 1처럼).
- 브라우저 시험을 작업 환경에서 돌릴 수 없으면 CI의 결과와 그림으로 확인하고, 그 사실을 PR에 적는다.
