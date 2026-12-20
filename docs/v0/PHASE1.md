# Phase 1 작업 지시서 — 시뮬레이션 엔진과 CLI

> 완료한 단계의 작업 지시서다. 기록으로 남겨 둔다. 다음 단계는 [../PHASE2.md](../PHASE2.md).

Claude Code에서 "docs/v0/PHASE1.md를 읽고 Phase 1을 구현해 줘"라고 요청하면 이 문서대로 진행한다.

## 목표

시나리오 YAML 하나로 가상 암반과 천공 로그를 만들어 CSV와 그림으로 내보내는 파이썬 패키지와 CLI를 완성한다.

## 시작 전

1. `docs/v0/ARCHITECTURE.md`와 `docs/v0/PHYSICS.md`를 끝까지 읽는다.
2. `git switch -c phase1`로 브랜치를 만든다.
3. `pip install -e ".[dev]"` 후 `pytest`가 통과하는지 확인한다.
4. `docs/v0/PHYSICS.md` §8의 확인 사항을 먼저 처리한다. 웹 검색으로 식 R1, R2를 대조하고, 다르면 문서와 기준 계산값부터 고친다.

## 작업 순서

각 작업은 구현, 테스트, 커밋을 한 묶음으로 한다.

### T1. 설정과 단위

- `units.py`: 환산 상수와 함수(MPa↔Pa, kN↔N, rpm↔rev/s, bar↔Pa, m/min↔m/s, 식 R1용 야드파운드 환산).
- `config.py`: `docs/v0/ARCHITECTURE.md` §5의 스키마를 pydantic v2 모델로 정의. `rigs[].kind` 판별 유니온. YAML 로더 `load_scenario(path)`.
- 계수 기본값은 `docs/v0/PHYSICS.md`와 같게 둔다.
- 테스트: 두 예시 시나리오가 검증을 통과한다. 음수 강도, 모르는 `kind`, 기준점에서 두께 합이 영역 높이를 넘는 층은 오류가 난다.

### T2. 암반 모형

- `geology/fields.py`: 가우시안 무작위장(2D, 3D), 층 경계면(식 G1).
- `geology/build.py`: 설정 → `RockGrid` (식 G2 포함).
- `geology/features.py`: 파쇄대와 공동.
- `geology/grid.py`: `RockGrid.sample`, `RockGrid.section`.
- 테스트
  - 같은 시드는 같은 격자를 만든다.
  - 단위별 강도의 표본 평균이 설정 평균의 ±10% 안에 든다(충분히 큰 격자).
  - 무작위장의 분산이 1에 가깝고, 상관거리를 키우면 인접 셀 상관이 커진다.
  - 경사 0°이면 층 경계가 수평이고, 경사 방향으로 갈수록 경계 고도가 낮아진다.
  - 공동과 파쇄대가 지정한 위치의 셀에만 적용된다.

### T3. 천공 모형

- `rigs/base.py`: `Rig` 프로토콜, `RigState`.
- `rigs/rotary.py`: 식 R1~R4.
- `rigs/percussive.py`: 식 P1~P5. `hammer: top | dth`.
- `response`는 순수 함수. 상태와 난수를 쓰지 않는다.
- 테스트
  - `docs/v0/PHYSICS.md` §3.5, §4.6의 기준 계산값을 상대오차 1% 안에서 재현한다.
  - 조작 변수가 같으면 강도가 클수록 천공속도가 단조 감소한다(두 방식 모두).
  - 회전식: 추력과 회전수를 올리면 천공속도가 오른다. 강도가 낮을수록 토크가 크다.
  - 타격식: 타격압을 올리면 천공속도가 오른다. 피드압이 최적에서 벗어나면 천공속도가 떨어진다. 탑해머는 심도가 깊어지면 로드 이음마다 천공속도가 떨어지고, DTH는 그렇지 않다.

### T4. 공 배치

- `drilling/pattern.py`
  - `bench_grid`: 저항선, 공간격, 열·행 수, 엇갈림 여부, 공 길이, 경사.
  - `face_parallel`: 막장 사각형 안의 평행 수평공(가로·세로 개수, 공 길이, 방위).
  - 장비 배정: `round_robin`, `by_row`, `by_block`.
- 테스트: 공 수, 간격, 방향 벡터의 크기 1, 모든 공이 영역 안에 있는지.

### T5. 한 공 시뮬레이션과 효과

- `drilling/controls.py`: 식 E2, 공구부 증가 구간.
- `drilling/effects.py`: §5.1~§5.6. 적용 순서는 `docs/v0/PHYSICS.md` §5 끝의 순서를 따른다.
- `drilling/logging.py`: 간격 평균과 시각.
- `drilling/simulate.py`: `simulate_hole`, `run_scenario`.
- 효과는 시나리오의 `effects`에서 하나씩 끌 수 있어야 한다.
- 테스트
  - 효과를 모두 끄면 로그가 `Rig.response`의 결과와 같다.
  - 층 경계를 지나는 공에서 경계 전후 천공속도 평균이 강도 순서와 반대로 바뀐다.
  - 마모: 같은 암반에서 비트 누적 천공 길이가 늘수록 천공속도가 떨어지고, 비트 교체 뒤 회복된다.
  - 공동 구간에서 천공속도가 최대 이송 속도가 되고 추력(피드압)이 떨어진다.
  - 토크 상한을 낮추면 토크가 상한을 넘지 않는다.
  - 시각이 단조 증가한다.
  - 같은 시드는 같은 결과를 낸다. 시드가 다르면 결과가 다르다.

### T6. 출력과 그림

- `io/export.py`: `docs/v0/ARCHITECTURE.md` §6의 파일을 모두 만든다. CSV의 부동소수는 유효숫자 6자리.
- `io/plots.py`
  - 단면도: 공 열을 지나는 수직 단면의 강도 분포 위에 공 위치 표시.
  - 공별 로그: 심도를 세로축으로 한 채널별 트랙과 정답 강도 트랙.
  - 평면도: 공별 평균 천공속도.
- 테스트: `mwd.csv`와 `truth.csv`의 행 수와 `record_id`가 일치한다. 열 이름이 문서와 같다. 그림 파일이 만들어진다(내용 검사는 하지 않는다).

### T7. CLI

- `cli.py`(typer): `run`, `validate`, `presets`. `pyproject.toml`의 `mwd-sim` 진입점은 이미 등록되어 있다.
- 테스트: `typer.testing.CliRunner`로 두 예시 시나리오를 임시 디렉터리에 실행한다.

### T8. 마무리

- 두 시나리오를 실행해 `plots/`의 그림을 직접 열어 보고 이상한 곳이 없는지 확인한다(층 경계에서 로그가 바뀌는지, 단위와 축 이름이 맞는지).
- `README.md`의 상태 표와 실행 예, `docs/ROADMAP.md`의 Phase 1 상태를 갱신한다.
- 구현하면서 바꾼 식이나 기본값이 있으면 `docs/v0/PHYSICS.md`에 반영한다.
- GitHub Actions 워크플로(`pytest`, `ruff`)를 추가한다.
- `main`으로 PR을 연다. PR 본문에 두 시나리오의 대표 그림과 요약 통계(채널별 평균·범위)를 넣는다.

## 완료 기준

- [x] `mwd-sim run scenarios/bench_rotary.yaml --out out/bench_rotary` 성공
- [x] `mwd-sim run scenarios/drift_percussive.yaml --out out/drift_percussive` 성공
- [x] 같은 시드로 두 번 실행한 `mwd.csv`가 바이트 단위로 같다
- [x] 기준 계산값 테스트 통과
- [x] `pytest`, `ruff check .`, `ruff format --check .` 통과
- [x] 벤치 시나리오(공 96개, 기록 1만 4천4백 건) 실행이 일반 노트북에서 10초 안에 끝난다 (그림 포함 약 3초)
- [x] README와 ROADMAP 갱신

구현하면서 정한 세부 사항은 `docs/v0/PHYSICS.md`의 해당 절과 `docs/v0/ARCHITECTURE.md` §4~§7에 적었다.
"시작 전" 4번의 문헌 대조는 2차 문헌까지만 했고, 원문 대조는 `docs/v0/PHYSICS.md` §8에 남은 일로 적었다.

## 이번 단계에서 하지 않는 것

- 웹 화면과 API (Phase 2)
- 공 평균 기록, 공당 N점 기록 같은 로깅 방식 (Phase 3)
- 부채꼴 장공 배치
- 천공 로그에서 암반 물성을 추정하는 코드(이 저장소의 범위 밖)

## 판단이 필요한 경우

- 문서에 없는 세부 사항은 가장 단순한 쪽으로 정하고, 정한 내용을 해당 문서에 한 줄로 적는다.
- 식을 바꾸면 결과가 눈에 띄게 달라지는 결정(예: 문헌과 식 형태가 다름)은 구현 전에 사용자에게 묻는다.
