# Phase 3 작업 지시서 — 시간 영역 엔진

Claude Code에서 "docs/PHASE3.md를 읽고 Phase 3을 구현해 줘"라고 요청하면 이 문서대로 진행한다.

## 목표

준정적 엔진(L0) 옆에 시간 영역 엔진(L1)을 올린다.
L1은 L0와 같은 암반장, 장비 설정판, `kit_v1` 모형, 계약 기록기를 쓴다. 상태기계와 제어, 구동 한계, 접촉 소실, 공압과 암분, 센서와 로거를 시간 축에서 계산해 시간 로그(`sample`)와 깊이 로그(`interval`)를 낸다.
L0가 내는 결과는 바꾸지 않는다. 화면과 API는 Phase 4에서 만든다.

## 출발점

Phase 2가 끝난 `main`(2026-12-21 기준)의 상태다.

| 항목 | 지금 있는 것 | 이번 단계에서 할 일 |
|---|---|---|
| 엔진 | `engine/quasi_static.py` 하나(1,002줄). 실행 전체를 도는 코드(난수 흐름, 비트 교체, 공·설정판 표, 품질 비트)도 이 파일에 있다 | 엔진과 무관한 부분을 떼어 내고 `engine/time_domain.py`를 더한다 |
| 스키마 | `engine.kind: time_domain`을 오류로 막는다. `control.mode`는 `const_feed_force`뿐이다 | 시간 영역 설정을 더한다(아래 설계 6) |
| 계약 | `sample`, `sample_truth`, `joints`는 문서에만 있고 `contract/tables.py`에 없다. `t_valid_s`는 예시에서 비어 있다(`log_mode: depth`) | 표를 더하고 시간 로그에서 깊이 로그를 만든다 |
| 센서 | 구간 값에 이득, 잡음, 탈락, 이상값을 적용한다. 분해능은 설정판에 있으나 쓰지 않는다 | 지연, 포화, 양자화, 고장 주입을 표본 단위로 넣는다 |
| 역학 | 식 A1~A4, W1~W5, C4~C6(심도 적분), 토크 한계(축력을 낮추는 방식) | 식 A5~A6, H1~H7, D1~D9, C1~C3, C7~C8 |
| 지질 | 격자, 층, 강도장, 파쇄대(관입 증가 계수), 공동(부하 계수) | 유한 절리면, 얇은 층, 개구를 해석적으로 넣고 접촉 소실로 다룬다 |
| 가상 실험 | T01, T02, T03, T05, T09 (준정적) | T02, T03, T09(시간), T04, T06, T07, T08, T10, T11 |
| 테스트 | 377개, 약 50초. 예시 두 개는 각각 1.2초, 0.8초에 실행되고 `mwd-sim check` 오류 0 | 기존 테스트는 그대로 통과해야 한다 |

## 시작 전

1. [ARCHITECTURE.md](ARCHITECTURE.md), [PHYSICS.md](PHYSICS.md), [DATA_CONTRACT.md](DATA_CONTRACT.md), [SCENARIOS.md](SCENARIOS.md)를 끝까지 읽는다. 시간 영역에서 쓰는 식은 PHYSICS §2(A5, A6), §3(H1~H7), §5(D1~D9), §6(C1~C8), §10(G3~G5), §11(K1, L1, L2), §12(T2)다.
2. `main`에서 `git switch -c phase3`로 브랜치를 만든다. 세션에 브랜치가 지정되어 있으면 그 브랜치를 쓴다.
3. `pip install -e ".[dev]"` 후 `pytest`가 통과하는지 확인한다.
4. 고치기 전에 예시 두 개(`scenarios/*.yaml`)와 가상 실험 다섯 개(`scenarios/experiments/*.yaml`)를 저장소 밖의 임시 디렉터리에 `--no-plots`로 실행해 둔다. 작업 1의 비교 기준이다.

## 지켜야 할 것

- L0의 출력은 바뀌지 않는다. 기존 테스트는 import 경로만 고칠 수 있고, 기대값은 고치지 않는다.
- 한 걸음을 계산하는 함수는 부동소수와 미리 만든 배열만 받고 부동소수만 돌려준다. 시간 반복문 안에서 numpy 연산, pandas, 객체 생성을 하지 않는다. 암반과 명령은 공을 시작하기 전에 배열로 만들어 두고 반복문에서는 색인으로 읽는다.
- 제어기와 로거는 센서 사슬의 출력만 읽는다. 실제 축력, 실제 공저, 암반 물성을 읽지 않는다.
- 난수는 표본마다(시간 로그의 한 행마다) 뽑는다. 내부 계산 간격을 바꿔도 난수의 수와 순서가 같아야 한다.
- 제어 이득, 임계값, 지속 시간은 모의시험용 일반형 계수다. 특정 기종의 제어 알고리즘이나 보호 설정값으로 적지 않는다. 기본값은 `equipment/assumed_defaults.yaml`에 가정값으로 두고 `truth/rig_truth.yaml`에 기록한다.
- 제원표에 없는 값은 모두 `assumed: true`다. `data/*.csv`에는 넣지 않는다.
- 암반 물성을 추정·분류·보정하는 코드는 넣지 않는다(`CLAUDE.md`의 범위 규칙).
- 시간 영역 테스트는 짧은 공(수 m)으로 만든다. `pytest` 전체가 3분 안에 끝나게 한다.

## 미리 정한 설계

구현하면서 바꿔야 하면 바꾸고, 이 절과 해당 문서를 같은 커밋에서 고친다.

### 1. 범위

- L1은 `kit_v1`만 지원한다. `simple_v0`와 `engine.kind: time_domain`을 함께 주면 구성 오류다.
- 시간 영역에서만 뜻이 있는 설정(제어 모드, 운전 스크립트, 계측 고장 주입 등)을 `quasi_static`과 함께 주면 구성 오류다.
- 궤적 편차와 부채꼴 장공(작업 11)만 두 엔진이 함께 쓴다.

### 2. 구성

```
engine/run.py          실행 전체: 난수 흐름, 설정판별 공 순서, 비트 교체, 표 모으기 (L0, L1 공용)
engine/quasi_static.py 공 하나의 준정적 계산 (지금 코드에서 공용 부분을 뺀 것)
engine/time_domain.py  HolePlan(공을 시작하기 전에 만드는 배열), HoleRun(공 하나의 시간 실행)
engine/step.py         한 걸음 계산. 부동소수만 쓰는 순수 함수
interaction/kernel.py  식 M1~M3의 부동소수 판. 배열 모형과 같은 값을 내는지 시험한다
mechanics/             axial.py(A5, A6), rotation.py(H1~H7), pneumatics.py(D1~D9), cuttings.py(C1~C8)
control/               pi.py(K1), modes.py(제어 모드), state_machine.py(상태와 전이)
measurement/           sensors.py(센서 사슬), logger.py(시간 표본, 시간→깊이)
geology/joints.py      유한 절리면과 얇은 층의 교차(G3, G4)
```

- `HoleRun`은 `advance(until_t_s)`를 되풀이해 부르는 객체로 둔다. 일괄 실행은 공이 끝날 때까지 부르고, Phase 4의 수동 조작은 같은 객체에 조작 명령을 넣는다. 운전 스크립트(설계 6의 `operation.actions`)와 수동 조작이 같은 명령 입력을 쓴다.
- `HoleRun`은 표본 하나와 깊이 구간 하나가 닫힐 때마다 부르는 콜백(`on_sample`, `on_interval`)을 받는다.
- `HolePlan`은 L0와 같은 방법으로 공 축을 `engine.dz_m` 간격으로 표본해 암반 계수 배열을 만든다(`geology/grid.py`, `interaction/rock_map.py`의 배열 코드를 그대로 쓴다). 반복문은 공저 심도의 색인으로 읽는다. 절리면, 얇은 층, 공동은 공 축 위의 구간 목록으로 미리 풀어 둔다.
- 운전 변동(`effects.control_variation`)은 L0와 같은 함수로 심도에 대한 명령 배열을 만들고 공저 심도로 읽는다. 같은 시드에서 L0와 L1의 설정값 경로가 같다.

### 3. 상태와 한 걸음의 순서

상태 변수: 비트 위치 `x`, 비트 속도 `v`, 공저 `h`, 헤드 회전 속도 `ω`, 구동 출력(피드 공급압, 타격압 또는 공급 공압), 잔류 암분 `M_cut`, 마모도 `w`, 제어기 적분값, 운전 상태, 로드 수, 통과 번호.

한 걸음([ARCHITECTURE.md](ARCHITECTURE.md) §5의 순서를 구체화한 것):

1. 제어 주기이면 지연된 센서 값으로 상태기계와 제어기를 갱신한다(식 K1).
2. 구동 출력을 명령 쪽으로 1차 지연시킨다(식 H6). 공압 운전점과 귀환 유속을 구한다(식 D1~D9).
3. 공저 심도에서 암반 계수와 지질 구간을 읽는다. 공저가 개구나 공동의 들머리에 닿으면 공저를 그 구간의 끝으로 옮긴다.
4. 타격 전달과 접촉 효율을 구한다(식 W2, W3, D8).
5. 접촉력과 공저 전진을 함께 푼다(식 A6). 간극이 있으면 접촉력은 0이고 비트는 이송 속도 상한 안에서 자유 전진한다.
6. 요구 토크로 회전 속도를 갱신한다(식 H7).
7. 암분과 마모를 전진시킨다(식 C1~C8).
8. 정답 자료에 쓸 값을 적산한다. 센서 사슬을 한 걸음 전진시킨다.
9. 표본 주기가 차면 표본을 쓰고, 깊이 구간이 닫히면 구간을 쓴다(식 L1, L2).

- 접근(`APPROACH`), 후진, 재진입 중의 이동은 정한 속도로 움직이는 운동으로 둔다. 힘의 수지는 접촉한 뒤부터 푼다.
- 로드 연결, 세척만 하는 구간, 정지에서는 공저를 그대로 두고 시간만 보낸다.
- 이 순서는 저장소 밖의 시험 구현(회전식 식 M1, 탑해머 식 M2, 설계 7의 시작값)으로 미리 확인했다.
  - 균질 암반의 정상상태 축력은 식 A4와 같고, 천공속도는 실제 회전수에서의 `kit_v1` 닫힌 값과 같았다.
  - 계산 간격을 0.005초에서 0.0025초로 줄였을 때 공 전체의 시간과 비트 에너지 차이는 0.01% 아래였다.
  - 접촉 강성을 100, 1,000 kN/mm로 키워도 진동하지 않았다.
  - 0.30 m 개구를 이송 속도 상한으로 건넜고, 재접촉 뒤의 최대 축력은 정상값보다 약 6% 컸다.
  - 센서와 로거 없이 걸음당 13~41 μs였다(20 m 회전식 공 약 36만 걸음에 4.5초).

### 4. 로거

- 측정 쪽: 센서 사슬의 출력을 표본 주기(`time_rate_hz`)로 평균해 `sample`을 쓴다. 깊이 로그는 그 표본에서 만든다. 구간 경계는 로거의 `bottom_m`이다([PHYSICS.md](PHYSICS.md) §11.4, [DATA_CONTRACT.md](DATA_CONTRACT.md) §3.7).
- 정답 쪽: 같은 구간에 내부 계산 값을 적산한다. `interval`과 `interval_truth`의 키는 1:1이다.
- 로거는 개구를 건너는 자유 전진을 굴진과 구분하지 못한다. 측정 쪽의 `new_length_m`에는 그 길이가 들어가고, 실제로 암반을 깬 길이는 정답 쪽의 `rock_length_m`에 둔다.
- `log_mode: depth`인 설정판은 `sample`을 쓰지 않고 `t_valid_s`, `t_total_s`를 비운다. 계산은 같다.

### 5. 계약에 더하는 것

열의 정의는 [DATA_CONTRACT.md](DATA_CONTRACT.md) §3.5, §3.7, §4에 적어 두었다. 계약 판은 1판 그대로다. 더하는 열은 모두 선택 열이고 L0는 쓰지 않는다.

| 표 | 더하는 것 |
|---|---|
| `log/sample.csv` | 표 전체. 키 `(hole_id, pass_id, t_s, seq)` |
| `log/interval.csv` | `t_total_s`, `work_lost_J` |
| `truth/sample_truth.csv` | 표 전체 |
| `truth/interval_truth.csv` | `rock_length_m`, `dp_hammer_Pa`, `u_return_m_s` |
| `truth/joints.csv` | 표 전체 |
| `truth/survey_truth.csv` | 실제 궤적(작업 11) |
| `manifest.json` | `engine`(엔진 종류) |

### 6. 시나리오 스키마에 더하는 것

`schema_version`은 2 그대로다. 더하는 필드는 모두 기본값이 있어서 지금의 시나리오 파일은 그대로 읽힌다. 단위는 지금 스키마와 같이 현장 단위(bar, kN, mm, m/min)를 쓴다.

| 위치 | 필드 | 내용 | 작업 |
|---|---|---|---|
| `engine` | `kind: time_domain`, `dt_s`(0.005), `control_dt_s`(0.02), `max_hole_time_s` | 계산 간격. `control_dt_s`는 `dt_s`의 배수. 시간 상한을 넘으면 `end_reason: stopped` | 1 |
| `logging` | `time_rate_hz`(10) | 시간 로그의 기록 빈도 | 2 |
| `equipment[].logger` | `time_rate_hz` | 설정판별 값. 없으면 위 값 | 2 |
| `equipment[].assumed`, `.actual` | `feed.moving_mass_kg`, `feed.tau_s`, `feed.approach_speed_m_per_min`, `feed.retract_speed_m_per_min`, `contact.stiffness_kn_per_mm`, `contact.damping_ratio` | 식 A6, H6 | 3 |
| | `rotation.inertia_kgm2`, `rotation.eff_vol`, `rotation.idle_torque_nm`, `rotation.damping_nms`, `string.wall_torque_nm_per_m` | 식 H7 | 4 |
| `equipment[].sensors` | `installed`(채널 목록), `offset`, `tau_s`, `delay_s`, `noise_cv`, `range`(채널 이름별) | 설치한 채널과 센서 사슬. 사슬의 값은 실제값이고 정답 자료에만 쓴다. `range`는 센서 범위를 바꾸는 값으로 설정판 문서(`log/`)에 적는다(포화 시험용으로 더했다) | 5 |
| `equipment[].control` | `mode`: `const_feed_force`, `const_rop`, `const_rpm`, `rot_pressure_feed` | 제어 모드 | 6 |
| | `rop_m_per_min`, `rot_pressure_bar`, `tuning` | 정관입률 목표, 회전압 연동의 기준 압력, 이득과 임계값 | 6 |
| `equipment[].limits` | `percussion_pressure_max_bar` | 타격압 상한(현장 한계). 정관입률 고리의 출력 상한이 된다. 두 엔진이 함께 쓴다(T03_control의 여유 조건용으로 더했다) | 6 |
| `equipment[].assumed`, `.actual` | `air.*`, `water.*` | 관로 손실, 누설, 노즐 계수, 수세 유량과 유로 저항 | 7 |
| | `cuttings.tau_clear_s`, `cuttings.m_ref_kg`, `cuttings.capacity_kg_per_s`, `cuttings.torque_debris_nm` | 식 C1~C8 | 8 |
| `geology.units.<이름>` | `density_kg_m3`(2700) | 암분 질량 | 8 |
| `effects` | `cuttings: {enabled}` | 끄면 `η_clear = 1` | 8 |
| `geology.features[]` | `type: joint`(`center_m`, `strike_deg`, `dip_deg`, `radius_m`, `aperture_m`, `filling`, `strength_factor`), `type: thin_layer`(`point_m`, `strike_deg`, `dip_deg`, `thickness_m`, `unit`) | 해석적으로 넣는 면 | 9 |
| `operation.actions[]` | `type: flush_only`, `stop`, `reenter`, `abort`와 `hole_id` 또는 `config_id`, `at_md_m`, `duration_s`, `reason` | 운전 스크립트 | 8, 10 |
| `effects.injections[]` | `type: supply_drop`, `water_head`, `clearing_capacity`, `sensor_frozen`, `depth_jump` | 원인을 하나씩 넣는 주입 | 7~10 |
| `effects` | `deviation: {enabled, ...}` | 궤적 편차 | 11 |
| `pattern` | `type: fan` | 부채꼴 장공 | 11 |
| `survey` | `measured: {enabled, station_m, sigma_deg}` | 실측 측점 | 11 |

### 7. 가정값의 시작값

`equipment/assumed_defaults.yaml`에 방식별로 더한다. 모의시험을 위한 값이고 어떤 장비의 값도 아니다. 예시 시나리오가 그럴듯하게 움직이도록 조정하고, 바꾼 값을 이 표에 적는다.

| 값 | TH | DTH | ROTARY | 근거 |
|---|---|---|---|---|
| `feed.moving_mass_kg` | 250 | 1500 | 4000 | 캐리지와 헤드를 포함한 이동 질량의 자릿수 |
| `contact.stiffness_kn_per_mm` | 10 | 30 | 50 | 보통 축력에서 정적 변위 1~3 mm |
| `contact.damping_ratio` | 1.0 | 1.0 | 1.0 | 임계 감쇠 |
| `feed.tau_s` | 0.1 | 0.15 | 0.15 | 식 H6 |
| `feed.approach_speed_m_per_min` | 3 | 2 | 2 | 이송 속도 상한보다 작게 |
| `feed.retract_speed_m_per_min` | 6 | 5 | 5 | 이송 속도 상한과 같게 |
| `rotation.inertia_kgm2` | 0.5 | 20 | 40 | |
| `rotation.eff_vol` | 0.95 | 0.95 | 0.95 | 식 H7 |
| `rotation.idle_torque_nm` | 10 | 100 | 200 | |
| `rotation.damping_nms` | 0 | 0 | 0 | |
| `string.wall_torque_nm_per_m` | 1 | 5 | 10 | |
| `air.compressor_flow_m3_per_min` | — | 25 | 40 | 프로파일에 압축기 유량이 있으면 그 값을 쓴다 |
| `air.line_loss_bar`, `air.leak_m3_per_min`, `air.bypass_m3_per_min` | — | 0 | 0 | 기본은 손실 없음(L0와 같은 타격). 우회량은 DTH만 |
| `air.hammer_flow_m3_per_min` | — | 15 | — | 소비량 표가 없는 해머의 정격 압력에서의 소비량 |
| `air.nozzle_loss_bar` | — | — | 2 | 압축기 유량에서의 비트 노즐 손실(식 D9) |
| `water.flow_l_per_min`, `water.pressure_bar` | 60, 10 | — | — | 수세 설정 유량과 그 유량에서의 압력 |
| `cuttings.tau_clear_s` | 1 | 2 | 2 | |
| `cuttings.m_ref_kg` | 2 | 30 | 50 | 정상상태 잔류량에서 `η_clear`가 0.9 이상 |
| `cuttings.capacity_kg_per_s` | 1 | 3 | 5 | 정상 굴진의 암분 생성량보다 크게 |
| `cuttings.torque_debris_nm` | 20 | 200 | 500 | 잔류 암분이 `m_ref_kg`일 때의 추가 토크(식 C8) |
| 센서 `tau_s` | 0.05 | 0.05 | 0.05 | 압력과 회전수 채널. 깊이 채널은 0 |

제어 이득과 상태 전이의 임계값은 가상 실험이 통과하도록 정해 같은 파일의 `control` 절에 둔다.

## 진행 상황

작업 하나를 커밋할 때마다 표시한다. 작업 번호(작업 1~12)는 가상 실험 번호(T01~T12)와 다른 것이다. 세션이 끊기거나 대화가 요약되면 이 목록과 `git log`로 이어 갈 곳을 찾는다.

- [x] 작업 1: 실행 뼈대 분리와 엔진 설정
- [x] 작업 2: 시간 로그 계약과 시간→깊이 로거
- [x] 작업 3: 축 방향 접촉과 굴진
- [x] 작업 4: 회전 구동과 구동 한계
- [x] 작업 5: 센서 사슬과 표본
- [x] 작업 6: 제어 모드와 상태기계 (끝나면 초안 PR)
- [x] 작업 7: 공압과 세척 유량
- [x] 작업 8: 암분, 배출, 마모
- [x] 작업 9: 유한 절리면, 얇은 층, 개구
- [x] 작업 10: 재진입, 정지, 계측 고장
- [x] 작업 11: 궤적 편차와 부채꼴 장공
- [x] 작업 12: 예시, 그림, 문서, 성능

## 작업 순서

각 작업은 구현, 테스트, 커밋을 한 묶음으로 한다. 작업마다 `pytest`와 `ruff check .`, `ruff format --check .`를 통과시킨다.

### 작업 1. 실행 뼈대 분리와 엔진 설정

- `engine/run.py`로 옮긴다: 난수 흐름(`_rng`, `HoleRngs`), `ConfigState`, `HoleOutput`, `RunResult`, `run_scenario`, 비트 교체(`_finish_run`, `_replace_bit`), 표 만들기(`_hole_table`, `rig_config_table`), `apply_quality`.
- `run_scenario`는 `cfg.engine.kind`로 공 하나를 계산하는 함수를 고른다. `from mwd_sim.engine import run_scenario`를 공개 진입점으로 두고, `mwd_sim.engine.quasi_static.run_scenario`도 계속 쓸 수 있게 둔다.
- `EngineConfig`: `time_domain`을 받고 `dt_s`, `control_dt_s`, `max_hole_time_s`를 더한다. 설계 1의 구성 오류를 검사한다. `time_domain`은 작업 3까지 "아직 구현하지 않음" 오류를 낸다.
- `manifest.json`에 `engine`을 적는다.
- 테스트
  - 시작 전에 만들어 둔 출력과 리팩터링 뒤의 출력에서 `log/`, `truth/`의 모든 CSV가 바이트 단위로 같다. 직접 비교하고 결과를 커밋 메시지에 적는다.
  - 기존 테스트 377개가 기대값을 고치지 않고 통과한다.
  - `simple_v0`와 `time_domain`을 함께 주면 어느 필드가 틀렸는지 알려 주는 오류가 난다.

### 작업 2. 시간 로그 계약과 시간→깊이 로거

- `contract/tables.py`: `SAMPLE`, `SAMPLE_TRUTH`, `JOINTS` 스키마, `interval`과 `interval_truth`의 선택 열, 공유 열에 `t_s`와 `seq`([DATA_CONTRACT.md](DATA_CONTRACT.md) §3.5, §3.7, §4).
- `measurement/logger.py`: 시간 표본을 깊이 구간으로 모으는 집계기(식 L1).
  - 구간 `[a, b)`의 경계를 가로지르는 표본은 선형 이동을 가정해 나눈다.
  - 일은 표본마다 더한다. 전진 속도는 신규 길이 / 유효 시간이다. 채널 평균은 신규 길이로 가중한다.
  - 신규 굴진이 없는 시간은 `t_total_s`에만 더하고, 그동안의 일은 `work_lost_J`에 더한다.
  - 상태 변화나 결측을 가로질러 보간하지 않는다.
  - 통과 번호가 바뀌면 새 행으로 쓴다.
- `contract/writer.py`, `reader.py`: `sample`, `sample_truth`, `joints`를 쓰고 읽는다. `t_s`는 소수 셋째 자리까지 쓴다. 유효숫자 6자리로는 경과 시간이 10만 초를 넘을 때 0.1초 간격이 사라진다.
- `contract/check.py`: `sample`이 있으면 `t_s`의 단조성(시계 리셋), `seq`의 누락과 중복, `bottom_m`의 감소를 오류로 보고한다. `md_m`의 점프는 경고로 보고하고 품질 비트 2를 판정한다. 로거가 점프를 떼어 내므로 `interval`은 이어져 있어야 한다.
- 테스트
  - [PHYSICS.md](PHYSICS.md) §13의 L1 값: 5 cm를 1초, 다음 5 cm를 4초에 지나면 0.02 m/s. 정지 5초를 넣으면 두 구간을 합친 `new_length_m / t_total_s`가 0.01 m/s이고 `t_valid_s`는 그대로다.
  - 구간 경계를 가로지르는 표본 하나가 두 구간에 길이 비율대로 나뉜다. 구간 일의 합은 표본 일의 합과 같다.
  - 손으로 만든 `sample`에 시계 리셋, 순번 누락, 깊이 점프를 넣으면 검사기가 각각 보고한다.

### 작업 3. 축 방향 접촉과 굴진

- `interaction/kernel.py`: 식 M1, M2, M3의 부동소수 함수. `mechanics/impact.py`의 식 W2, W3, W5도 부동소수 판을 둔다.
- `mechanics/axial.py`: 식 A6의 접촉력 풀이(이분법). 이송 속도 상한에 걸렸을 때 실린더 힘을 다시 구하는 함수. 시간 루프는 같은 근을 `engine/step.py`의 할선법(구간을 좁혀 가는 일리노이 방식, 앞 걸음의 근에서 시작)으로 구하고, 이분법 함수는 기준값으로 테스트에 쓴다.
- `engine/time_domain.py`, `engine/step.py`: `HolePlan`, `HoleRun`, 한 걸음. 이 작업에서는 다음까지만 한다.
  - 상태: `APPROACH` → `COLLAR` → `DRILL` → `END`. 공구부 램프는 `effects.collar`를 쓴다.
  - 명령은 설정값 그대로(정피드력), 회전 속도는 명령값 그대로, 센서는 이상적(실제값 그대로)이다.
  - 격자의 공동(`is_void`)은 개구 구간으로 다룬다: 공저가 구간의 끝으로 옮겨지고, 비트는 자유 전진한 뒤 다시 접촉한다. 정답 자료에 `contact_loss`, `contact_regain`을 적는다.
  - 파쇄대의 관입 증가 계수(`effects.fracture`)와 공구 효율 주입(`tool_efficiency`)은 L0와 같은 방식으로 적용한다.
  - 마모는 식 C4~C6을 시간으로 적분한다. 암분은 작업 8까지 `η_clear = 1`이다.
- 작업 2의 로거로 `sample`, `interval`과 정답 표를 낸다. 사건 표에 `collar`, `end`를 적는다.
- 테스트
  - 부동소수 함수와 배열 모형이 무작위 입력 1,000개에서 상대 오차 `1e-12` 안으로 같다.
  - [PHYSICS.md](PHYSICS.md) §13의 A6 값을 패키지 함수로 재현한다.
  - 균질 암반, 효과를 모두 끈 조건에서 회전식, 탑해머, DTH 각각 공구에서 0.5 m 지난 뒤의 구간별 `rop_true_m_s`와 `wob_true_N`이 L0와 0.5% 안에서 같다. 이 작업에서는 회전 속도가 명령값과 같으므로 그대로 비교한다.
  - T01을 시간 영역으로 실행한 축력 차이가 `2·m_eff·g`와 같다.
  - 공동을 지나는 공: 접촉이 끊긴 동안 `wob_true_N`이 0이고, 측정 쪽 천공속도는 이송 속도 상한이며, `rock_length_m`의 합은 공 길이에서 공동 길이를 뺀 값이다. 로거의 심도는 비트 위치이고 비트는 접촉 변형(`F/k`, 수 mm)만큼 공저보다 앞서므로, 이 합은 그만큼 짧다([DATA_CONTRACT.md](DATA_CONTRACT.md) §3.7).
  - 계산 간격을 절반으로 줄여 다시 실행하면 공 전체의 시간과 비트 에너지가 0.5% 안에서 같다.
  - 같은 시드는 바이트 단위로 같은 CSV를 만든다.

### 작업 4. 회전 구동과 구동 한계

- `mechanics/rotation.py`: 식 H1, H2, H5, H6, H7의 부동소수 함수.
- 엔진: 회전 속도를 상태로 두고 요구 토크로 갱신한다. `p_rot_in`은 헤드 토크에서 만든다. 피드 공급압과 타격압은 명령을 1차 지연으로 따라간다. 이송 속도 상한, 가용 토크, 압력 상한이 걸렸는지를 걸음마다 표시한다.
- 환산 채널 `torque_bit_Nm`은 공칭 치수로 구한 헤드 토크에서 공칭 무부하 토크를 뺀 값이다.
- `effects.limits.enabled: false`이면 구동 한계를 두지 않는다.
- 테스트
  - §13의 H5, H7 값을 패키지 함수로 재현한다.
  - 정상상태 회전수가 식 H7의 처짐만큼 명령보다 낮다. 작업 3의 L0 비교는 축력은 그대로, 천공속도는 실제 회전수로 계산한 닫힌 값과 비교하도록 고친다.
  - 요구 토크가 가용 토크보다 큰 암종 단위에 들어가면 회전수가 0으로 떨어지고 굴진이 멈춘다. 그동안 `p_rot_in`은 한계에 해당하는 값이고 회전 일은 늘지 않는다. 공은 `max_hole_time_s`에서 `end_reason: stopped`로 끝난다.
  - 공벽 토크를 준 설정판에서 `torque_bit_Nm`과 `torque_bit_true_Nm`의 차이가 공벽 토크와 같다.

### 작업 5. 센서 사슬과 표본

- `measurement/sensors.py`: 채널별 센서 사슬([PHYSICS.md](PHYSICS.md) §11.4). 이득과 영점, 1차 지연, 순수 지연(고리 버퍼), 표본 주기 평균, 잡음, 탈락과 이상값, 포화, 양자화.
- 깊이 센서와 `bottom_m`의 갱신 규칙, 표본의 `rop_m_s`, 표본별 품질 비트와 구간의 `quality`, `qfrac_<name>`. 이 작업에서는 2, 4, 16을 다루고 32는 작업 6, 8은 작업 10에서 더한다.
- 설정판의 `sensors.installed`에 없는 채널은 열을 두지 않는다. 주지 않으면 그 방식이 만드는 채널을 모두 쓴다.
- `effects.sensor_noise`의 확률은 L1에서 표본 하나에 대한 값이다. 채널별 `sensors.noise_cv`가 있으면 그 값을 쓴다.
- 탈락과 이상값은 정답 자료의 `sensor_fault`에 적는다. 이어진 표본은 사건 하나로 묶는다.
- 테스트
  - 센서 사슬과 로거에 손으로 만든 입력(0.05 m/s 등속, 한 채널이 정한 심도에서 계단으로 변함)을 넣는다. 그 채널에 순수 지연 0.4초를 주면 1 cm 간격의 깊이 로그에서 계단이 2 cm 뒤에 나타난다(§13 L1).
  - 센서 범위를 넘는 값은 범위 끝으로 기록되고 품질 비트 16이 서며, 그 표본의 환산 채널은 비어 있다.
  - 기록된 값이 분해능의 배수다.
  - 잡음을 켠 채 계산 간격을 절반으로 줄여도 표본마다 더해진 잡음 배율이 같다.
  - `exports_state: false`이면 `sample`과 `interval`에 상태 열이 없고 정답 표에는 있다.

### 작업 6. 제어 모드와 상태기계

- `control/pi.py`: 식 K1. 포화, 변화율 제한, 포화 복귀 항, 모드 전환 때의 적분기 초기화.
- `control/modes.py`: 네 모드를 두 제어 고리로 구성한다.

| 모드 | 피드 쪽 | 회전 쪽 |
|---|---|---|
| `const_feed_force` | 공급압 명령 고정 | 유량 명령 고정 |
| `const_rop` | 측정한 천공속도로 PI. 조작량은 회전식은 피드 공급압, 타격식은 타격압 | 유량 명령 고정 |
| `const_rpm` | 공급압 명령 고정 | 측정한 회전수로 PI. 조작량은 유량 명령 |
| `rot_pressure_feed` | 회전압이 기준을 넘는 만큼 피드 공급압을 낮춘다. 올리지는 않는다 | 유량 명령 고정 |

- 천공속도 되먹임에는 `bottom_m`의 증가를 정한 시간 창(시작값 1초)으로 나눈 값을 쓴다. 깊이 센서의 분해능 때문에 표본 하나의 차분은 거칠다.
- `control/state_machine.py`: 상태와 전이. 조건은 모두 센서 값과 제어기 내부 값으로 판정한다.

| 전이 | 조건 |
|---|---|
| `POSITION` → `APPROACH` | 공 시작 |
| `APPROACH` → `COLLAR` | 측정한 피드 압력이 접촉 임계값을 넘음 |
| `COLLAR` → `DRILL` | `bottom_m`이 공구부 길이를 지남 |
| `DRILL` ↔ `LIMIT` | 제어 출력이나 구동 한계가 포화한 채 진입 시간만큼 지속 / 풀린 채 복귀 시간만큼 지속 |
| `DRILL`, `LIMIT` → `ANTI_JAM` | 회전수가 명령의 정한 비율 아래이고 회전압이 높은 채 진입 시간만큼 지속 |
| `ANTI_JAM` → `DRILL` | 피드를 낮추거나 후진해 회전수가 복귀 비율 위에서 안정 시간만큼 지속. 정한 횟수를 넘겨 실패하면 `FAULT` |
| `DRILL` → `ROD_CHANGE` → `DRILL` | `bottom_m`이 다음 연결 깊이에 닿음 / `effects.rod_change.time_s` 뒤 램프를 거쳐 복귀 |
| `DRILL` → `END` | `bottom_m`이 계획 길이에 닿음 |

- 로드 연결에서는 공저를 그대로 두고 로드 수, 로드 길이, 매달린 질량, 이음부 수를 갱신한다. 피드, 회전, 타격을 끈다.
- 제어기가 아는 사건(`collar`, `limit`, `anti_jam`, `rod_change`, `end`, `fault`)을 `event`에 시각과 심도와 함께 적는다. `LIMIT`과 `ANTI_JAM` 구간에는 품질 비트 32를 세운다.
- 가상 실험 (`scenarios/experiments/`, `tests/test_experiments_time.py`)
  - `T02_rod_joints_time.yaml`: 연결마다 정지 시간이 `t_total_s − t_valid_s`와 `event`에 남고 `t_valid_s`에는 들어가지 않는다. 탑해머는 연결 뒤 `e_abs_J`가 이음부 전달률만큼 줄고, DTH는 줄지 않는다. 정답 자료에 지질 사건이 없다.
  - `T03_control.yaml`: 정피드에서는 구간별 `rop_true_m_s`가 기준 파일과 1% 안에서 같다(공구에서 0.5 m까지와, 계수가 바뀌는 경계의 앞뒤 한 구간 제외). 정관입률에서 여유가 충분하면 8~10 m의 천공속도가 목표의 3% 안에 있고 타격압이 오른다. 여유가 부족하면 `LIMIT`이 되고 속도 오차가 남으며 품질 비트 32가 선다.
  - `T09_modes.yaml`: 같은 자리를 제어 모드가 다른 두 설정판이 뚫는다. 정답 암반 물성은 같고 측정값은 다르다.
- 테스트
  - 적분기가 포화에서 쌓이지 않는다. 모드를 바꾸는 순간 출력이 튀지 않는다.
  - 제어기에 실제값이 아니라 지연된 센서 값이 들어간다(센서 지연을 키우면 응답이 달라진다).
  - `const_rpm`에서는 회전수가 명령값으로 돌아오므로, 균질 암반의 정상상태 천공속도가 L0와 0.5% 안에서 같다.
  - 작업 4의 회전 정지 조건에서 `ANTI_JAM`이 개입해 공이 계획 심도까지 간다. `event`에 `anti_jam`이 있다.
- 구현하면서 정한 것([PHYSICS.md](PHYSICS.md) §11.1, [DATA_CONTRACT.md](DATA_CONTRACT.md) §3.6, §3.7)
  - `ANTI_JAM`은 후진하지 않고 피드와 타격을 끈 채 회전만 유지한다. 돌아온 뒤 피드 명령에 배율을 곱하고, 배율은 천천히 1로 돌아온다. 실패는 "전진 없이 되풀이됨"과 "정한 시간 안에 회전이 돌아오지 않음"으로 판정한다.
  - 제어기는 깊이 센서를 제어 주기마다 읽는다. 표본 주기로만 읽으면 공 끝과 연결 깊이를 한 표본만큼 지나친다.
  - 제어 고리는 천공속도 창이 정상 굴진 표본으로 찬 뒤에 닫는다.
  - 공이 표본 중간에 끝나면 그 표본에는 끝나기 전까지의 평균을 쓴다. 정답 쪽 평균은 피드가 구동한 걸음만으로 낸다.
  - 로드 수는 제어기가 세고, 매달린 질량과 전달률은 그 로드 수로 정한다(단일 스트링은 심도로 정한다).
  - 작업 4의 회전 정지 시험은 `jam_enter_s`를 크게 주어 `ANTI_JAM`이 개입하지 않게 하고 그대로 둔다. 그 시험에서 멈춘 구간의 상태는 `LIMIT`이다.
  - `tests/test_experiments.py`의 실험 파일 목록 시험은 시간 영역 실험 파일을 함께 센다.
- 여기까지 끝나면 `main`으로 초안 PR을 열어 CI를 돌리고 다음 작업을 이어 간다.

### 작업 7. 공압과 세척 유량

- `mechanics/pneumatics.py`: 식 D1~D9. 환상부 면적(관 외경이 공경 이상이면 오류), 현지 체적유량, 귀환 유속, DTH 운전점(이분법, 결과에 `ok`, `supply_short`, `out_of_table` 표시), 해머 성능(식 D8), 회전식 노즐 손실과 탑해머 수세(식 D9).
- 압축기 유량과 압력은 프로파일(`equipment.csv`)에서, 해머 소비량은 `dth_air.csv`에서 읽는다. 표에 없는 값은 가정값이다.
- 측정 채널: DTH와 회전식은 `air_p`(절대압), `air_q_ref`. 탑해머는 `water_p`, `water_q`.
- 주입: `supply_drop`(압축기 유량 배율), `water_head`(수두, 식 D2).
- 가상 실험 `T06_air_supply.yaml`: 같은 DTH 공 두 개에 공급 감소와 수두 증가를 따로 준다. 두 경우 모두 `dp_hammer_Pa`와 천공속도가 떨어진다. 정답 자료의 사건은 `supply_drop`과 `backpressure_rise`로 다르다. 공급 감소는 `air_p`에 나타나고 수두 증가는 나타나지 않는다. `air_p`를 설치하지 않은 설정판에서는 두 공의 측정 채널이 같은 모양으로 변한다.
- 테스트: §13의 D5, D7 값. 운전점에서 수요와 공급의 잔차가 허용 오차 안이다. 공급이 모자라면 `supply_short`로 표시되고 입구압이 설정보다 낮다.
- 구현하면서 정한 것([PHYSICS.md](PHYSICS.md) §5)
  - 새 채널 `air_q_ref`, `water_p`, `water_q`의 센서 범위와 분해능은 `assumed_defaults.yaml`의 방식별 `time_domain.sensors`에 둔다. L0가 읽는 맨 위 `sensors`는 그대로다.
  - 주입에 `hole_id`를 둘 수 있다(같은 설정판의 두 공에 원인을 따로 넣기 위해). `supply_drop`, `water_head`는 시간 영역 엔진에서만 쓴다.
  - 환상부 검사(관 외경 < 공경)는 시간 영역 설정판을 해석할 때 한다. L0의 입력 검사는 바꾸지 않는다.
  - T06은 프로파일 `DI650i_T3_MRH6`(압축기 28.3 m³/min)과 해머 `ROK_600A`의 소비량 표를 쓰고, 수두는 공급 감소와 같은 차압 저하를 내는 값으로 맞췄다. 암분 효과가 섞이지 않게 2 m 공으로 짧게 둔다.

### 작업 8. 암분, 배출, 마모

- `mechanics/cuttings.py`: 식 C1~C3, C7, C8. 적분은 [PHYSICS.md](PHYSICS.md) §6의 규칙을 쓴다.
- 암분 생성은 암반 밀도 × 단면적 × 실제로 암반을 깬 속도다. 배출 능력은 작업 7의 귀환 유속으로 정한다.
- `η_clear`와 `T_debris`를 상호작용 모형에 넘긴다. `effects.cuttings.enabled: false`이면 `η_clear = 1`, `T_debris = 0`이다.
- 운전 스크립트 `flush_only`, `stop`: 정한 심도에 닿으면 정한 시간 동안 피드와 타격을 끄고 세척(과 회전)만 유지하거나 모두 멈춘다. `event`에 적는다.
- 주입 `clearing_capacity`(심도 구간의 배출 능력 배율). 정답 자료에 `clearing_loss`를 적는다.
- 가상 실험 `T07_flush_only.yaml`: 배출 능력을 낮춘 구간에서 `m_cut_kg`가 늘고 `eta_clear`와 천공속도가 떨어진다. 이어지는 `FLUSH_ONLY` 동안 `m_cut_kg`가 줄고, 신규 길이는 0이며, `wear_w`는 변하지 않는다. 그 구간의 `t_total_s − t_valid_s`가 세척 시간과 같고 `work_lost_J`가 0보다 크다.
- 테스트: §13의 C2, C3 값. 생성량 − 배출량 − 잔류량의 잔차가 상대 `1e-9` 안이다. 잔류량은 음수가 되지 않는다. 마모도는 줄어들지 않는다.
- 구현하면서 정한 것([PHYSICS.md](PHYSICS.md) §6)
  - 암분은 걸음 함수 안에서 적분한다(상태 `S_M_CUT`). 그 걸음의 `η_clear`와 `T_debris`는 걸음을 시작할 때의 잔류량으로 낸다.
  - 운전 스크립트는 `HoleRun.command(kind, duration_s, reason)`을 부른다. Phase 4의 수동 조작이 같은 입력을 쓴다. 명령은 굴진 상태(`COLLAR`, `DRILL`, `LIMIT`)에서만 받고, 정한 심도는 제어기가 읽는 깊이로 판정한다.
  - `abort`도 이 작업에서 함께 넣었다(작업 10의 시험 대상). `reenter`는 작업 10에서 더한다.
  - `FLUSH_ONLY` 동안 DTH는 공기를 켜 둔다(타격은 비트에 닿지 않는다). `STOP`과 로드 연결에서는 세척이 꺼져 잔류량이 그대로 남는다.
  - `t_total_s − t_valid_s`에는 세척 시간에 더해, 피드가 돌아와 공저가 다시 전진하기까지의 짧은 시간(램프 시간 이내)이 들어간다. 작업 2의 유효 시간 판정을 그대로 쓴 결과다.
  - 주입과 운전 스크립트가 가리키는 `hole_id`가 패턴에 없으면 실행을 시작할 때 오류로 알린다.
  - `effects.cuttings`는 기본으로 켜져 있다. L0는 읽지 않는다. L0와 맞대는 시험과 기준 비교 실험(T02 시간 영역, T03_control, T06)은 끈다. `tests/test_config.py`의 효과 개수 시험은 8에서 9로 고쳤다(스키마에 효과가 하나 늘었다).

### 작업 9. 유한 절리면, 얇은 층, 개구

- `geology/joints.py`: 원판 모양의 유한 면과 공 구간의 교차(식 G3), 겉보기 길이(식 G4). 공이 면과 평행하거나 면 위에 놓이면(`|N·t|`가 문턱값보다 작으면) 교차를 기록하지 않는다.
- `HolePlan`이 공마다 구간 목록을 만든다.
  - 개구가 있고 충전이 없는 절리면: 개구 구간(작업 3의 공동과 같은 처리).
  - 충전된 절리면: 그 구간의 파쇄저항과 압입 임계값에 `strength_factor`를 곱한다.
  - 얇은 층: 그 구간에 지정한 암종 단위의 계수를 쓴다.
- 구간의 위치와 길이는 격자와 무관하게 해석적으로 정한다. `truth/joints.csv`와 `event_truth`의 `joint_cross`에 적는다.
- 가상 실험
  - `T04_open_joint.yaml`: 비스듬한 개구면을 지나는 공과 면의 경계 밖을 지나는 공. 앞의 공은 `contact_loss`에서 `contact_regain`까지의 길이가 `b / |N·t|`와 같고, 그동안 `wob_true_N`이 0이며 회전 부하가 줄고, 재접촉 뒤의 최대 축력이 정상값보다 크다. 뒤의 공에는 사건이 없다. `rock_length_m`의 합은 공 길이에서 겉보기 길이를 뺀 값이다.
  - `T10_thin_layer.yaml`: 얇은 경암층을 2, 5, 10 cm 간격으로 기록하는 세 설정판이 같은 자리를 뚫는다. 잡음을 끄면 층에서의 천공속도 저하 폭이 간격이 클수록 작다. 격자 간격을 절반으로 바꿔도 정답 자료의 층 위치와 겉보기 길이가 같다.
- 테스트: 면에 수직인 공과 60° 기운 공의 겉보기 길이. 면의 반지름 밖을 지나면 교차가 없다. 면과 평행한 공은 교차가 없다.
- 구현하면서 정한 것([PHYSICS.md](PHYSICS.md) §10, [DATA_CONTRACT.md](DATA_CONTRACT.md) §4)
  - `joint`, `thin_layer`는 시간 영역 엔진에서만 쓴다. `quasi_static`과 함께 주면 구성 오류다. 격자에는 넣지 않는다.
  - 충전된 절리면의 `strength_factor`는 회전식과 타격식의 강도 계수 다섯 개에 모두 곱한다.
  - `HolePlan`은 dz 조각 배열을 그대로 두고, 충전 절리면과 얇은 층을 겹침 구간 목록으로 따로 둔다. 조각을 읽을 때 겹침 구간 안이면 계수를 바꾼다.
  - `joint_cross`의 `cause`는 `joint_id`다. 개구가 0인 절리면도 길이 0의 사건으로 적는다.
  - T04의 `rock_length_m` 합은 공 길이에서 겉보기 길이를 뺀 값보다 약 1 mm 짧다. 깊이 센서가 비트 위치를 재므로 공이 끝날 때 실제 공저가 접촉 변위(`F/k`)만큼 덜 가 있기 때문이다(작업 3에서 정한 것).

### 작업 10. 재진입, 정지, 계측 고장

- 운전 스크립트 `reenter`: 정한 심도에서 비트를 공구까지 빼고, 통과 번호를 올려 다시 들어가 계획 길이까지 뚫는다. 이미 뚫은 깊이를 지나는 동안의 상태는 `REENTRY`, 품질 비트는 8이다. `abort`: 정한 심도에서 `reason`(`stopped`, `fault`, `data_loss`)으로 공을 끝낸다.
- 주입 `sensor_frozen`(채널, 시작, 지속 시간), `depth_jump`(시작, 크기, 지속 시간). 정답 자료의 `sensor_fault`에 원인을 적는다.
- 로거의 판정: 잡음이 있는 채널에서 같은 값이 정한 표본 수만큼 이어지면 `event`에 `value_frozen`. 깊이 점프는 `event`에 `depth_jump`와 품질 비트 2.
- 가상 실험
  - `T08_sensor_faults.yaml`: 회전수 고정값 고장, 회전 압력 포화, 깊이 점프를 한 공에 차례로 넣는다. 각각 `value_frozen`, 품질 비트 16, `depth_jump`와 품질 비트 2가 남는다. `bottom_m`은 점프 전후로 이어지고, `se_MPa`는 모든 구간에서 유한하거나 비어 있다.
  - `T11_reentry.yaml`: 계획 길이 2.1 m인 공을 2.0 m에서 빼냈다가 다시 들어가 끝까지 뚫는다. 통과 2의 신규 길이 합은 0.1 m다. 0~2.0 m의 통과 2 행은 신규 길이가 0이고 품질 비트 8이 서며, 그 행들의 일의 합이 재진입에 쓴 에너지다.
- 테스트: `abort`한 공의 `end_reason`이 `planned_depth`가 아니다. `mwd-sim check`가 T08 출력에서 깊이 점프를 찾고 오류로 끝나지 않는다(주입한 결함은 품질 비트로 표시된 것이므로 경고다).
- 구현하면서 정한 것([PHYSICS.md](PHYSICS.md) §11.1, §11.4, [DATA_CONTRACT.md](DATA_CONTRACT.md) §3.6, §3.7)
  - `reenter`: 비트를 빼는 동안의 상태는 `POSITION`(통과 1, `sample`에만 있음)이고, 깊이 센서가 0을 읽으면 통과 번호를 올려 `REENTRY`로 들어간다. `REENTRY`는 접근과 같은 자유 전진이고, 접촉 조건이 맞으면 `DRILL`이 된다. 탑해머는 재전진 중 타격을 끈다. `abort`는 작업 8에서 구현했다.
  - 주입의 시작은 심도(`at_md_m`, 실제 공저), 지속은 시간(`duration_s`)으로 준다. `sensor_frozen`의 `channel`은 그 방식이 만드는 채널이어야 한다.
  - 고정값 판정 계수 `frozen_samples`는 `assumed_defaults.yaml`의 `control` 절에 둔다. 잡음 폭이 분해능보다 큰 값만 세고, 범위 끝에서 잘린 값은 세지 않는다(T08에서 포화한 회전 압력이 고정값으로 잡히지 않게).
  - `value_frozen`의 `result`에 채널 이름을 적는다(`event`에 채널 열이 없다).
  - T08의 회전 압력 포화는 배출 능력을 낮춘 구간(잔류 암분의 토크, 식 C8)과 좁게 잡은 센서 범위(`sensors.range`)로 만든다.
  - T11: 깊이 센서 분해능이 0.1 mm이고 제어기가 제어 주기마다 움직이므로 통과 1은 2.0001 m에서 끝난다. 통과 2의 신규 길이 합은 0.0999 m이고 두 통과의 합이 2.1 m다. 2.0~2.1 m 구간에는 두 통과의 행이 모두 있다.
  - 사건은 시작한 시각의 순서로 적는다(로거가 찾은 사건은 닫힐 때 적히므로 순서를 맞춘다).

### 작업 11. 궤적 편차와 부채꼴 장공

앞의 작업과 독립이다. 두 엔진이 함께 쓴다.

- `trajectory/`: 최소곡률 계산(식 T2), 편차 모형(공구에서의 방향 오차와 심도에 따른 완만한 휨, 운전 시드), 실측 측점(`survey`의 `measured` 판, 측정 오차 `sigma_deg`).
- 암반은 실제 궤적으로 표본한다. 측정 자료의 구간 좌표는 실측이 있으면 실측, 없으면 계획 궤적으로 계산한다. 실제 궤적은 정답 자료(`truth/survey_truth.csv`, 열은 `survey`와 같고 `version`이 없다)에 둔다.
- `drilling/pattern.py`: 부채꼴 장공(`type: fan`). 한 점에서 한 평면 안의 여러 각도로 뻗는 공.
- 테스트: §13의 T2 값(50 m에서 1°는 약 0.87 m). `β → 0`에서 평균 접선 × 거리와 같다. 편차를 켜면 계획 좌표와 실제 좌표가 달라지고, 편차를 꺼 두면 지금과 바이트 단위로 같다. 부채꼴의 공 방향이 한 평면 안에 있다.
- 구현하면서 정한 것([PHYSICS.md](PHYSICS.md) §12, [DATA_CONTRACT.md](DATA_CONTRACT.md) §3.3, §4)
  - `effects.deviation: {enabled, collar_sigma_deg, bend_sigma_deg_per_m, station_m}`. 기본은 꺼짐이다. 휨은 변화율이 일정한 원호다.
  - `survey.measured`는 시나리오 최상위의 `survey` 아래에 둔다. 모든 공을 같은 간격으로 잰다.
  - `Hole`에 실제 궤적(`true_path`)과 측정 자료를 놓는 궤적(`log_path`)을 붙인다. 둘 다 없으면 계획 직선이고 계산은 전과 같다.
  - 실제 궤적의 공저가 암반 격자를 벗어나면 구성 오류다.
  - 축력의 중력 성분은 계획 경사로 계산한다(편차는 1° 안팎이다).
  - 부채꼴의 공은 모두 같은 점(`collar_m`)에서 시작한다. 길이는 `hole_length_m` 하나 또는 공마다의 `lengths_m`로 준다.
  - `effects`의 켜고 끄는 항목이 10개가 되어 `tests/test_config.py`의 항목 수 기대값을 9에서 10으로 고쳤다.

### 작업 12. 예시, 그림, 문서, 성능

- 예시 시나리오 두 개를 더한다.
  - `scenarios/drift_percussive_time.yaml`: 탑해머 붐 하나, 4 m 공 6개, `time+depth`, 층 경계와 파쇄대.
  - `scenarios/bench_rotary_time.yaml`: 회전식 15 m 공 2개(10 m에서 파이프 연결), 공동 하나.
- `io/plots.py`: 시간 축 그림(명령과 실제값, 상태 띠, 사건 표시)을 더한다. 깊이 로그 그림은 지금 것을 쓴다. 두 예시의 그림을 직접 보고 확인한다.
- `mwd-sim check`가 두 예시의 출력에서 오류를 내지 않는다.
- 성능을 재서 PR에 적는다: 4 m 막장공 하나와 20 m 벤치공 하나의 실행 시간, 걸음당 시간.
- 문서
  - [ARCHITECTURE.md](ARCHITECTURE.md): §4, §5, §7, §9(스키마에 더한 필드), §11, §12.
  - [PHYSICS.md](PHYSICS.md): 구현하면서 정한 것과 §14의 가정 목록. [DATA_CONTRACT.md](DATA_CONTRACT.md): 구현한 대로. [EQUIPMENT.md](EQUIPMENT.md): 더한 가정값.
  - [SCENARIOS.md](SCENARIOS.md): §2.2에 이번에 구현한 실험의 파일과 구성.
  - [ROADMAP.md](ROADMAP.md)와 `README.md`의 상태, 실행 예, 출력 파일 표. `CLAUDE.md`의 현재 단계 안내.
- PR 본문에 완료 기준 표, 대표 그림(시간 축과 깊이 축), 성능, 확인이 필요한 점을 적는다.
- 구현하면서 정한 것
  - 막장 예시는 6개 공(가로 3, 세로 2)을 붐 하나가 차례로 뚫는다. 벤치 예시의 공동은 첫 공만 지난다. 두 예시 모두 잡음, 탈락, 이상값을 켠다.
  - 시간 축 그림은 공마다 `plots/time_<hole_id>.png`로 쓴다. 깊이 로그 그림을 그리는 공과 같은 공을 그린다. 위에서부터 사건, 운전 상태의 띠, 깊이(깊이 센서, `bottom_m`, 실제 공저), 채널별 곡선(피드 압력과 회전수는 명령과 함께, 천공속도는 정답과 함께)이다. 채널마다 축을 따로 두고 한 그림에 두 눈금을 겹치지 않는다. 측정 자료만 있어도 그린다.
  - 검사기가 표본의 비트(깊이 오류, 포화)를 구간에 옮길 때 로거와 같은 규칙을 쓴다: 표본은 앞 표본의 `bottom_m`에서 자기 `bottom_m`까지를 맡는다. 전에는 표본의 `bottom_m`이 든 구간 하나만 보아서, 구간 경계에서 끝난 포화 표본이 다음 구간에 걸렸다(막장 예시에서 품질 워드 1행 불일치).
  - 예시가 넷이 되어 `tests/test_cli.py`의 예시 목록 줄 수 기대값을 2에서 4로 고쳤다.
  - 성능(개발 환경, 파이썬 3.13, 그림 없음): 4 m 막장공 하나 0.55초(모사 시간 266초, 5만 3천 걸음, 걸음당 약 10 μs), 20 m 벤치공 하나 4.0초(모사 시간 2,525초, 50만 5천 걸음, 걸음당 약 8 μs). 걸음당 시간에 센서 사슬과 로거가 들어 있다. numba는 넣지 않았다.
  - 전체 `pytest`는 643개, 약 2분이다.

## 완료 기준

- [x] `mwd-sim run`으로 시간 영역 예시 두 개가 실행되고 `mwd-sim check` 오류가 0이다
- [x] L0의 출력이 Phase 2와 바이트 단위로 같다
- [x] 균질 암반에서 암분 효과를 끄면 L1의 정상상태 축력이 L0와 0.5% 안에서 같다. 천공속도는 `const_rpm`에서 L0와, 그 밖의 모드에서는 실제 회전수로 계산한 닫힌 값과 0.5% 안에서 같다
- [x] 가상 실험 T02, T03, T09(시간 영역), T04, T06, T07, T08, T10, T11이 통과한다
- [x] [PHYSICS.md](PHYSICS.md) §13의 A6, H7, C2·C3, D5·D7, L1, T2 값을 패키지 함수로 재현한다
- [x] 에너지: 정답 쪽은 `se_true_MPa` × 단면적 × `rock_length_m`의 합이 굴진 중 비트 일률의 시간 적분과 상대 `1e-6` 안에서 같다. 측정 쪽은 `se_MPa × volume_new_m3`가 구간 일의 합과 같다
- [x] 질량: 암분 생성량 − 배출량 − 잔류량의 잔차가 상대 `1e-9` 안이고 잔류량이 음수가 되지 않는다
- [x] 계산 간격을 절반으로 줄인 실행과 공 전체의 시간, 비트 에너지가 0.5% 안에서 같다(잡음을 끈 조건)
- [x] 같은 시드로 두 번 실행한 `log/`, `truth/`의 CSV가 바이트 단위로 같다
- [x] 4 m 막장공 하나가 실시간보다 빠르고, 20 m 벤치공 하나가 순수 파이썬으로 1분 안에 끝난다
- [x] `pytest`, `ruff check .`, `ruff format --check .` 통과. `pytest` 전체 3분 안
- [x] 문서 갱신(작업 12)

## 이번 단계에서 하지 않는 것

- 웹 화면, API, 수동 조작 화면, 실제 로그 재생, 데이터셋 묶음(가상 실험 T12) — Phase 4
- 확공(`REAM`), 여러 붐이 공급을 나눠 쓰는 경우
- 유압 압축성 모형(`dp/dt`), 타격 하나하나의 파형, 비틀림 진동, 혼상 유동
- `simple_v0`의 시간 영역 실행, L0에 새 물리 추가(작업 11 제외)
- numba 의존성. 순수 파이썬으로 성능 기준을 지키지 못할 때만 선택 사양으로 검토하고 PR에 적는다
- 특정 기종의 제어 알고리즘과 보호 설정값
- 천공 로그에서 암반 물성을 추정하는 코드

## 판단이 필요한 경우

- 문서에 없는 세부 사항은 가장 단순한 쪽으로 정하고, 정한 내용을 해당 문서에 한 줄로 적는다.
- 이 문서가 정한 계약의 열, 식의 형태, 완료 기준의 수치를 바꿔야 하면 사용자에게 묻는다. 물을 수 없는 실행 환경이면 바꾼 이유를 해당 문서에 적고 PR의 "확인이 필요한 점"에 올린다.
- 측정 자료에 넣을지 정답 자료에 넣을지 애매한 값은 정답 자료에 넣는다.
- 가상 실험이 통과하지 않을 때 기준을 느슨하게 고치지 않는다. 모형이나 계수를 고치고, 그래도 안 되면 무엇이 안 되는지 PR에 적는다.
