# mwd_sim — Claude Code 작업 안내

## 프로젝트

천공기 모형과 가상 3차원 암반에서 MWD 로그를 생성하는 순방향 시뮬레이터.
장비 운전, 암반–비트 상호작용, MWD 계측을 계산해 측정 자료(`log/`)와 정답 자료(`truth/`)를 따로 내보낸다.
설계 기준은 연구 키트 v1.0이며, 그 내용은 `docs/`의 문서로 옮겨 두었다.

## 먼저 읽을 문서

1. `docs/ROADMAP.md` — 단계와 현재 위치
2. `docs/ARCHITECTURE.md` — 범위, 계층, 엔진, 패키지 구조, 인터페이스
3. `docs/PHYSICS.md` — 식, 단위, 기준 계산값, 가정 목록
4. `docs/DATA_CONTRACT.md` — 표, 채널 사전, 품질 비트
5. `docs/EQUIPMENT.md`, `docs/SCENARIOS.md` — 장비 프로파일, 가상 실험
6. `docs/USER_GUIDE.md` — 설치와 실행, 화면, 시나리오와 장비 설정판 만들기
7. 단계별 작업 지시서. Phase 4(`docs/PHASE4.md`)까지 끝났다. 다음 단계의 작업 지시서는 아직 없다.

`simple_v0` 모형과 스키마 1판(`scenarios/v0/`)의 기준은 `docs/v0/`에 있다.

"Phase N을 실행해"라는 요청을 받으면 해당 작업 지시서를 처음부터 끝까지 읽고, 적힌 순서대로 구현한다.

## 범위 규칙

- 이 저장소는 공개 저장소이며 순방향 모형만 다룬다.
- 천공 로그에서 암반 물성을 추정·분류·보정하는 코드나 문서는 이 저장소에 넣지 않는다. 요청을 받으면 넣기 전에 사용자에게 확인한다.
- 실제 광산 자료, 현장명, 장비 일련번호는 커밋하지 않는다. 예시는 모두 가상값으로 만든다.
- 원문 PDF와 연구 키트 원문은 커밋하지 않는다. 작업용 사본은 `refs/`에 둔다(`.gitignore`).
- `src/mwd_sim/data/`의 표에는 출처가 있는 공개 수치만 넣는다. 제작사 표 전체를 옮기지 않고 필요한 값만 출처와 함께 넣는다.
- 실제 기종의 제어 알고리즘과 보호 설정값을 만들어 내지 않는다.

## 명령

```bash
pip install -e ".[dev]"     # 설치
pytest                      # 테스트
ruff check . && ruff format --check .   # 린트와 서식 검사
mwd-sim run scenarios/bench_rotary.yaml --out out/bench_rotary            # 준정적 엔진
mwd-sim run scenarios/bench_rotary_time.yaml --out out/bench_rotary_time  # 시간 영역 엔진
mwd-sim check out/bench_rotary_time                                       # 계약 검사
mwd-sim bundle scenarios/bundles/T12_holdout.yaml --out out/T12           # 데이터셋 묶음
mwd-sim serve --build --examples                                          # 화면과 API (http://localhost:8000/)

cd web && npm ci                                  # 화면 개발
npm run typecheck && npm run lint && npm test && npm run build
npm run e2e -- --trace off                        # 브라우저 시험(Playwright)
npm run gen:api                                   # 서버의 응답 형이 바뀌면 src/api/schema.d.ts를 다시 만든다
```

## 코드 규칙

- Python 3.10 이상, 타입 힌트 필수, `src/` 레이아웃.
- 내부 계산은 SI 단위(m, s, kg, N, Pa, rad/s, W)로 하고, 입출력 경계에서만 바꾼다. 압력은 게이지압과 절대압을 구분한다.
- 공의 경사는 연직 하향에서 잰 `θ`, 방위는 북에서 시계 방향, 좌표는 ENU다(`docs/PHYSICS.md` §1).
- 변수와 열 이름에 단위 접미사를 붙인다. 측정 채널 이름은 `data/channels.csv`를 따른다.
- 난수는 `numpy.random.Generator`를 인자로 넘겨 쓴다. 전역 난수 상태를 쓰지 않는다. 같은 시드는 같은 결과를 낸다.
- 암반–비트 모형과 역학 식은 상태와 난수가 없는 순수 함수로 둔다.
- 준정적 엔진은 공 하나를 심도 방향 배열 연산으로 계산한다. 시간 영역 엔진의 한 걸음은 부동소수와 배열만 받는 함수로 둔다.
- 시간 영역 엔진의 제어기와 로거는 센서 사슬의 출력만 읽는다. 실제 축력, 실제 공저, 암반 물성을 읽지 않는다. 난수는 표본마다 뽑아 계산 간격을 바꿔도 수와 순서가 같게 한다.
- 준정적 엔진의 출력은 바이트 단위로 유지한다. 바꿔야 하면 사용자에게 먼저 확인한다.
- 설정은 pydantic 모델로 검증하고, 잘못된 값은 어느 필드가 틀렸는지 알 수 있는 오류로 알린다.
- 값이 없으면 비운다. 모르는 값을 0으로 채우지 않는다.
- 제원표에 없는 값은 `assumed`로 표시하고 `docs/PHYSICS.md` §14의 가정 목록에 적는다.
- 측정 자료에 넣을지 정답 자료에 넣을지 애매한 값은 정답 자료에 넣는다.
- 식을 구현할 때는 `docs/PHYSICS.md`(또는 `docs/v0/PHYSICS.md`)의 식 번호를 독스트링에 적는다.
- 화면과 API는 계산하지 않는다. 물리량, 환산 채널, 운전 지표는 패키지의 함수(`report/` 등)가 계산하고, 화면은 서버가 준 계수로 표시 단위만 바꿔 그린다.
- API는 `truth=1`을 준 요청에만 정답을 싣는다. 정답 보기를 끈 수동 조작 세션에는 정답을 보내지 않는다. 가져온 로그에는 정답이 없고, 화면은 그 상태를 정상으로 다룬다.
- 서버는 작업 공간 밖의 파일을 읽거나 쓰지 않는다(경로를 해석한 뒤 검사한다). 기본 주소는 `127.0.0.1`이고 인증은 없다. YAML은 `safe_load`로 읽고 올리는 파일의 크기를 제한한다.
- 시간 영역 엔진에서 명령이 없는 시나리오의 출력은 바이트 단위로 유지한다.
- 화면의 문구(한국어)는 `web/src/strings.ts` 한 파일에 둔다. 그림의 규칙은 `io/plots.py`와 같다: 명령은 점선, 측정값은 파란 선, 정답은 검은 선.
- 화면에 UI 프레임워크, 차트 라이브러리, YAML 라이브러리를 넣지 않는다. 의존성은 `docs/ARCHITECTURE.md` §13의 목록 안에서 쓴다.
- 코드와 주석은 영어, 문서(`docs/`, README)는 한국어.

## 작업 방식

- 단계마다 브랜치를 만든다 (예: `phase4`). 작업 단위별로 작게 커밋한다.
- 작업 하나를 끝낼 때마다 `pytest`와 `ruff check .`를 통과시킨다. 화면을 고쳤으면 `web/`의 형 검사, 린트, 단위시험, 빌드도 통과시킨다. `pytest` 전체는 4분 안에 끝나게 한다.
- 작업 지시서와 다르게 구현해야 할 이유가 생기면, 구현하고 나서 해당 문서를 같은 커밋에서 고친다.
- 단계가 끝나면 `docs/ROADMAP.md`의 상태와 `README.md`의 상태 표를 갱신한다.
