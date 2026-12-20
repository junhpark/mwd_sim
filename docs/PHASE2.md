# Phase 2 작업 지시서 — 기반 정렬

Claude Code에서 "docs/PHASE2.md를 읽고 Phase 2를 구현해 줘"라고 요청하면 이 문서대로 진행한다.

## 목표

Phase 1의 준정적 엔진을 설계 기준안의 규약, 장비 프로파일, 데이터 계약에 맞추고, 기본 상호작용 모형을 `kit_v1`로 바꾼다.
시간 영역 엔진은 만들지 않는다. 이번 단계가 끝나면 Phase 3이 그 위에 엔진을 올린다.

## 시작 전

1. [ARCHITECTURE.md](ARCHITECTURE.md), [PHYSICS.md](PHYSICS.md), [DATA_CONTRACT.md](DATA_CONTRACT.md), [EQUIPMENT.md](EQUIPMENT.md), [SCENARIOS.md](SCENARIOS.md)를 끝까지 읽는다. Phase 1 코드의 기준은 [v0/](v0/)에 있다.
2. `main`에서 `git switch -c phase2`로 브랜치를 만든다.
3. `pip install -e ".[dev]"` 후 `pytest`가 통과하는지 확인한다.
4. 원문 PDF가 `refs/PDF/`에 있으면 대조에 쓴다([SOURCES.md](SOURCES.md)). 없어도 진행할 수 있다. 이번 단계에 필요한 값은 `src/mwd_sim/data/`에 있다.

## 지켜야 할 것

- Phase 1의 테스트는 옮기거나 고치되 버리지 않는다. 스키마 1판 시나리오를 `simple_v0`로 실행한 천공속도는 Phase 1과 같아야 한다.
- 제원표에 없는 값은 설정판에서 `assumed: true`로 표시한다. 프로파일 자료(`data/*.csv`)에 가정값을 넣지 않는다.
- `log/`에는 [DATA_CONTRACT.md](DATA_CONTRACT.md) §1의 원칙에 맞는 열만 쓴다.
- 암반 물성을 추정·분류·보정하는 코드는 넣지 않는다(`CLAUDE.md`의 범위 규칙).

## 작업 순서

각 작업은 구현, 테스트, 커밋을 한 묶음으로 한다.

### T1. 규약과 단위, 시나리오 스키마 2판

- `conventions.py`: 접선 벡터(식 T1), `theta_from_dip`, ENU 이름.
- `units.py`: rpm ↔ rad/s, 게이지압 ↔ 절대압, 1000 lbf ↔ N. 내부 회전 단위를 rad/s로 통일한다.
- `config.py`: 스키마 2판([ARCHITECTURE.md](ARCHITECTURE.md) §9). 최상위 `schema_version`, `seeds`, `equipment`, `engine`, `interaction`, `labels`.
- 1판 파일은 읽을 때 2판으로 바꾼다. `dip_deg`는 `θ = 90° − dip_deg`, `rigs`는 프로파일 없는 설정판과 `interaction.model: simple_v0`로 바꾼다.
- 지질, 운전, 센서 시드를 따로 줄 수 있게 한다. 하나만 주면 Phase 1과 같은 난수 흐름을 쓴다.
- 테스트
  - 접선: `θ = 0` → `(0, 0, −1)`, `θ = 90°, ψ = 90°` → `(1, 0, 0)`, `θ = 180°` → `(0, 0, 1)`.
  - 1판 예시 시나리오 두 개를 바꿔 실행한 구간별 천공속도가 Phase 1 결과와 같다.
  - 지질 시드가 같고 운전 시드가 다르면 암반장은 같고 로그는 다르다.

### T2. 장비 프로파일과 설정판

- `equipment/profiles.py`: `equipment.csv`, `motor_options.csv` → `EquipmentProfile`. 빈칸은 `None`. 키는 `(profile, method)`.
- `equipment/tools.py`: `tools.csv`, `dth_air.csv`. 압력별 소비량은 표 안에서만 보간하고 범위 밖은 값이 없다고 답한다.
- `equipment/rig_config.py`: 시나리오의 `equipment[]` → `RigConfig`. 공칭값과 실제값을 나눠 갖는다.
  - 제원표에 없는 값(피드 면적, 전달비, 모터 배제용적, 로드 질량, 감쇠계수, 센서 범위)의 기본 가정값은 방식별 YAML 한 곳에 두고 모두 `assumed: true`로 표시한다.
- 한계 영역 검사([EQUIPMENT.md](EQUIPMENT.md) §3, §4)
  - 공경이 프로파일 범위와 공구 크기 범위의 교집합 안에 있는지.
  - 설정값이 장비 한계, 공구 권장 영역, 현장 허용 영역의 교집합 안에 있는지. 교집합이 비면 구성 오류.
  - 동시 가용 동력(식 H5). 토크 한계가 프로파일에도 시나리오에도 없으면 구성 오류.
  - 선택 사양은 묶음으로만 고를 수 있다.
  - 오류 메시지에 어긴 한계와 그 출처(`source`)를 적는다.
- CLI: `mwd-sim equipment [--profile NAME]`.
- 테스트
  - DD422i 프로파일에 OMS160의 토크와 OMS80의 속도를 함께 주면 오류.
  - DR410i 회전식에 토크 한계를 주지 않으면 오류. 112 kW, 160 rpm에서 가용 토크 약 6.68 kN·m.
  - 229 mm 비트(X30/S30)에 추력 200 kN을 주면 공구 권장 영역 밖이라는 오류.
  - 251 mm 공경에 200~229 mm 공구를 주면 오류.
  - 풀다운 한계에 비트 하중 표기를 더하지 않는다.

### T3. 데이터 계약: 표, 기록기, 측정 채널

- `contract/tables.py`: [DATA_CONTRACT.md](DATA_CONTRACT.md) §3, §4의 표 스키마(열, 형, 단위, 필수 여부). 채널은 `channels.csv`에서 읽는다.
- `measurement/quality.py`: `quality_bits.csv`로 만든 비트 플래그. `measurement/channels.py`: 물리량 → 측정 채널.
  - 축력 → `p_feed_A`, `p_feed_B`(식 A1, A2의 역). 토크 → `p_rot_in`, `p_rot_out`(식 H1의 역). 실제 기구 치수를 쓴다.
  - 환산 채널 `wob_N`, `torque_bit_Nm`, `se_MPa`는 공칭 치수로 계산한다. `calib_wob`, `calib_torque`가 거짓이면 비운다.
- `measurement/logger.py`: 깊이 구간 집계. 구간은 `[from_md_m, to_md_m)`, 품질 비트별 길이 비율을 함께 낸다.
- `contract/writer.py`, `reader.py`: `log/`와 `truth/` 기록과 읽기. `manifest.json`에 계약 판, 파일별 행 수와 SHA-256.
- 준정적 엔진의 출력을 계약 형식으로 바꾼다: `rig_config`, `hole`, `survey`(계획 궤적), `tool_run`, `event`, `interval`과 정답 표.
  - 센서 탈락은 빈칸으로 쓴다. 이상값은 값을 그대로 쓰고 정답 자료의 `sensor_fault`에만 적는다.
  - `log_mode: depth`이면 `t_valid_s`를 비운다.
- `labels`를 주면 가상 독립 시험값(`label.csv`)을 만든다. 측정 오차, 시편 길이, 파쇄 구간의 미회수를 반영한다.
- `io/plots.py`가 계약 표를 읽게 바꾼다. 축은 현장 단위로 그린다.
- 테스트
  - 모든 표가 스키마와 맞고 키가 유일하다. `interval`과 `interval_truth`의 키가 1:1로 대응한다.
  - `log/`의 어떤 열 이름도 정답 표의 열 이름과 겹치지 않는다(키 제외).
  - 같은 시나리오와 시드는 바이트 단위로 같은 CSV를 만든다.
  - 교정이 없는 설정판에서는 환산 채널이 비어 있다.
  - 공칭 치수와 실제 치수가 다르면 `wob_N`과 `wob_true_N`이 그만큼 다르다.
- 구현하면서 정한 것
  - 엔진 출력을 계약 형식으로 바꾸는 데 필요해서 `interaction/base.py`와 `interaction/simple_v0.py`(T7), `mechanics/axial.py`(T5), `trajectory/plan.py`를 이 작업에서 먼저 옮겼다. T5와 T7에서는 테스트, 가상 실험, `kit_v1` 모형을 더한다.
  - `drilling/`의 조작 변수와 효과는 `engine/`으로, 기록은 `measurement/`로 옮겼다. `rigs/`와 `io/export.py`는 없앴다. `drilling/`에는 `pattern.py`만 남는다.
  - 구간 `rop_m_s`는 모든 모형에서 식 L1이다. Phase 1과의 비교는 걸음별 천공속도를 Phase 1 방식(구간 평균)으로 집계해서 한다(`tests/test_v0_regression.py`).
  - `simple_v0` 회전식은 추력 명령을 공칭 치수로 공급 압력으로 바꾸고, 실제 치수로 비트 축력을 계산한다. 측정 채널은 `p_feed_A`, `p_feed_B`, `p_rot_in`, `p_rot_out`, `rpm`, `air_p`다. 준정적 엔진에서는 헤드 토크를 비트 토크와 같게 둔다.
  - `simple_v0` 타격식은 축력과 토크를 계산하지 않는다. 정답 표의 `wob_true_N`, `torque_bit_true_Nm`과 환산 채널은 비어 있다. 측정 채널은 `p_perc`, `p_feed_A`, `p_rot_in`, `p_damp`다.
  - 나머지 세부 규칙은 [DATA_CONTRACT.md](DATA_CONTRACT.md) §3.7, §3.8, §4, §6에 적었다.

### T4. 검사기와 가져오기

- `contract/check.py`, CLI `mwd-sim check LOGDIR`
  - 표 스키마, 채널 단위와 범위, 키 유일성.
  - 시계 리셋, 중복, 순번 누락, 긴 결측, 깊이 점프.
  - 측정 자료만으로 판정할 수 있는 품질 비트(1, 2, 4, 8, 16, 256, 1024)를 보고한다. `--write`를 주면 `quality` 열을 갱신한다.
  - 결과는 검사 항목별·공별 건수 요약과 종료 코드로 낸다.
- `contract/importer.py`, CLI `mwd-sim import-csv FILE --mapping MAP.yaml --out DIR`
  - 대응표: 원본 열 → 채널, 단위 환산(배율과 영점), 게이지압·절대압, 고정 필드(`hole_id`, `config_id` 등).
  - 예시 대응표와 가상 원본 CSV를 `examples/import/`에 둔다. 원본은 시뮬레이터 출력을 현장 단위와 제조사식 열 이름으로 바꿔 만든다.
- 테스트
  - 시뮬레이터 출력은 검사를 통과한다.
  - 중복 행, 시계 리셋, 순번 누락, 압력 단위를 잘못 넣은 열(bar 값을 Pa로)을 각각 넣으면 해당 항목이 보고된다.
  - 현장 단위로 내보낸 CSV를 가져오면 원래 `interval` 표와 유효숫자 안에서 같다.
- 구현하면서 정한 것: 검사 항목과 심각도, 단위 판정의 문턱값, 대응표 형식은 [DATA_CONTRACT.md](DATA_CONTRACT.md) §9, §10에 적었다. 시간 로그(`sample`)가 없는 이번 단계에서 시계 리셋은 `hole`과 `event`의 시각으로, 순번 누락은 깊이 구간과 `event_id`로 본다.

### T5. 축력과 자세

- `mechanics/axial.py`: 식 A1~A4. `m_eff`는 로드 구성(길이당 질량 × 길이, 비트, DTH 해머)에서 계산한다.
- 준정적 엔진이 피드 명령에서 축력을 계산할 때 공의 경사 `θ`와 로드 수를 반영한다.
- 가상 실험 T01: `scenarios/experiments/T01_attitude.yaml`.
- 테스트
  - [PHYSICS.md](PHYSICS.md) §13의 A1~A4 값(15.38, 17.34, 13.42 kN)을 패키지 함수로 재현한다.
  - T01: 같은 피드 압력에서 하향공과 상향공의 실제 축력 차이가 `2·m_eff·g`와 같다. 측정 채널 `p_feed_A`는 세 공에서 같다.
  - 하중계가 자중을 포함하는 설정에서는 중력항을 더하지 않는다.
- 구현하면서 정한 것: `mechanics/axial.py`는 T3에서 먼저 옮겼다. 이 작업의 엔진 시험은 `simple_v0` 회전식 설정판으로 한다(`tests/test_axial.py`). 가상 실험 파일 T01은 탑해머와 `kit_v1`을 쓰므로 T7에서 모형과 함께 넣는다.

### T6. 타격 전달과 인덱싱

- `mechanics/impact.py`: 식 W1~W5. 이음부 수는 첫 로드 길이와 연결 피치로 센다. DTH에는 이음부 손실을 적용하지 않는다.
- 접촉 효율 `η_contact`는 축력에 대한 함수로 두고 가정임을 문서에 적는다.
- 로드 연결의 정지 시간을 `event`(`rod_change`)에 적고, 전달 손실 계단은 정답 자료의 `rod_joint_loss`에 적는다.
- 가상 실험 T02(준정적): `scenarios/experiments/T02_rod_joints.yaml`.
- 테스트
  - §13의 W1, W4 값(약 269 J, 11.61°, 4.56 mm).
  - T02: 균질 암반에서 연결마다 흡수 에너지가 계단으로 줄고, 정답 자료에 지질 사건이 없다.
  - 같은 조건의 DTH 설정판에서는 계단이 없다.
- 구현하면서 정한 것: 로드 연결의 사건 기록은 T3에서 엔진과 함께 넣었다. 이 작업의 엔진 시험은 `simple_v0` 타격식으로 한다(`tests/test_impact.py`). 가상 실험 파일 T02는 식 W2, W3을 쓰는 `kit_v1`과 함께 T7에서 넣는다. 깊이 로그의 `work_impact_J`는 착암기 쪽 출력으로 계산한다([PHYSICS.md](PHYSICS.md) §4).

### T7. `kit_v1` 상호작용 모형과 비에너지

- `interaction/base.py`: [ARCHITECTURE.md](ARCHITECTURE.md) §8의 인터페이스.
- `interaction/simple_v0.py`: `rigs/`의 식 R1~R4, P1~P5를 옮긴다. 숫자는 바꾸지 않는다.
- `interaction/rotary_kit_v1.py`(식 M1), `percussive_kit_v1.py`(식 M2, M3), `rock_map.py`(§9.3, 암종 단위별 직접 지정 포함), `energy.py`(식 S1~S5, 값을 비우는 규칙 포함).
- 마모는 식 C4~C6을 심도 방향으로 적분한다. 비트를 바꾸면 새 `run_id`를 쓰고 마모도를 0으로 둔다.
- 토크가 가용 토크를 넘으면 토크가 한계와 같아지는 축력을 구해 낮춘다.
- `effects.injections`에 공구 효율 배율(`tool_efficiency`, 심도 구간과 배율)을 둔다. T03의 둘째 구간에 쓴다.
- 가상 실험 T03, T05, T09(다른 붐): `scenarios/experiments/`.
  - T03은 [PHYSICS.md](PHYSICS.md) §13의 M2 조건을 그대로 쓴다. 전달 손실, 접촉 효율, 인덱싱, 공구부, 운전 변동, 마모, 잡음을 끄고 `E_abs = 110 J`, `f = 93 Hz`가 되게 설정한다. 8~10 m 구간은 암종 단위의 `S_break`를 직접 두 배로 지정한다.
- 테스트
  - §13의 S2, M1, M2 값을 패키지 함수로 재현한다.
  - 성질: 강도가 클수록 천공속도가 줄어든다. 축력이 임계하중보다 작으면 천공속도 0이고 비에너지는 비어 있다. 흡수 에너지가 임계 에너지보다 작으면 천공속도 0. 회전수 0이면 천공속도 0. 회전당 관입은 `d₀/b`를 넘지 않는다.
  - T03: 잡음을 끈 실행의 구간별 천공속도가 `tests/data/kit_v1/synthetic_T03.csv`와 `1e-6` 안에서 같다. 8~10 m와 11~12 m의 측정 천공속도는 같고 정답 열은 다르다.
  - T05: 마모도는 단조 증가하고 교체 뒤 0에서 시작한다. 교체 전후 같은 좌표의 정답 암반 물성은 같다.
  - T09: 지질 시드가 같은 두 설정판에서 같은 좌표의 정답 암반 물성이 같고 측정값은 다르다.
  - 에너지 수지: 구간 일의 합이 비에너지 × 신규 체적과 허용 오차 안에서 같다.
- 구현하면서 정한 것
  - `interaction/base.py`와 `simple_v0.py`는 T3에서 먼저 옮겼다. 가상 실험 T01, T02의 시나리오 파일도 `kit_v1`을 쓰므로 이 작업에서 넣었다(`tests/test_experiments.py`).
  - 마모 적분의 반복 횟수, 주입한 공구 효율의 기록, `kit_v1`에 적용하는 Phase 1 효과, 방식별 측정 채널은 [PHYSICS.md](PHYSICS.md) §6, §9.4에 적었다.
  - T03은 프로파일 없는 탑해머 설정판으로 정격점(110 J, 93 Hz)을 직접 준다. T05와 T09는 같은 자리를 두 번 뚫는 공 목록으로 "같은 좌표"를 만든다. T02는 탑해머와 DTH 설정판을 한 파일에 둔다.
  - `energy.py`의 식 S4를 깊이 로그의 `se_MPa`와 정답 자료의 `se_true_MPa` 계산에 함께 쓴다.

### T8. 시나리오, 그림, 문서

- 예시 시나리오를 스키마 2판과 프로파일로 다시 쓴다.
  - `bench_rotary.yaml`: `DR410i_MRH10` 회전식, 229 mm 비트(X30/S30), `kit_v1`.
  - `drift_percussive.yaml`: `DD422i_RD525_OMS125`, 45 mm, `kit_v1`.
  - 스키마 1판 파일은 `scenarios/v0/`로 옮겨 회귀 시험에 쓴다.
- 두 시나리오를 실행해 그림을 직접 확인한다. 층 경계에서 로그가 바뀌는지, 측정 채널과 정답 값이 구분되어 보이는지, 축 단위가 맞는지 본다.
- `README.md`의 상태 표·실행 예·출력 설명, [ROADMAP.md](ROADMAP.md)의 Phase 2 상태를 갱신한다.
- [v0/](v0/) 문서에서 새 구조로 옮겨 더 맞지 않는 부분을 고치거나 지운다.
- 구현하면서 정한 세부 사항을 해당 문서에 한 줄씩 적는다. 가정을 바꾸면 [PHYSICS.md](PHYSICS.md) §14를 고친다.
- `main`으로 PR을 연다. 본문에 완료 기준 표, 대표 그림, 채널별 요약 통계, 확인이 필요한 점을 적는다.
- 구현하면서 정한 것
  - 벤치 예시는 파이프 길이 10 m(프로파일의 첫 패스 깊이)로 두어 15 m 공마다 파이프를 한 번 더한다. 토크 상한은 현장 설정값(가상값)으로 준다. 제원에는 회전 동력만 있기 때문이다.
  - 갱내 예시는 한 리그의 두 붐을 설정판 둘로 둔다. 둘째 붐은 회전 입구압 센서 이득이 다르다.
  - 스키마 1판 예시는 `scenarios/v0/`에 그대로 두고, Phase 1 테스트는 이 파일로 계속 돌린다. `examples/import/`의 가상 원본도 공기압 채널이 있는 1판 벤치 시나리오로 만든다.
  - 예시 시나리오의 실행, 검사, 재현성, 실행 시간은 `tests/test_examples.py`에서 확인한다.

## 완료 기준

- [x] `mwd-sim run scenarios/bench_rotary.yaml --out out/bench_rotary`와 `scenarios/drift_percussive.yaml` 실행 성공, 출력은 계약 1판
- [x] `mwd-sim check`가 두 실행 결과에서 오류를 내지 않음
- [x] [PHYSICS.md](PHYSICS.md) §13의 A, W, S, M 값을 패키지 함수로 재현
- [x] T01, T02(준정적), T03, T05, T09(다른 붐) 시나리오와 테스트 통과
- [x] 스키마 1판 시나리오를 `simple_v0`로 실행한 천공속도가 Phase 1과 같음
- [x] 같은 시드로 두 번 실행한 `log/`와 `truth/`의 CSV가 바이트 단위로 같음
- [x] `pytest`, `ruff check .`, `ruff format --check .` 통과
- [x] 벤치 시나리오(공 96개, 0.05 m 간격) 실행이 그림 없이 5초 안에 끝남
- [x] README, ROADMAP, v0 문서 갱신

## 이번 단계에서 하지 않는 것

- 시간 영역 엔진, 상태기계, 제어 모드, 시간 로그(`sample`)
- DTH 공압 운전점, 암분 질량수지
- 유한 절리면과 얇은 층, 궤적 편차, 부채꼴 장공
- 센서 지연·양자화·고장 주입
- 웹 화면과 API
- 천공 로그에서 암반 물성을 추정하는 코드

## 판단이 필요한 경우

- 문서에 없는 세부 사항은 가장 단순한 쪽으로 정하고, 정한 내용을 해당 문서에 한 줄로 적는다.
- 식의 형태를 바꾸거나 계약의 열을 더하고 빼야 하면 구현 전에 사용자에게 묻는다.
- 측정 자료에 넣을지 정답 자료에 넣을지 애매한 값은 정답 자료에 넣는다.
