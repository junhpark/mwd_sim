# 아키텍처 (v0, Phase 1 구현 기준)

> Phase 1에서 구현한 준정적 엔진의 구현 기준 문서다. 전체 설계는 [../ARCHITECTURE.md](../ARCHITECTURE.md)가 기준이다.
> Phase 2에서 이 엔진을 새 패키지 구조와 데이터 계약으로 옮겼다. 이 문서에는 지금도 유효한 것만 남겼다: 스키마 1판(§5), 난수 흐름과 공 배치 규칙(§4), 옛 모듈과 출력이 어디로 갔는지(§3, §6).

## 1. 설계 원칙

- 엔진과 화면을 나눈다. 물리 계산은 파이썬 패키지 `mwd_sim` 한 곳에만 둔다. CLI, 웹 백엔드, 노트북이 모두 같은 함수를 부른다.
- 시나리오 파일 하나가 실행 전체를 정한다. 같은 시나리오와 시드는 같은 결과를 낸다.
- 측정 자료와 정답 자료를 다른 파일로 내보낸다. 로그를 쓰는 쪽이 정답을 실수로 읽지 않게 한다.
- 천공 방식은 공통 인터페이스 뒤에 둔다. 새 방식이나 새 장비를 더할 때 엔진의 나머지를 고치지 않는다.

## 2. 자료 흐름

```
scenario.yaml
   │  (config: 검증)
   ▼
┌──────────┐   ┌──────────┐   ┌─────────────────────────────┐   ┌──────────┐
│ geology  │──▶│ pattern  │──▶│ drilling                    │──▶│ io       │
│ 암반 격자 │   │ 공 배치   │   │ 표본 추출 → 조작 변수 → 천공  │   │ CSV, 그림 │
└──────────┘   └──────────┘   │ 모형 → 효과 → 로깅            │   └──────────┘
                              └─────────────────────────────┘
                                        ▲
                                   rigs (회전식, 타격식)
```

## 3. Phase 1 모듈이 옮겨 간 곳

현재 패키지 구조는 [../ARCHITECTURE.md](../ARCHITECTURE.md) §7에 있다.

| Phase 1 | 지금 |
|---|---|
| `rigs/rotary.py`, `rigs/percussive.py` (식 R1~R4, P1~P5) | `interaction/simple_v0.py` |
| `rigs/base.py` (`Rig`, `RigState`) | `interaction/base.py`(모형 인터페이스), `equipment/rig_config.py`(설정판), 엔진의 `ConfigState` |
| `drilling/controls.py`, `drilling/effects.py` | `engine/controls.py`, `engine/effects.py`. 센서 잡음은 `measurement/sensors.py` |
| `drilling/logging.py` | `measurement/logger.py` |
| `drilling/simulate.py` | `engine/quasi_static.py` |
| `drilling/pattern.py`, `geology/` | 그대로 |
| `io/export.py` | `contract/writer.py`, `contract/tables.py` |
| `io/plots.py` | 그대로(계약 표로 그린다) |

## 4. 계산 순서와 난수

인터페이스는 [../ARCHITECTURE.md](../ARCHITECTURE.md) §8로 바뀌었다. 아래 규칙은 그대로다.

- 천공 모형의 식은 순수 함수로 둔다. 상태(마모, 시각)와 무작위 요소는 엔진 쪽에서 다룬다.
- 공은 장비별 천공 순서대로 차례로 계산한다. 공 하나 안에서는 배열 연산으로 처리한다.
- 난수는 시나리오 시드에서 만든 `numpy.random.SeedSequence`를 지질, 장비별, 공별로 `spawn`해서 쓴다. 공 수나 순서를 바꿔도 지질은 바뀌지 않는다.
  - 흐름은 `spawn_key`로 구분한다: 지질 `(0,)`, 장비 `(1, 장비 순번)`, 공 `(2, 공 순번)`, 운전자 `(3, 운전자 순번)`. 공 하나의 흐름은 조작 변수, 센서, 비트 수명용으로 다시 나눈다.
  - 스키마 2판은 지질, 운전, 센서 시드를 따로 받는다. 1판의 시드 하나는 세 시드에 같은 값을 넣은 것과 같아서 Phase 1과 같은 난수열이 나온다.
  - 공의 난수는 배치 안의 순번에만 달려 있어, 공 수를 줄여도 남은 공의 조작 변수와 잡음은 같다.
- 공 번호 `hole_id`는 배치 순서(행, 열)대로 `H001`부터 매긴다. 각 장비는 자기 공을 배치 순서대로 뚫는다.
- 장비 배정: `round_robin`은 공을 번갈아, `by_row`는 행을 번갈아 배정하고, `by_block`은 열을 장비 수만큼의 연속 구간으로 나눈다.
- `face_parallel` 배치는 막장 사각형의 가장자리를 포함해 공을 고르게 놓는다. 가로축은 굴진 방위에 수직인 수평 방향이며 방위 90°일 때 +y이다.

## 5. 시나리오 스키마

스키마 1판이다. 예시는 `scenarios/v0/`에 있다. 읽을 때 스키마 2판으로 바뀌고(`config.convert_v1`), 장비는 프로파일 없는 설정판과 `simple_v0` 계수가 된다. 경사 `dip_deg`(수평에서 아래로)는 `theta_deg = 90 − dip_deg`로 바뀐다. 최상위 키는 다음과 같다.

| 키 | 내용 |
|---|---|
| `name`, `seed` | 이름과 난수 시드 |
| `geology` | 격자, 암종 단위, 층, 강도 분포, 지질 구조 |
| `rigs` | 장비 목록. `kind`에 따라 필드가 달라진다 |
| `pattern` | 공 배치와 장비 배정 |
| `effects` | 마모, 운전 변동, 잡음 등의 켜고 끄기와 계수 |
| `simulation` | 시뮬레이션 간격 `dz_sim_m` |
| `logging` | 기록 간격 |
| `output` | 그림 생성 여부 등 |

- `rigs[].kind`를 판별자로 쓰는 pydantic 판별 유니온으로 정의한다.
- 생략한 계수는 `docs/v0/PHYSICS.md`의 기본값을 쓴다.
- 스키마에 없는 키는 오류로 처리한다. 전체 필드와 기본값은 `src/mwd_sim/config.py`에 있다. 실행할 때 출력하는 `scenario.yaml`은 2판으로 바꾼 것이다.

`effects`의 키는 다음과 같다. 모두 `enabled`로 끌 수 있고 기본은 켜짐이다.

| 키 | 내용 | 계수(기본값) |
|---|---|---|
| `control_variation` | 운전 변동(식 E2) | `theta_per_m` 1.0, `sigma_frac` 0.05, `operator_cv` 0.03 |
| `collar` | 공구부 | `length_m` 0.5, `start_fraction` 0.5 |
| `fracture` | 파쇄 구간의 천공속도와 잡음 | `pr_gain` 0.5, `noise_gain` 2.0 |
| `void` | 공동 | `load_factor` 0.1 |
| `bit_wear` | 비트 마모(식 E1)와 교체 | `w_max` 0.35, `wear_length_m` 300, `bit_life_m` 1500, `bit_life_spread` 0.2 |
| `limits` | 최대 이송 속도와 토크 상한 | 값은 `rigs[].limits`에 둔다 |
| `rod_change` | 로드 교체 | `n_samples` 3, `time_s` 60 |
| `sensor_noise` | 센서 이득, 잡음, 탈락, 이상값 | `noise_cv` 0.05, `p_dropout` 0.002, `p_spike` 0.001, `spike_min` 10, `spike_max` 100 |

그 밖의 실행 설정은 `simulation.dz_sim_m`(0.02), `logging.interval_m`(생략하면 방식별 기본값), `logging.move_time_s`(60), `output.plots`(true), `output.max_hole_logs`(6)이다.

## 6. 출력과 CLI

Phase 1의 `mwd.csv`, `truth.csv`, `holes.csv`는 데이터 계약 1판의 `log/`와 `truth/` 표로 바뀌었다. 파일과 열의 대응은 [../DATA_CONTRACT.md](../DATA_CONTRACT.md) §8에 있다.
스키마 1판 시나리오도 같은 형식으로 출력한다. 바뀌지 않은 규칙은 다음과 같다.

- CSV의 부동소수는 유효숫자 6자리로 쓴다. 같은 시나리오와 시드로 만든 CSV는 바이트 단위로 같다(`manifest.json`은 생성 시각이 달라진다).
- 행은 장비(시나리오에 적힌 순서), 천공 순서, 심도 순으로 놓는다. 시각은 장비마다 0에서 시작한다.
- `plots/`: `section.png`(가운데 공 열을 지나는 수직 단면), `plan.png`(공별 평균 천공속도), `hole_<hole_id>.png`(배치에서 고르게 고른 공, 최대 `output.max_hole_logs`개).

명령은 [../ARCHITECTURE.md](../ARCHITECTURE.md) §11에 있다.

## 7. 의존성

- 실행: numpy, scipy, pandas, pydantic(v2), pyyaml, typer, matplotlib
- 개발: pytest, ruff
- Phase 2에서 추가: fastapi, uvicorn
