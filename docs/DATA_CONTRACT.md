# 데이터 계약

시뮬레이터가 내보내는 자료의 형식이다. 실제 로그를 같은 형식으로 가져오면 같은 검사기와 화면을 쓸 수 있게 만든다.
계약 판은 `manifest.json`의 `contract_version`에 적는다. 이 문서는 1판이다.

## 1. 원칙

- 측정 자료(`log/`)에는 실제 로거와 현장 기록에서 얻을 수 있는 정보만 둔다.
- 정답 자료(`truth/`)에는 시뮬레이터만 아는 값을 둔다. 실제 암반 물성, 실제 비트 축력과 토크, 절리 통과 여부, 주입한 고장의 원인이 여기에 속한다.
- 측정 자료만으로 정답 자료의 값을 그대로 복원할 수 있는 열을 `log/`에 두지 않는다.
- 저장 단위는 SI다(§5). 그림과 화면에서만 현장 단위(bar, m/min, kN)로 바꾼다.
- 압력에서 환산한 축력과 토크는 측정값이 아니라 환산 채널이다. 교정 정보가 없으면 비운다.
- 장비가 깊이 로그만 내보내는 구성이면 시간에서 파생한 값을 측정값처럼 채우지 않는다.

## 2. 디렉터리

```
<실행 디렉터리>/
├─ manifest.json        # 패키지 판, 계약 판, 종류(kind), 시드, 생성 시각, 파일별 행 수와 해시
├─ scenario.yaml        # 기본값을 채운 실행 시나리오
├─ log/                 # 측정 자료
│  ├─ rig_config.csv    # 장비 설정판 요약
│  ├─ rig_config/<config_id>.yaml
│  ├─ hole.csv
│  ├─ survey.csv
│  ├─ tool_run.csv
│  ├─ sample.csv        # 시간 로그 (시간 영역 엔진)
│  ├─ event.csv
│  ├─ interval.csv      # 깊이 로그
│  └─ label.csv         # 가상 독립 시험값 (선택)
├─ truth/               # 정답 자료
│  ├─ geology.npz
│  ├─ joints.csv
│  ├─ rig_truth.yaml
│  ├─ interval_truth.csv
│  ├─ sample_truth.csv
│  ├─ survey_truth.csv
│  ├─ event_truth.csv
│  └─ tool_truth.csv
├─ prediction/          # 저장소 밖의 도구가 쓰는 표 (§3.9). 시뮬레이터는 만들지 않는다
│  └─ <이름>.csv
└─ plots/               # 그림 (output.plots, --no-plots)
   ├─ section.png       # 단면도 (정답 자료가 있을 때)
   ├─ plan.png          # 평면도
   ├─ hole_<hole_id>.png  # 공별 깊이 로그
   └─ time_<hole_id>.png  # 공별 시간 로그 (sample.csv가 있을 때)
```

`manifest.json`의 `kind`는 실행의 종류다: `simulated`(시나리오 실행), `manual`(수동 조작), `imported`(가져온 로그). `kind`가 없는 옛 실행은 정답 자료가 있으면 `simulated`, 없으면 `imported`로 읽는다. 시각으로 준 명령(`operation.commands`)이 있었으면 `commands`에 명령마다 `hole_id`, `t_s`, `type`, 받았는지(`taken`), 버린 이유(`note`)를 적는다.

파일은 UTF-8 CSV다. 부동소수는 유효숫자 6자리로 쓴다. 시간 로그의 `t_s`는 예외로 소수 셋째 자리까지 쓴다(경과 시간이 길어져도 표본 간격이 남아야 한다). 같은 시나리오와 시드는 바이트 단위로 같은 CSV를 만든다.

그림은 계약의 표에서 그린다. 시간 로그 그림은 사건, 운전 상태의 띠, 깊이(깊이 센서 `md_m`, 로거의 `bottom_m`, 정답 자료가 있으면 실제 공저), 채널별 시간 곡선(명령은 점선, 측정값은 색 선, 정답은 검은 선)을 한 시간 축에 놓는다. `sample_truth.csv`가 없어도 측정 자료만으로 그린다.

## 3. 측정 자료의 표

### 3.1 `rig_config` — 키 `config_id`

장비, 붐, 헤드, 공구, 펌웨어, 센서 교정이 하나라도 바뀌면 새 `config_id`를 쓴다.

| 열 | 내용 |
|---|---|
| `config_id` | 설정판 식별자 |
| `rig_id`, `boom_id` | 장비와 붐 |
| `profile`, `method` | 장비 프로파일(`equipment.csv`)과 천공 방식 `TH`, `DTH`, `ROTARY` |
| `head`, `motor`, `firmware`, `sensor_cal_date` | 착암기 또는 회전 헤드, 모터, 제어 펌웨어, 센서 교정일 |
| `bit_type`, `bit_d_nominal_m` | 공칭 비트 형식과 직경 |
| `rod_length_m`, `rod_mass_kg_per_m`, `pipe_od_m` | 로드 또는 관 |
| `flushing` | `water` 또는 `air` |
| `feed_area_A_m2`, `feed_area_B_m2`, `feed_ratio`, `feed_eff` | 피드 기구의 공칭값(식 A1, A2) |
| `rot_disp_m3_per_rev`, `rot_ratio` | 회전 모터의 공칭값(식 H1, H2) |
| `log_mode` | `time+depth` 또는 `depth` |
| `time_rate_hz`, `depth_interval_m` | 기록 간격 |
| `exports_state` | 제어기 상태를 로그에 내보내는지 |
| `calib_wob`, `calib_torque` | 환산 채널을 낼 교정이 있는지 |

- 모르는 값은 비운다. 0으로 채우지 않는다.
- 공칭값은 현장이 알고 있는 값이다. 실제 값과 다를 수 있고, 실제 값은 `truth/rig_truth.yaml`에 있다.
- `rig_config/<config_id>.yaml`에는 공칭 기구 치수, 제어 설정값, 운전 한계, 채널별 센서 범위, 분해능, 설치 여부, 값의 출처(`source`)와 가정 여부(`assumed`)를 적는다. 마모 계수와 DTH 해머 성능 표는 넣지 않는다(정답 자료).

### 3.2 `hole` — 키 `hole_id`

| 열 | 내용 |
|---|---|
| `hole_id` | 공 식별자. 현장 안에서 유일 |
| `site`, `zone`, `bench_or_round` | 현장, 구역, 벤치 또는 발파 라운드 |
| `config_id`, `order` | 설정판과 천공 순서 |
| `plan_e_m`, `plan_n_m`, `plan_u_m` | 계획 공구 좌표 |
| `collar_e_m`, `collar_n_m`, `collar_u_m` | 실측 공구 좌표 |
| `crs` | 좌표계 설명 |
| `plan_theta_deg`, `plan_az_deg`, `plan_length_m` | 계획 방향과 길이 |
| `t_start_s`, `t_end_s` | 시작과 종료 시각 |
| `end_reason` | `planned_depth`, `stopped`, `fault`, `data_loss` |

결측만으로 완료라고 적지 않는다. 완료, 중단, 자료 단절을 구분한다.

### 3.3 `survey` — 키 `(hole_id, version, md_m)`

`version`은 `plan` 또는 `measured`이다. 열은 `md_m`, `theta_deg`, `az_deg`, `e_m`, `n_m`, `u_m`, `sigma_deg`.
실측이 없으면 `plan`만 쓴다.

- `plan` 행은 공구와 공저 두 점이고 `sigma_deg`는 빈칸이다.
- `measured` 행은 시나리오의 `survey.measured`를 켰을 때만 있다. 공구에서 공저까지 `station_m` 간격의 측점이고, `theta_deg`와 `az_deg`는 읽은 값, 좌표는 최소곡률(식 T2)로 쌓은 값, `sigma_deg`는 읽기 오차의 표준편차다. 표에는 `plan` 행 전체 다음에 `measured` 행을 둔다.
- `interval`의 좌표(`e_m`, `n_m`, `u_m`)는 구간 가운데 심도의 좌표다. 실측이 있으면 실측 궤적, 없으면 계획 직선에서 구한다.

### 3.4 `tool_run` — 키 `run_id`

`run_id`, `config_id`, `bit_serial`, `bit_type`, `t_start_s`, `t_end_s`, `hole_first`, `hole_last`, `drilled_m`, `regrind_count`, `bit_d_measured_m`, `change_reason`.
비트를 바꾸거나 재연마하면 새 `run_id`를 쓴다.
시뮬레이터는 `run_id`를 `<config_id>-B<순번 두 자리>`로 만든다. 비트는 공과 공 사이에서만 바꾸고, 그때 `event`에 `bit_change`를 적는다.

### 3.5 `sample` — 키 `(hole_id, pass_id, t_s, seq)`

시간 로그다. 열은 §5의 채널 사전을 따르고, 설치된 채널만 열로 둔다. 설정판의 `log_mode`가 `time+depth`일 때만 쓴다.

| 열 | 내용 |
|---|---|
| `hole_id`, `pass_id`, `t_s`, `seq` | 키 |
| `md_m` | 측정한 비트 위치. 공구에서 뒤로 물러나 있으면 음수 |
| `bottom_m` | 신뢰 최대 신규 심도([PHYSICS.md](PHYSICS.md) §11.4) |
| `rod_count` | 로드 수 |
| `mode`, `state` | 제어 모드와 운전 상태 |
| `feed_cmd`, `rpm_cmd`, `rop_cmd_m_s` | 명령값. `feed_cmd`는 피드 공급압 명령(Pa, 게이지)이고 단위를 설정판 문서에 적는다 |
| 채널 | 설치된 측정 채널. 표본 주기 동안의 평균 |
| `rop_m_s` | 표본 주기 동안 `bottom_m`이 늘어난 길이 / 표본 주기 |
| `quality` | 표본의 품질 비트 |

- `t_s`는 단조 증가하는 경과 시간이다. 로거의 원시 시각 `t_utc`가 있으면 함께 둔다.
- `seq`는 설정판마다 1부터 이어지는 로거의 순번이다.
- `pass_id`는 같은 공을 다시 지날 때마다 올린다.
- 명령값(`feed_cmd`, `rpm_cmd`, `rop_cmd_m_s`)과 실제값을 따로 둔다. `rop_cmd_m_s`는 정관입률 모드에서만 쓴다.
- `state`는 `exports_state`가 참일 때만 제어기 값을 쓴다.
- 환산 채널(`wob_N`, `torque_bit_Nm`, `se_MPa`)은 시간 로그에 두지 않는다. 깊이 로그에서 계산한다.

### 3.6 `event` — 키 `event_id`

제어기와 로거가 아는 사건만 적는다. 지질에 따른 사건은 `truth/event_truth.csv`에 둔다.

| 열 | 내용 |
|---|---|
| `event_id`, `hole_id`, `pass_id` | 키 |
| `t_start_s`, `t_end_s`, `md_start_m`, `md_end_m` | 시작과 끝 |
| `type` | 아래 목록 |
| `source` | `controller`, `logger`, `operator` |
| `result` | 복구 결과 |

`type`: `collar`, `limit`, `anti_jam`, `rod_change`, `reentry`, `ream`, `flush_only`, `stop`, `fault`, `end`, `bit_change`, `logger_gap`, `clock_reset`, `depth_jump`, `value_frozen`.

시간 영역 엔진의 제어기가 적는 `result`(Phase 3):

| `type` | `result` |
|---|---|
| `limit` | 걸린 한계: `torque`, `rot_power`, `feed_speed`, `control_output`(제어 출력 포화) |
| `anti_jam` | `released`(회전이 돌아옴), `no_recovery`(정한 시간 안에 돌아오지 않음), `failed`(전진 없이 되풀이됨) |
| `rod_change` | `rod_added` |
| `flush_only`, `stop` | `done`. 운전 스크립트가 낸 사건이고 `source`는 `operator`다 |
| `reentry` | `done`. 비트를 빼기 시작한 때부터 다시 공저에 닿을 때까지다. `source`는 `operator`, `pass_id`는 새 통과 번호다 |
| `value_frozen` | 고정된 채널 이름. `source`는 `logger`다. 같은 값이 시작된 표본부터 값이 다시 바뀐 표본까지다 |
| `depth_jump` | 빈칸. `source`는 `logger`다. 로거가 점프를 본 표본부터 영점 차이가 없어진 표본까지다 |
| `fault` | `anti_jam_failed`, 운전 스크립트의 `abort`이면 `operator` 또는 `data_loss` |
| `end` | 공의 `end_reason` |

- 사건의 심도는 제어기가 읽는 깊이(깊이 센서의 지금 값, 설계상 `bottom_m`보다 한 표본 거리 이상 앞서지 않음)다.
- `LIMIT`과 `ANTI_JAM` 표본에는 품질 비트 32가 선다.
- 사건은 시작한 시각의 순서로 적는다.

### 3.7 `interval` — 키 `(hole_id, pass_id, from_md_m, to_md_m)`

깊이 로그다. 집계 규칙은 [PHYSICS.md](PHYSICS.md) §11.3을 따른다.

| 열 | 내용 |
|---|---|
| `hole_id`, `pass_id`, `from_md_m`, `to_md_m` | 키 |
| `config_id`, `run_id`, `rod_count` | 구간에 적용된 설정판, 비트 이력, 로드 수 |
| `e_m`, `n_m`, `u_m` | 구간 중심 좌표(쓸 수 있는 가장 좋은 궤적 기준) |
| `t_valid_s` | 유효 시간. `log_mode`가 `depth`이면 비움 |
| `t_total_s` | 구간에 머문 전체 시간. 정지, 세척, 로드 연결을 포함한다. 시간 영역 엔진만 쓰고 `log_mode`가 `depth`이면 비움 |
| `new_length_m` | 신규 굴진 길이 |
| 채널별 평균 | 설치된 측정 채널의 길이 가중 평균. 열 이름은 채널 이름 |
| `rop_m_s` | 신규 길이 / 유효 시간. `depth` 모드에서는 로거가 기록한 값 |
| `wob_N`, `torque_bit_Nm` | 환산 채널. 구간 평균 압력과 공칭 치수로 계산. 교정이 없으면 비움 |
| `work_axial_J`, `work_rot_J`, `work_impact_J` | 구간 일. 환산할 수 없으면 비움 |
| `work_lost_J` | 신규 굴진이 없는 동안 쓴 일의 합. 비에너지에 넣지 않는다. 시간 영역 엔진만 쓴다 |
| `volume_new_m3` | 신규 체적 |
| `se_MPa` | 비에너지. 비우는 조건은 [PHYSICS.md](PHYSICS.md) §7 |
| `n_samples`, `missing_frac` | 표본 수와 결측률 |
| `state_main` | 구간에서 가장 오래 유지한 상태 |
| `quality` | 구간에 나타난 품질 비트의 OR |
| `qfrac_<name>` | 품질 비트별 길이 비율 |

한 표본의 문제를 구간 전체로 넓히지 않도록 비트별 길이 비율을 함께 둔다.

준정적 엔진이 쓰는 값은 다음과 같다.

- 구간은 `[from_md_m, to_md_m)`이다. 계산 걸음의 길이가 같으므로 채널의 길이 가중 평균은 걸음 값의 산술 평균이다.
- `rop_m_s`는 모형과 상관없이 식 L1(신규 길이 / 유효 시간)이다. 신규 길이가 0인 구간은 0이다.
- 센서 모형은 구간 값에 적용한다. 탈락한 값은 빈칸이다. 이상값은 그대로 쓰고 `truth/event_truth.csv`의 `sensor_fault`에만 적는다. 센서 이득은 잡음을 꺼도 적용한다.
- 환산 채널과 구간 일은 측정된 구간 값에서 계산한다. 축 일 = `wob_N`·신규 길이, 회전 일 = `torque_bit_Nm`·회전 각, 타격 일 = 착암기 쪽 타격당 에너지·타격 수([PHYSICS.md](PHYSICS.md) §4). 입력 채널이 비어 있으면 함께 빈다.
- `se_MPa`는 구간 일의 합 / `volume_new_m3`이다. 회전식은 축 일과 회전 일, 탑해머는 타격 일을 더한 값이고, DTH는 축 일과 회전 일만 쓴다. 일 가운데 하나라도 비었거나 음수이면(예: 귀환 압력의 이상값) 비운다.
- `n_samples`는 구간에 든 계산 걸음 수, `missing_frac`은 구간에서 값이 빈 측정 채널(`rop_m_s` 포함)의 비율이다.
- `state_main`은 `exports_state`가 참인 설정판만 쓴다. 엔진이 아는 상태는 `truth/interval_truth.csv`의 `state_true`에 항상 있다.
- `qfrac_<name>` 열은 설정 주체가 `logger`인 비트 10개에 대해 항상 쓴다.

시간 영역 엔진이 쓰는 값은 다음과 같다(Phase 3).

- 깊이 로그는 로거가 시간 표본에서 만든다. 구간 경계를 가로지르는 표본은 `bottom_m`의 선형 이동을 가정해 나눈다([PHYSICS.md](PHYSICS.md) §11.3).
- `new_length_m`은 `bottom_m`이 늘어난 길이다. 로거는 개구나 공동을 건너는 자유 전진을 굴진과 구분하지 못하므로 그 길이도 여기에 들어간다. 그 구간은 천공속도가 이송 속도 상한까지 오르고 피드 압력이 떨어진 것으로 기록된다. 실제로 암반을 깬 길이는 정답 자료의 `rock_length_m`에 있다.
- `t_valid_s`는 신규 심도가 느는 상태(`COLLAR`, `DRILL`, `LIMIT`)에서 공저가 전진한 시간, `t_total_s`는 그 구간에 머문 전체 시간이다. 표본은 그 상태에 있고 `bottom_m`이 마지막으로 늘어난 뒤 1 s(설정판의 `valid_hold_s`, 가정값)가 지나지 않았으면 굴진 중으로 본다. 심도 분해능보다 느린 굴진에서 표본마다 유효와 비유효가 번갈아 나오지 않게 하려는 규칙이다.
- 접근(`APPROACH`)과 종료(`END`) 표본은 `sample`에만 있고 깊이 로그에 넣지 않는다. 공이 표본 주기 중간에 끝나면 그 표본에는 끝나기 전까지의 평균을 쓰고(구동이 꺼지는 동안의 값을 섞지 않는다), 그 표본의 신규 길이와 시간(끝나기 전까지)은 깊이 로그에 넣는다.
- 로드 연결이나 `ANTI_JAM`처럼 공 중간에 구동이 꺼지는 순간이 들어 있는 표본은 로거가 나누지 못하므로 측정 채널에 두 구간의 값이 섞인다. 정답 자료의 평균(`wob_true_N` 등)은 피드가 구동한 계산 걸음만으로 낸다.
- `rod_count`는 제어기가 센 로드 수다. 로드 연결 정지를 끈 시나리오(`effects.rod_change.enabled: false`)에서도 연결 깊이를 지날 때마다 늘어난다.
- 로거의 심도는 비트 위치다. 비트는 접촉 변형(축력 / 접촉 강성, 수 mm)만큼 실제 공저보다 앞서 있으므로, 공이 계획 심도에서 끝났을 때 정답 자료의 `rock_length_m` 합은 그만큼 짧다. `from_md_m`, `to_md_m`은 준정적 엔진과 같은 값이다.
- 채널 평균은 신규 굴진 길이로 가중한다. 신규 굴진이 없는 구간(재진입 통과 등)은 시간으로 가중한다.
- 구간 일은 표본마다의 일(환산 축력 × 신규 길이, 환산 토크 × 회전 각, 착암기 쪽 타격 에너지 × 타격 수)을 더한 값이다. 신규 굴진이 없는 표본의 일은 `work_lost_J`에 더한다.
- 재진입 통과는 `pass_id`를 올린 새 행으로 쓴다. 이미 뚫은 깊이의 행은 `new_length_m`이 0이고 품질 비트 8이 선다. 그 행에는 비트가 그 깊이를 지나는 동안의 시간(`t_total_s`)과 일(`work_lost_J`)이 들어간다. 비트를 빼는 동안(`POSITION`)의 표본은 앞 통과의 `sample`에만 있고 깊이 로그에 넣지 않는다.
- 제어기는 제어 주기마다 움직이므로 앞 통과는 명령한 깊이를 깊이 센서의 한두 눈금만큼 지나서 끝난다. 그 깊이가 든 구간에는 두 통과의 행이 모두 있고, 뒤 통과의 행은 새 깊이를 만들기 전까지의 시간만큼 품질 비트 8을 갖는다.
- `qfrac_<name>`은 신규 굴진 길이로 가중한다. 비트 4(비굴진)만 시간으로 본다: `t_total_s`가 있으면 `1 − t_valid_s / t_total_s`이고, 없으면 준정적 엔진의 규칙(구간 길이 가운데 신규 굴진이 없는 비율)을 쓴다. 로거와 검사기가 같은 함수를 쓴다.
- 환산 채널(`wob_N`, `torque_bit_Nm`)은 표본마다 계산해 측정 채널과 같은 방법으로 평균한다. 포화한 채널을 쓰는 환산 채널과 구간 일은 그 표본에서 비운다. 필요한 채널을 기록하지 않는 설정판에서는 환산 채널과 그 일, `se_MPa`가 빈다.
- 표본의 `quality`에는 비트 2, 4(굴진 중이 아닌 표본), 8, 16, 32를 쓴다. `missing_frac`은 기록하는 측정 채널 가운데 빈 값의 비율이다.
- `rig_truth.yaml`의 `sensor_chain`에 채널별 실제 이득, 영점, 시상수, 순수 지연, 잡음 계수를 적는다. 측정 쪽 설정판 문서에는 범위와 분해능만 있다.

### 3.8 `label` — 키 `label_id`

독립 시험값이다. 시뮬레이터는 암반장에서 가상 시험값을 만든다.

`label_id`, `hole_id`, `method`, `from_md_m`, `to_md_m`, `e_m`, `n_m`, `u_m`, `value`, `unit`, `sigma`, `orientation`, `moisture`, `match_basis`.

- `method`: `ucs_lab`, `point_load`, `schmidt`, `core_log`, `televiewer`.
- 시험값에는 측정 오차와 시편 길이를 반영한다. 값은 시편 길이에 걸친 실제 물성의 평균에 대수정규 오차(`error_cv`)를 곱한 것이고, `sigma`는 `error_cv`·값이다.
- 파쇄가 심해 코어가 회수되지 않는 구간은 시험값이 없게 만들 수 있다(선택 편향 재현). 시편이 공동에 걸치거나 평균 파쇄 정도가 `no_recovery_fracture_index`를 넘으면 시험값을 만들지 않는다.
- 시나리오의 `labels` 목록으로 만든다: `method`(`ucs_lab`, `point_load`), `hole_every`, `spacing_m`, `specimen_length_m`, `error_cv`, `no_recovery_fracture_index`. `label_id`는 `L<목록 순번>-<hole_id>-<시편 순번>`이다.
- `point_load` 값은 일축압축강도 / 24로 둔다(가정, [PHYSICS.md](PHYSICS.md) §14).
- 긴 분석 구간의 값 하나를 촘촘한 간격의 여러 정답으로 복제하지 않는다.

### 3.9 `prediction` — 키 `(model_id, hole_id, pass_id, from_md_m, to_md_m, target)`

이 저장소 밖의 도구가 쓰는 표다. 형식만 정의하고, 화면에서 측정값이나 정답과 겹쳐 볼 때 읽는다. 시뮬레이터는 이 표를 만들지 않고 값을 평가하지도 않는다.

실행 디렉터리의 `prediction/` 아래에 CSV 파일을 몇 개든 둘 수 있다. 읽을 때는 모든 파일의 행을 하나로 합친다.

| 열 | 형 | 내용 |
|---|---|---|
| `model_id` | 문자열 | 표를 쓴 도구나 모형의 이름 |
| `hole_id`, `pass_id`, `from_md_m`, `to_md_m` | | 깊이 구간. `interval`의 구간과 같을 필요는 없다 |
| `target` | 문자열 | 값의 이름. 측정 채널이나 정답 열의 이름과 같으면 화면이 그 트랙에 겹쳐 그린다 |
| `value` | 실수 | 값. 보류한 구간은 비운다 |
| `lower`, `upper` | 실수 | 값의 범위 (선택) |
| `out_of_range` | 참·거짓 | 입력이 도구가 다루는 범위 밖인지 (선택) |
| `withheld_reason` | 문자열 | 값을 내지 않은 이유 (선택) |
| `input_version` | 문자열 | 입력으로 쓴 자료의 판 (선택) |

검사기는 열 이름과 형, 키의 중복, `hole_id`가 `hole` 표에 있는지만 본다.

## 4. 정답 자료의 표

| 파일 | 내용 |
|---|---|
| `geology.npz` | 암반 격자 배열 `unit_id`, `ucs_MPa`, `abrasivity`, `fracture_index`, `is_void`와 격자 정보 `origin_m`, `cell_m`, `unit_names` |
| `joints.csv` | 유한 절리면과 얇은 층: 중심, 법선, 크기, 개구 또는 두께, 충전 |
| `rig_truth.yaml` | 설정판별 실제 기구 치수, 효율, 마모 계수, 센서 이득·영점·지연, 가정한 해머 성능 표, `simple_v0` 계수 |
| `interval_truth.csv` | `interval.csv`와 같은 키. 아래 열 |
| `sample_truth.csv` | `sample.csv`와 같은 키. 실제 물리량 |
| `survey_truth.csv` | 실제 공 궤적(궤적 편차를 켰을 때) |
| `event_truth.csv` | 지질 사건과 주입한 원인 |
| `tool_truth.csv` | `run_id`별 마모도와 실제 게이지 직경 |

`interval_truth.csv`의 열:

| 열 | 내용 |
|---|---|
| `unit_id`, `unit_name` | 구간에서 가장 긴 암종 단위 |
| `ucs_MPa`, `abrasivity`, `fracture_index`, `void_frac` | 암반 물성의 길이 가중 평균과 공동 비율 |
| 모형 계수 | 회전식 `f0_N`, `k_cut_MPa`. 타격식 `s_break_MPa`, `e_threshold_J` |
| `wob_true_N`, `torque_bit_true_Nm` | 실제 비트 축력과 토크 |
| `e_abs_J`, `eta_transfer`, `eta_contact` | 흡수 타격 에너지, 로드 전달률, 접촉 효율 |
| `eta_clear`, `m_cut_kg` | 배출 효율과 잔류 암분 |
| `eta_wear`, `wear_w` | 마모 효율과 마모도 |
| `rop_true_m_s`, `se_true_MPa` | 센서 오차가 없는 값. `se_true_MPa`는 비트에 닿은 일률의 적분으로 계산(식 S4) |
| `state_true` | 구간에서 가장 오래 유지한 실제 상태 |

모형에 없는 열은 쓰지 않는다(예: `simple_v0` 회전식에는 타격 열이 없다). 준정적 엔진은 암분 수지를 계산하지 않으므로 `eta_clear`는 1, `m_cut_kg`는 빈칸이다. 시간 영역 엔진도 암분 효과를 끄면 같다. 켜면 두 열은 구간에 든 표본 시각 값의 평균이다.

시간 영역 엔진이 더하는 정답 자료(Phase 3):

- `rig_truth.yaml`의 `actual.time_domain`에 실제 동특성 값(이동 질량, 접촉 강성과 감쇠비, 피드 시상수, 접근·후퇴 속도)을, `control`에 제어기와 로거의 계수를 적는다. 공칭 동특성 값은 `rig_config`의 `nominal.time_domain`에 출처와 함께 있다. 준정적 엔진의 문서에는 이 항목이 없다.
- `interval_truth.csv`의 구간 평균은 표본마다 로거의 신규 길이로 가중한다(신규 길이가 없으면 시간). 접촉이 끊긴 구간의 `wob_true_N`은 0이다.
- `interval_truth.csv`에 `rock_length_m`(구간에서 실제로 암반을 깬 길이), `dp_hammer_Pa`(DTH 해머의 유효 차압), `u_return_m_s`(귀환 유속)를 더한다. 두 값은 피드가 구동한 걸음의 평균이다. 해당하지 않는 방식의 열은 쓰지 않는다. `rop_true_m_s`와 `se_true_MPa`는 `rock_length_m`과 그 체적으로 계산한다.
- `sample_truth.csv`의 열: `hole_id`, `pass_id`, `t_s`, `seq`, `x_bit_m`(실제 비트 위치), `h_bottom_m`(실제 공저), `wob_true_N`, `torque_bit_true_Nm`, `torque_head_true_Nm`, `rot_speed_true_rad_s`, `rop_true_m_s`, `e_abs_J`, `eta_contact`, `eta_clear`, `m_cut_kg`, `wear_w`, `dp_hammer_Pa`, `state_true`. 값은 표본 시각의 순간값이다. `sample.csv`를 쓰는 설정판에만 쓴다.
- `survey_truth.csv`: 궤적 편차(`effects.deviation`)를 켰을 때의 실제 궤적. 열은 `survey`와 같고 `version`이 없다. 측점은 편차 모형의 `station_m` 간격이고 `sigma_deg`는 빈칸이다. 암반과 절리면 교차는 이 궤적에서 구한 것이다.
- `joints.csv`의 열: `joint_id`, `kind`(`joint`, `thin_layer`), `center_e_m`, `center_n_m`, `center_u_m`, `normal_e`, `normal_n`, `normal_u`, `radius_m`, `thickness_m`(개구 또는 층 두께), `filling`, `unit_name`.
- 공과 절리면의 교차는 `event_truth.csv`에 `joint_cross`로 적는다. `md_start_m`과 `md_end_m`의 차이가 겉보기 길이(식 G4)다. `cause`는 `joint_id`, `magnitude`는 법선 방향 두께(m)다. 접촉이 끊긴 구간은 `contact_loss`와 `contact_regain`으로 적는다(`cause`는 `void` 또는 `joint`).
- 절리면이나 얇은 층이 지나는 구간의 `interval_truth.csv` 암반 열(`unit_id`, `ucs_MPa`, `abrasivity`, `fracture_index`, 모형 계수)은 길이로 가중한 평균이다. 충전된 절리면 구간의 `ucs_MPa`에는 `strength_factor`를 곱한다. 개구 구간은 `void_frac`에 들어간다.
- `joints.csv`의 `joint_id`는 시나리오에 적은 순서대로 `J001`, `J002`, …다. 얇은 층의 `radius_m`은 비운다.

`event_truth.csv`의 열: `event_id`, `hole_id`, `pass_id`, `md_start_m`, `md_end_m`, `type`, `cause`, `channel`, `magnitude`. `cause`에는 사건의 내용(예: `soft>hard`, `dropout`, `spike`), `channel`에는 영향을 받은 채널, `magnitude`에는 크기(예: 연결부를 지난 뒤의 전달률)를 적는다.

`tool_truth.csv`의 열: `run_id`, `wear_w_end`, `eta_wear_end`, `bit_d_true_m`, `bit_life_m`.

측정 표와 정답 표가 함께 쓰는 열 이름은 식별자, 위치, 종류뿐이다: `hole_id`, `pass_id`, `from_md_m`, `to_md_m`, `config_id`, `run_id`, `event_id`, `md_start_m`, `md_end_m`, `type`, 그리고 시간 로그의 키 `t_s`, `seq`. 그 밖의 열 이름은 한쪽에만 둔다.

시간 영역 엔진이 만드는 채널은 방식마다 정해져 있다: 공통(`p_feed_A`, `p_feed_B`, `p_rot_in`, `p_rot_out`, `rpm`)에 탑해머는 `p_perc`, `freq_hz`, `water_p`, `water_q`, DTH와 회전식은 `air_p`, `air_q_ref`를 더한다. 설정판의 `sensors.installed`가 그 가운데 기록할 채널을 고른다.

`sensor_fault`의 `cause`는 `dropout`, `spike`(무작위 고장), `frozen`(주입한 고정값, `magnitude`는 빈칸), `depth_jump`(주입한 깊이 점프, `channel`은 `md_m`, `magnitude`는 점프 크기 m)다. 주입한 고장의 심도는 시작과 끝의 실제 공저다.

`supply_drop`의 `cause`는 `injected`(주입한 공급 감소, `magnitude`는 유량 배율) 또는 `demand`(압축기가 설정 압력을 지키지 못함)이고, `backpressure_rise`의 `cause`는 `water_head`(`magnitude`는 배압 Pa)다.

`event_truth.csv`의 `type`: `unit_boundary`, `joint_cross`, `void`, `contact_loss`, `contact_regain`, `rod_joint_loss`, `supply_drop`, `backpressure_rise`, `clearing_loss`, `sensor_fault`.
로드 연결에 따른 변화는 `rod_joint_loss`로 적는다. 지질 사건으로 적지 않는다.

## 5. 채널 사전

`src/mwd_sim/data/channels.csv`가 기준이다. 이 표는 그 파일에서 만들었다.

<!-- channels:start -->
| 이름 | 단위·형 | 출처 | 의미 | 확인할 것 |
|---|---|---|---|---|
| `hole_id` | str | key | 공 식별자 | 현장 내 고유성 |
| `config_id` | str | key | 장비 설정판 | 붐과 펌웨어 포함 |
| `run_id` | str | key | 비트 사용 이력 | 교체 시 변경 |
| `pass_id` | int | key | 통과 번호 | 재진입 구분 |
| `t_s` | s | sensor | 경과시간 | 단조성 |
| `seq` | int | logger | 원시 순번 | 누락과 중복 |
| `md_m` | m | sensor | 공축 비트 위치 | 후진 허용 |
| `bottom_m` | m | derived | 신뢰 최대 신규 심도 | 오류 제거 후 갱신 |
| `theta_deg` | deg | survey | 하향 연직 기준 경사 | 0~180 |
| `az_deg` | deg | survey | 북 기준 시계 방향 | 0 이상 360 미만 |
| `rod_count` | int | event | 로드 수 | 연결 신호 대조 |
| `bit_d_m` | m | tool | 실측 비트 경 | 외경 마모 이력 |
| `pipe_od_m` | m | tool | 관 외경 | 공경보다 작아야 함 |
| `mode` | str | controller | 제어 모드 | 자동 수동 분리 |
| `state` | str | controller | 운전 상태 | 추정 상태 출처 명시 |
| `feed_cmd` | float | command | 피드 목표 | 모드별 단위 별도 기록 |
| `rpm_cmd` | rpm | command | 목표 회전수 | 실제값과 구분 |
| `rop_cmd_m_s` | m/s | command | 목표 관입률 | 속도 제어에 한함 |
| `p_feed_A` | Pa_g | sensor | 피드 공급압 | 포트 식별 |
| `p_feed_B` | Pa_g | sensor | 피드 귀환압 | 로드측 면적 |
| `p_rot_in` | Pa_g | sensor | 회전 입구압 | 역전 방향 확인 |
| `p_rot_out` | Pa_g | sensor | 회전 귀환압 | 차압 계산 |
| `rpm` | rpm | sensor | 헤드 회전수 | 역전 부호 |
| `p_perc` | Pa_g | sensor | 타격압 | 방식별 포트 명시 |
| `p_damp` | Pa_g | sensor | 댐핑 압력 | 축력 환산 금지 |
| `freq_hz` | Hz | sensor | 타격 주파수 | 정격값과 구분 |
| `water_p` | Pa_g | sensor | 수세 압력 | 관로 위치 |
| `water_q` | m3/s | sensor | 수세 공급 유량 | 회수량과 구분 |
| `water_return` | m3/s | sensor | 회수 유량 | 미측정과 유실 구분 |
| `air_p` | Pa_abs | sensor | 공급 절대압 | 현지 대기압 교정 |
| `air_q_ref` | m3/s | sensor | 기준 공기량 | 압력과 온도 기준 필수 |
| `oil_temp_K` | K | sensor | 유온 | 효율 보정 |
| `wob_N` | N | derived | 유효 비트 축력 | 교정 없으면 결측 |
| `torque_bit_Nm` | Nm | derived | 비트 토크 | 공벽 손실 분리 |
| `rop_m_s` | m/s | derived | 신규 관입률 | 정지와 후진 제외 |
| `se_MPa` | MPa | derived | 비에너지 | 측정 경계 필수 |
| `quality` | int | derived | 품질 비트 | 문서 6.3 |
<!-- channels:end -->

- `origin`이 `derived`인 채널은 환산값이다. 교정이나 측정 경계가 없으면 비운다.
- 지표에서 잰 공압을 공저 압력이라고 이름 붙이지 않는다.
- 타격압(`p_perc`)과 공급 공압(`air_p`), 회전 입구압(`p_rot_in`)과 관입률(`rop_m_s`)처럼 약어가 겹치기 쉬운 채널은 장비별 사전에서 이 이름으로 대응시킨다.

### 값이 없는 경우의 구분

| 상황 | 표현 |
|---|---|
| 실제 값이 0 | `0` |
| 센서가 없음 | 열을 두지 않고 `rig_config`에 미설치로 적음 |
| 센서는 있으나 기록하지 않음 | 열을 두지 않고 `rig_config`에 미수집으로 적음 |
| 기록 누락 | 빈칸. 길면 품질 비트 256 |
| 비정상 값 | 값은 그대로 두고 품질 비트 1, 2 |
| 포화 | 값은 그대로 두고 품질 비트 16 |
| 보간한 값 | 시뮬레이터는 보간값을 쓰지 않는다. 가져온 자료에 있으면 `event`에 구간을 적는다 |

## 6. 품질 비트

`src/mwd_sim/data/quality_bits.csv`가 기준이다. 비트는 OR로 결합한다.

<!-- quality:start -->
| 비트 | 이름 | 의미 | 설정 주체 | 처리 |
|---|---|---|---|---|
| 1 | `time_error` | 시간 오류 | logger | 미분과 공간 정렬 보류. 복구 내역 보존 |
| 2 | `depth_error` | 심도 오류 | logger | 미분과 공간 정렬 보류. 복구 내역 보존 |
| 4 | `non_drilling` | 비굴진 | logger | 운전 시간과 에너지에는 포함 |
| 8 | `reentry` | 재진입 | logger | 신규 굴진에서 제외. 운전 시간과 에너지에는 포함 |
| 16 | `saturated` | 포화 | logger | 해당 채널의 선형 환산 제한 |
| 32 | `control_intervention` | 제어 개입 | logger | 제어 전후 구간을 구분 |
| 64 | `tool_unknown` | 공구 불명 | logger | 물리 단위 환산 제한 |
| 128 | `calibration_missing` | 교정 누락 | logger | 물리 단위 환산 제한 |
| 256 | `long_gap` | 긴 결측 | logger | 영향 구간을 미관측으로 표시 |
| 512 | `out_of_distribution` | 분포 이탈 | consumer | 자료를 쓰는 쪽이 설정 |
| 1024 | `position_uncertain` | 위치 불확실 | logger | 공간 배치 시 불확실도 반영 |
| 2048 | `no_independent_label` | 독립 라벨 없음 | consumer | 자료를 쓰는 쪽이 설정 |
<!-- quality:end -->

- `logger`는 측정 자료만으로 판정할 수 있는 비트다. 시뮬레이터의 로거와 검사기(`mwd-sim check`)가 설정한다.
- 시뮬레이터가 깊이 로그에 설정하는 비트와 규칙
  - 4: 구간 길이 가운데 신규 굴진이 없는 부분이 있다(로드 교체 등).
  - 16: 채널 값이 센서 범위의 위 끝 이상이다.
  - 32: 토크 상한이나 이송 속도 상한이 걸렸다. 공동 통과는 표시하지 않는다.
  - 128: `calib_wob`나 `calib_torque`가 거짓이다.
  - 256: 그 설정판이 기록하는 채널이 한 공에서 3구간 이상 이어서 비었다.
  - 1024: 구간 좌표가 없거나 공에 `survey`가 없다.
- 4, 16, 256, 1024는 측정 열만으로 판정하므로 로거와 검사기가 같은 함수(`measurement/quality.py`)를 쓴다.
- `consumer`는 자료를 쓰는 쪽이 설정하는 비트다. 시뮬레이터는 0으로 둔다.

## 7. 운전 상태

`src/mwd_sim/data/states.csv`가 기준이다.

<!-- states:start -->
| 상태 | 의미 | 신규 심도 | 기록 |
|---|---|---|---|
| `POSITION` | 공 번호 할당과 정렬 | 아니오 | 좌표, 붐, 자세 저장 |
| `APPROACH` | 비트 접근 | 아니오 | 자유 전진은 관입이 아님 |
| `COLLAR` | 접촉 후 저출력 구간 | 예 | 공구 입구 영향과 램프를 구분 |
| `DRILL` | 접촉, 신규 심도 증가, 모드 안정 | 예 | 정상 굴진 |
| `LIMIT` | 속도·토크·압력·동력 상한 활성 | 예 | 포화 채널을 표시 |
| `ANTI_JAM` | 회전 저하와 부하 지속에 따른 피드 완화 또는 후진 | 아니오 | 사건 위치 저장. 후진은 신규 굴진에서 제외 |
| `ROD_CHANGE` | 스트로크 끝, 로드 연결 | 아니오 | 공저 심도 유지. 로드 수, 총 길이, 질량, 연결부 갱신 |
| `REENTRY` | 기존 심도 안에서 재전진 | 아니오 | 통과 번호를 올림 |
| `REAM` | 확공 | 예 | 실제 새 체적만 집계 |
| `FLUSH_ONLY` | 세척 유지, 신규 전진 없음 | 아니오 | 배출 회복 시간과 소비 에너지 기록 |
| `STOP` | 계획 정지 | 아니오 | 완료와 구분 |
| `FAULT` | 고장 또는 통신 단절 | 아니오 | 결측만으로 완료 판정하지 않음 |
| `END` | 계획 심도 도달 | 아니오 | 공 종료 |
<!-- states:end -->

실제 제어기의 상태 비트가 있으면 그것을 쓴다. 추정한 상태를 쓸 때는 출처를 따로 적는다.

## 8. Phase 1 출력과의 대응

| Phase 1 | 1판 |
|---|---|
| `mwd.csv` | `log/interval.csv` |
| `truth.csv` | `truth/interval_truth.csv` |
| `holes.csv` | `log/hole.csv`, `log/survey.csv` |
| `record_id` | `(hole_id, pass_id, from_md_m, to_md_m)` |
| `depth_m` (구간 중심) | `from_md_m`, `to_md_m` |
| `pr_m_per_min` | `rop_m_s`. Phase 1은 구간 안 걸음 속도의 평균을, 1판은 식 L1을 쓴다. 속도가 구간 안에서 변하면 두 값이 다르다 |
| `feed_force_kn`, `torque_nm` | `p_feed_A`, `p_feed_B`, `p_rot_in`, `p_rot_out`과 환산 채널 `wob_N`, `torque_bit_Nm` |
| `percussion_pressure_bar`, `feed_pressure_bar`, `rotation_pressure_bar`, `damping_pressure_bar` | `p_perc`, `p_feed_A`, `p_rot_in`, `p_damp` |
| `air_pressure_bar` | `air_p` |
| `event` 열 | `log/event.csv`와 `quality`. 센서 탈락과 이상값 표시는 `truth/event_truth.csv`의 `sensor_fault` |
| `dip_deg` | `theta_deg = 90 − dip_deg` |

## 9. 검사기

`mwd-sim check LOGDIR [--write] [--all-holes]`는 측정 자료(`log/`)만 읽는다. 시뮬레이터 출력과 가져온 로그에 같은 검사를 쓴다.
결과는 검사 항목별 건수, 공별 건수, 측정 자료로 판정한 품질 비트의 구간 수로 낸다. 오류가 하나라도 있으면 종료 코드가 1이다. 경고는 종료 코드를 바꾸지 않는다.

| 항목 | 심각도 | 내용 |
|---|---|---|
| `table` | 오류 | 필수 표(`rig_config`, `hole`, `interval`)가 없음 |
| `schema` | 오류 | 필수 열 누락, 모르는 열, 형 불일치, 빈칸을 허용하지 않는 열의 빈칸 |
| `duplicate` | 오류 | 키가 같은 행 |
| `reference` | 오류 | 다른 표에 없는 `hole_id`, `config_id`, `run_id` |
| `unit` | 오류 | 저장 단위와 맞지 않는 열. 공별 대표값(양수의 중앙값)으로 본다. 압력이 0.1 bar(10⁴ Pa)보다 작으면 bar나 MPa 값을 Pa 열에 넣은 것으로, `rop_m_s`가 0.5 m/s보다 크면 m/min 값을 넣은 것으로 본다 |
| `range` | 오류 | 정의상 범위를 벗어난 값: 경사 0~180°, 방위 0~360° 미만, 비율 0~1, 신규 길이 0~구간 길이 |
| `range` | 경고 | 설정판 문서(`rig_config/<config_id>.yaml`)의 센서 범위를 벗어난 채널 값 |
| `clock_reset` | 오류 | 같은 설정판에서 앞 공이 끝나기 전에 시작한 공, 끝이 시작보다 이른 공·사건·비트 이력, 공 안에서 시각이 거꾸로 가는 사건 |
| `sequence_gap` | 오류 | 공 안에서 빠진 깊이 구간(앞 행의 `to_md_m`보다 뒤에서 시작), 빠진 `event_id` |
| `depth_jump` | 오류 | 앞 구간과 겹치거나 뒤로 가는 구간, 길이가 0 이하인 구간. 통과 번호가 바뀌면 보지 않는다 |
| `long_gap` | 경고 | 한 채널이 3구간 이상 이어서 빔 |
| `clock_reset` | 오류 | 시간 로그(`sample`)에서 공 안의 `t_s`가 거꾸로 감 |
| `sequence_gap`, `duplicate` | 오류 | 시간 로그에서 설정판별 `seq`가 빠지거나, 되풀이되거나 거꾸로 감 |
| `bottom_decrease` | 오류 | 시간 로그에서 공 안의 `bottom_m`이 줄어듦 |
| `depth_jump` | 경고 | 시간 로그에서 `md_m`이 한 표본 사이에 갈 수 있는 거리보다 크게 바뀜. 품질 비트 2를 세운다 |

- 행의 순서를 로그의 순번으로 본다. 키가 같은 행은 `duplicate`로만 세고 깊이 검사에서는 건너뛴다.
- `prediction/`에 표가 있으면 형식만 본다(§3.9): 모르는 열·빠진 필수 열·형 불일치·키 중복은 `schema`, `hole` 표에 없는 `hole_id`는 `reference` 오류다. 값은 보지 않는다.
- 품질 비트: 1은 `clock_reset`이 난 공의 구간, 2는 `depth_jump` 구간, 8은 앞선 통과가 이미 지난 깊이 안의 구간, 4·16·256·1024는 §6의 규칙이다.
- 설정판 문서가 없어 센서 범위를 모르면 16을, `new_length_m`이 비어 있으면 4를 판정하지 않고 저장된 값을 둔다.
- 시간 로그의 깊이 점프는 로거와 같은 규칙으로 판정한다([PHYSICS.md](PHYSICS.md) §11.4). 한 표본의 허용 변화는 `1.5 × 이송 속도 상한 × 표본 주기 + 2 × md_m 분해능`이고, 표본 주기는 공 안 `t_s` 간격의 중앙값이다. 설정판 문서에 이송 속도 상한이 없으면 판정하지 않는다.
- 시간 로그가 있는 공에서는 깊이 오류(2)와 포화(16)가 표본 몇 개에만 걸리므로 구간 평균으로는 보이지 않을 수 있다. 검사기는 이런 공에서 두 비트를 더하기만 한다. 구간 값이나 표본에서 찾으면 세우고, 로거가 세워 둔 비트는 지우지 않는다. 표본이 속한 구간은 로거와 같은 규칙으로 찾는다: 표본 하나는 같은 공·통과의 앞 표본의 `bottom_m`에서 자기 `bottom_m`까지를 맡고, 그 시작이 든 구간과 지나간 구간에 모두 걸린다. 구간 경계에서 끝난 표본은 다음 구간에 걸리지 않는다.
- `--write`는 판정한 비트만 `quality`와 `qfrac_<name>`에 다시 쓰고 `manifest.json`의 해시를 고친다. 32, 64, 128과 `consumer` 비트는 건드리지 않는다.
- 단위 판정의 문턱값은 흔한 실수를 잡기 위한 값이다. 암반이나 장비의 상태를 판정하지 않는다.

## 10. 외부 로그 가져오기

`mwd-sim import-csv FILE --mapping MAP.yaml --out DIR`는 현장 CSV의 깊이 로그를 `DIR/log/`(`interval`, `hole`, `rig_config`)와 `manifest.json`으로 바꾼다. 시간 로그도 가져온다(§10.1). 정답 자료는 만들지 않는다.
예시는 `examples/import/`에 있다.

```yaml
name: example_import
read: {delimiter: ";", decimal: ".", encoding: utf-8, skip_rows: 0}
atmosphere_pa: 101325            # 게이지압과 절대압을 바꿀 때 쓰는 현지 대기압
fixed: {config_id: RIG-A}        # 모든 행에 같은 값을 넣는 열
columns:                         # 계약의 열: 원본 열
  hole_id: "Hole"                # 짧은 표기. 환산 없음
  rop_m_s: {source: "Pen. rate [m/min]", scale: 0.016666666666666666}
  air_p: {source: "Air pressure [bar g]", scale: 1.0e5, pressure: gauge}
depth: {source: "Depth [m]", position: end, interval_m: 0.1}
rig_config: {method: ROTARY, bit_d_nominal_m: 0.251}
hole: {site: example}
```

- 저장값 = 원본값 × `scale` + `offset`. `pressure`는 원본이 게이지압(`gauge`)인지 절대압(`absolute`)인지 적는다. 채널 사전의 저장 방식과 다르면 대기압을 더하거나 뺀다.
- 깊이는 `columns`의 `from_md_m`, `to_md_m`으로 주거나, `depth`로 열 하나와 일정한 구간 길이를 준다. `position`은 그 깊이가 구간의 `start`, `centre`, `end` 가운데 어디인지다.
- `hole_id`와 `config_id`는 `fixed`나 `columns`에 꼭 있어야 한다. `pass_id`가 없으면 1로 둔다.
- 대응표에 없는 열은 비운다. 숫자 열에서 숫자가 아닌 칸은 빈칸이 된다. `quality`와 `qfrac_<name>`은 대응표로 줄 수 없고 가져오기가 계산한다.
- `hole` 표는 원본에 나온 순서대로 공을 한 줄씩 만든다. `rig_config` 표는 `rig_config`의 값으로 설정판마다 한 줄을 만든다. `log_mode`는 `depth`, 교정 여부는 따로 주지 않으면 거짓이다.
- 품질 비트는 검사기의 규칙으로 채운다. 여기에 `run_id`가 없으면 64, 교정이 없으면 128을 더한다. 좌표가 없으면 1024가 선다.
- `contract.importer.write_source_csv`는 같은 대응표를 거꾸로 써서 깊이 로그를 현장 단위 CSV로 내보낸다.
- 화면의 가져오기 창(`POST /api/imports`)은 같은 대응표를 받는다. 가져온 뒤 검사기를 돌려 결과를 보이고, 오류가 없을 때 작업 공간에 실행으로 넣는다.
- 실제 현장 자료는 이 저장소 밖에 둔다. 저장소의 예시는 시뮬레이터 출력으로 만든 가상 자료다.

### 10.1 시간 로그

대응표에 `table: sample`을 적으면 원본을 시간 로그로 읽는다. `log/`에 `sample`과, 거기서 만든 깊이 로그 `interval`, 그리고 `hole`, `rig_config`를 쓴다(`examples/import/mapping_time.yaml`).

```yaml
table: sample
fixed: {config_id: RIG-A}        # 파일 하나에 설정판 하나. run_id도 여기에 줄 수 있다
columns:                         # sample 표의 열: 원본 열
  hole_id: "Hole"
  t_s: "Time [s]"                # 또는 t_utc: 시각 열
  md_m: "Depth [m]"              # 표본 시각의 비트 깊이
  state: "State"                 # 없어도 된다
  p_feed_A: {source: "Feed pressure [bar]", scale: 1.0e5}
sample:
  depth_interval_m: 0.05         # 만들 깊이 로그의 구간 길이
  valid_hold_s: 1.0              # 마지막 전진 뒤 굴진으로 보는 시간(§3.7)
  depth_step_limit_m: 0.5        # 없어도 된다. 한 표본에서 이보다 크게 바뀌면 깊이 점프
  states: {Drilling: DRILL}      # 원본의 상태 말 → 계약의 상태
rig_config: {method: ROTARY, bit_d_nominal_m: 0.229}
hole: {plan_theta_deg: 0.0}
```

- `hole_id`, `fixed.config_id`, `columns.md_m`, 그리고 `columns.t_s`나 `columns.t_utc`가 꼭 있어야 한다. `t_utc`만 있으면 `t_s`는 파일의 첫 시각부터 센 초다. `depth`는 쓰지 않는다.
- 가져오기가 만드는 열: `seq`(파일 순서대로 1부터), `bottom_m`, 표본의 `rop_m_s`(앞 표본 뒤로 늘어난 `bottom_m` ÷ 지난 시간), `quality`. 이 열은 대응표로 줄 수 없다.
- `bottom_m`은 `md_m`의 가장 깊은 값을 따라간다. `state`가 있으면 신규 심도가 느는 상태(`COLLAR`, `DRILL`, `LIMIT`, `REAM`)에서만 늘고, 없으면 모든 표본에서 늘 수 있다. `depth_step_limit_m`을 주면 로거의 규칙([PHYSICS.md](PHYSICS.md) §11.4)으로 깊이 점프를 걷어내고 비트 2를 세운다. 주지 않으면 점프를 찾지 않는다.
- 깊이 로그는 로거의 집계기(식 L1, §3.7)로 만든다. 굴진 시간의 규칙도 같다: 신규 심도가 느는 상태에 있고 마지막 전진 뒤 `valid_hold_s`가 지나지 않은 표본이 굴진 중이다. `state`가 있으면 `POSITION`, `APPROACH`, `END`의 표본은 구간에 넣지 않고, 없으면 첫 전진 앞의 표본을 넣지 않는다. 구간은 계획 길이(`hole.plan_length_m`)까지, 없으면 공저가 든 구간까지 만든다.
- 표본의 품질 비트는 4(비굴진), 2(깊이 점프), 8(`REENTRY` 상태이거나 뒤 통과가 앞 통과의 깊이 안에 있을 때), 32(`LIMIT`, `ANTI_JAM` 상태)다. 센서 범위를 모르므로 16은 세우지 않는다. 구간에는 여기에 1(시각이 거꾸로 간 공), 64, 128, 256, 1024를 깊이 로그 가져오기와 같은 규칙으로 더한다.
- 환산 채널은 `rig_config`에 공칭 치수가 있을 때만 만든다. 없으면 비운다.
  - `wob_N`(식 A1~A4): `feed_area_A_m2`, `feed_area_B_m2`, `feed_ratio`, `feed_eff`, `rod_mass_kg_per_m`, `hole.plan_theta_deg`와 채널 `p_feed_A`, `p_feed_B`. 스트링 길이는 `rod_count`와 `rod_length_m`이 있으면 그 곱, 없으면 `md_m`이다.
  - `torque_bit_Nm`(식 H1): `rot_disp_m3_per_rev`, `rot_ratio`와 채널 `p_rot_in`, `p_rot_out`.
  - `volume_new_m3`은 `bit_d_nominal_m`, `se_MPa`(식 S4)는 축일과 회전일(타격식은 타격일도)이 모두 있을 때. 타격일은 만들지 않으므로 `TH`의 `se_MPa`는 빈다.
  - 설정판 표에는 피드 손실, 벽 마찰, 공회전 토크의 열이 없다. 가져오기는 이 항들을 빼지 않는다. 시뮬레이터가 같은 로그에서 낸 값과 그만큼 다르다.
  - `calib_wob`, `calib_torque`는 환산을 했는지를 적는다. 치수가 있어도 대응표에 `false`로 적으면 환산하지 않는다.
- `rig_config`의 `log_mode`는 `time+depth`, `time_rate_hz`는 표본 간격의 중앙값에서, `depth_interval_m`은 `sample`에서 온다. `hole`의 `t_start_s`, `t_end_s`는 그 공의 첫 표본과 끝 표본의 시각이다. 사건 표는 만들지 않는다.
- `write_source_csv`는 시간 로그의 표본도 대응표를 거꾸로 써서 현장 단위 CSV로 내보낸다.

## 11. 묶음

`mwd-sim bundle SPEC.yaml --out DIR`는 한 시나리오의 변형을 실행해 묶음 하나로 쓴다(`dataset/bundle.py`). 실행 하나하나는 이 문서의 형식 그대로다.

```
<DIR>/
├─ bundle.yaml          # 기본값을 채운 명세
├─ variants.csv         # 변형마다 한 줄
├─ splits.csv           # (변형, 공)마다 한 줄
└─ runs/<variant_id>/   # 변형마다 실행 하나 (§2의 디렉터리, 그림 없음)
```

`variants.csv` — 키 `variant_id`

| 열 | 형 | 내용 |
|---|---|---|
| `variant_id` | 문자열 | `g<지질 시드>-o<운전 시드>-s<센서 시드>`에 장비와 기록 변형의 이름을 붙인 것. `runs/` 아래 디렉터리 이름 |
| `seed_geology`, `seed_operation`, `seed_sensor` | 정수 | 그 변형의 세 시드 |
| `equipment`, `logging` | 문자열 | 장비 변형과 기록 변형의 이름. 없으면 비운다 |

`splits.csv` — 키 `(variant_id, hole_id)`

| 열 | 형 | 내용 |
|---|---|---|
| `variant_id`, `hole_id` | 문자열 | 실행과 공 |
| `site` | 문자열 | 기준 시나리오의 이름 |
| `bench` | 문자열 | `g<지질 시드>`. 같은 벤치의 공은 같은 암반에 있다 |
| `split` | 문자열 | `train`, `val`, `test` 또는 따로 둔 분할의 이름 |
| `reason` | 문자열 | 따로 둔 이유: `tool <공구 id>`, `unit <암상> <지난 길이의 비율>`. 따로 두지 않았으면 비운다 |

- 한 공은 한 줄이므로 한 공의 구간은 모두 같은 분할에 있다. `group_by: bench`이면 한 벤치의 공 가운데 따로 두지 않은 것이 모두 같은 분할에 있다.
- `splits.csv`는 정답 자료(`interval_truth`의 `unit_name`)로 만든다. 그래서 측정 자료(`log/`) 안에 두지 않는다.
- 같은 명세는 바이트 단위로 같은 `splits.csv`, `variants.csv`와 실행의 CSV를 만든다.
- `mwd-sim check`는 묶음이 아니라 그 안의 실행(`runs/<variant_id>`)에 쓴다.
