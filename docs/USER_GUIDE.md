# 사용 설명서

mwd_sim을 설치해 화면을 띄우고, 시나리오를 만들어 실행하고, 결과를 보는 방법을 적는다.
식과 표의 정의는 [PHYSICS.md](PHYSICS.md)와 [DATA_CONTRACT.md](DATA_CONTRACT.md)에 있고, 여기서는 쓰는 순서만 다룬다.

이 문서의 숫자와 이름은 모두 가상값이다.

## 1. 설치와 실행

### 1.1 Docker로

Docker만 있으면 된다.

```bash
docker compose up
```

브라우저에서 <http://localhost:8000/>을 연다.
처음 뜰 때 예시 시나리오 넷을 실행해 두므로 실행 목록에 넷이 보인다(몇 초 걸린다).
실행과 저장한 시나리오는 `workspace` 볼륨에 남는다. 지우려면 `docker compose down -v`를 쓴다.

- 서버에는 인증이 없다. `docker-compose.yml`은 포트를 이 컴퓨터(`127.0.0.1`)에만 연다. 이 줄을 바꿔 다른 컴퓨터에 열지 않는다.
- 기본 이미지를 다른 저장소에서 받으려면 `docker compose build --build-arg NODE_IMAGE=... --build-arg PYTHON_IMAGE=...`로 바꾼다.
- 자기 컴퓨터의 디렉터리를 작업 공간으로 쓰려면 `docker-compose.yml`의 `workspace:/workspace`를 `./workspace:/workspace`로 바꾼다. 컨테이너는 root가 아닌 사용자로 돌므로 그 디렉터리에 쓸 수 있어야 한다.

### 1.2 파이썬으로

Python 3.10 이상과 Node.js 22(화면을 빌드할 때만)가 필요하다.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[web]"            # 개발까지 하려면 ".[dev]"
mwd-sim serve --build --examples --open
```

- `--build`는 화면 묶음(`web/dist`)이 없거나 화면의 원본(`web/src`, `web/index.html`, `web/package.json` 등)이 묶음보다 새로우면 `npm run build`를 돌린다. 패키지를 아직 받지 않았거나 `package.json`이 바뀌었으면 `npm ci`를 먼저 돌린다. 화면 아래쪽 줄의 "화면 빌드"에 지금 보는 묶음의 버전과 커밋이 나온다.
- `--examples`는 예시 시나리오 가운데 작업 공간에 실행이 없는 것을 실행해 둔다.
- `--open`은 브라우저를 연다.
- `--workspace DIR`로 작업 공간을 고른다(기본 `./workspace`). `--port`, `--host`도 있다. `--host`를 `127.0.0.1` 밖으로 바꾸면 인증이 없다는 경고가 나온다.
- `mwd-sim serve out/bench_rotary out/`처럼 실행 디렉터리(또는 그것들이 든 디렉터리)를 주면 읽기 전용으로 목록에 넣는다. `mwd-sim run`으로 만들어 둔 결과를 볼 때 쓴다.

화면 없이 쓰려면 `pip install -e .`만으로 충분하다(§9의 명령 줄).

### 1.3 작업 공간

서버는 작업 공간 밖의 파일을 읽거나 쓰지 않는다.

```text
workspace/
├─ runs/<run_id>/       실행: log/, truth/, scenario.yaml, manifest.json (있으면 prediction/)
├─ scenarios/           화면에서 저장한 시나리오. 직접 넣어도 프리셋 목록에 나온다
└─ compare/             전략 비교의 결과
```

## 2. 화면

위쪽 메뉴에 다섯 화면이 있다. 화면은 계산하지 않는다. 값은 모두 서버가 패키지의 함수로 계산해 보낸다.

### 2.1 실행 목록

![실행 목록](images/ui_runs.png)

- 작업 공간의 실행이 한 줄씩 나온다: 이름, 종류(시뮬레이션, 수동 조작, 가져온 로그), 엔진, 공 수, 시간 로그와 정답이 있는지.
- 줄을 누르면 보기 화면이 열린다. "내려받기"는 실행 디렉터리 전체(`log/`, `truth/`, `scenario.yaml`, `manifest.json`)를 zip으로 받는다. 작업 공간의 실행은 지울 수 있고, 읽기 전용으로 넣은 실행은 지울 수 없다.
- "로그 가져오기"는 §6에서 다룬다.

### 2.2 보기

![깊이 로그](images/ui_viewer_depth.png)

- 위쪽 줄에서 공을 고른다. 왼쪽이 3차원 화면, 오른쪽이 로그 트랙, 아래가 구간 상세다.
- 선의 뜻은 그림과 같다: 점선은 명령, 파란 선은 측정값, 검은 선은 정답이다.
- 바퀴로 확대하고 끌어서 옮긴다. 두 번 누르면 전체가 보인다. 구간을 누르면 그 구간의 값과 종류(센서, 환산, 명령), 설정판, 공구, 교정, 세워진 품질 비트가 아래에 나온다.
- "정답"을 끄면 화면이 정답을 다시 받지 않는다. 암종 띠와 검은 선이 사라지고, 서버도 정답 값을 보내지 않는다. 가져온 로그에는 정답이 없어 이 단추가 꺼져 있다.

  ![정답을 끈 화면](images/ui_viewer_no_truth.png)

- "축"을 "시간"으로 바꾸면 시간 로그가 나온다(시간 영역 엔진의 실행과 가져온 시간 로그). 위에서부터 사건, 운전 상태, 깊이, 채널 순서다. "재생"을 누르면 기록을 시간 순서로 다시 보여 준다. 속도를 바꿀 수 있다.

  ![시간 로그](images/ui_viewer_time.png)

- "3차원"을 켜면 공의 궤적과 암반 단면이 나온다. 공의 색(신규 관입률 등)과 단면의 위치를 고를 수 있다. 암반은 정답 자료이므로 정답을 켰을 때만 나온다.

  ![3차원 보기](images/ui_viewer_3d.png)

- "예측"은 실행에 `prediction/` 표가 있을 때 켤 수 있다(§10).

### 2.3 시나리오

![시나리오](images/ui_scenario.png)

- 프리셋을 골라 시작한다. 저장소의 `scenarios/`와 작업 공간의 `scenarios/`에 있는 파일이 목록에 나온다.
- "폼" 탭에서 지질(격자, 암종 단위, 층 순서, 구조), 장비와 제어(프로파일, 공구, 제어 모드, 설정값), 패턴, 엔진과 기록, 시드를 고친다. 폼에 없는 필드는 "YAML" 탭에서 고친다. 폼에서 고치면 YAML의 주석은 사라진다.
- 고칠 때마다 서버가 검증한다. 틀린 값은 그 입력 옆에 이유가 붙고, 문제가 있으면 "실행" 단추가 꺼진다. 설정값이 장비·공구·현장 한계 밖이면 어긴 한계의 값과 출처가 나온다.

  ![한계 밖의 설정값](images/ui_scenario_limit.png)

- 오른쪽의 "지질 미리보기"는 지금 설정으로 만든 암반의 단면이다. "운전 한계"는 설정값의 허용 범위다.
- "저장"은 작업 공간의 `scenarios/`에 YAML로 저장한다. "실행"은 서버에서 실행하고, 끝나면 보기 화면을 연다.
- 실행 목록에서 실행을 내려받으면 그 안에 `scenario.yaml`(기본값을 채운 실행 시나리오)이 있다. 그 파일을 `mwd-sim run`으로 실행하면 같은 CSV가 나온다.

### 2.4 수동 조작

![수동 조작](images/ui_manual.png)

시간 영역 시나리오의 공을 직접 뚫는다. §7에서 다룬다.

### 2.5 전략 비교

![전략 비교](images/ui_compare.png)

같은 암반에서 설정 몇 개만 바꾼 변형을 실행해 운전 지표를 나란히 놓는다. §8에서 다룬다.

## 3. 시나리오 만들기

시나리오는 YAML 파일 하나다. 예시를 복사해 고치는 것이 가장 빠르다.
여기서는 새 지질과, 프로파일 없는 장비 설정판을 가진 시나리오를 처음부터 만든다.
키의 전체 목록은 [ARCHITECTURE.md](ARCHITECTURE.md) §9에 있다.

아래 내용을 작업 공간의 `scenarios/my_quarry.yaml`로 저장한다(서버를 띄운 적이 없으면 `mkdir -p workspace/scenarios`).

```yaml
# 석회암 채석장 벤치(가상): 풍화대 아래 석회암, 가파른 파쇄대 하나
schema_version: 2
name: my_quarry
seeds: {geology: 7, operation: 8, sensor: 9}

geology:
  grid:
    origin_m: [0, 0, 0]
    size_m: [40, 30, 12]          # 벤치 상면 고도 12 m
    cell_m: [1.0, 1.0, 0.25]
  units:
    weathered: {class: soft,   ucs_mean_mpa: 35,  ucs_cv: 0.30, abrasivity: 0.15, fracture_index: 0.30}
    limestone: {class: medium, ucs_mean_mpa: 95,  ucs_cv: 0.15, abrasivity: 0.25, fracture_index: 0.05}
  layering:
    ref_point_m: [20, 15]
    dip_deg: 3
    dip_dir_deg: 180
    undulation_m: 0.3
    undulation_corr_len_m: 10
    sequence:                     # 위에서 아래로
      - {unit: weathered, thickness_m: 2.5}
      - {unit: limestone}         # 영역 바닥까지
  ucs_field:
    corr_len_m: [8, 8, 1.5]
  features:
    - type: fracture_zone         # 파쇄대: 강도가 떨어지고 균열이 많다
      point_m: [24, 15, 6]
      strike_deg: 0
      dip_deg: 70
      thickness_m: 1.2
      ucs_factor: 0.5
      fracture_index: 0.7

equipment:
  - config_id: Q1-A               # 프로파일 없는 설정판: 한계와 가정값을 여기에 적는다
    rig_id: Q1
    method: ROTARY
    tool: {bit_d_mm: 165, bit_type: tricone}   # 공구 표에 없는 공구: 지름만 적는다
    control: {feed_force_kn: 80, rpm: 85}
    limits:
      feed_force_max_kn: 140
      rpm_max: 120
      torque_max_nm: 6000
    string: {rod_length_m: 9.0}

pattern:
  type: bench_grid
  first_collar_m: [8.0, 6.0, 12.0]
  rows: 2
  cols: 4
  burden_m: 4.0
  spacing_m: 4.5
  hole_length_m: 10.0

logging:
  depth_interval_m: 0.1
```

검증하고, 한계 영역을 보고, 실행한다.

```bash
mwd-sim validate workspace/scenarios/my_quarry.yaml
mwd-sim equipment --scenario workspace/scenarios/my_quarry.yaml
mwd-sim run workspace/scenarios/my_quarry.yaml --out out/my_quarry
mwd-sim check out/my_quarry
```

```text
OK my_quarry: grid 40x30x48 cells, pattern bench_grid, equipment Q1-A (ROTARY)
Q1-A: ROTARY, profile -, tool -, bit 165 mm
  feed force  min -
              max 140 kN (scenario)
  ...
my_quarry (seed 7): 8 holes, 800 intervals in 0.1 s
result: 0 error(s), 2 warning(s)
```

화면에서는 "시나리오"의 프리셋 목록에 `my_quarry`가 나온다(서버를 다시 띄울 필요는 없다). 골라서 "실행"을 누르면 보기 화면이 열린다.
`out/my_quarry/plots/`에는 단면도와 공별 로그 그림이 있다.

고쳐 볼 것:

- `control.feed_force_kn`을 150으로 올리면 검증이 `limits.feed_force_max_kn`(140 kN, 출처 scenario)을 넘는다고 알린다.
- `features`의 파쇄대를 지우거나 `thickness_m`을 바꾸면 그 공들의 천공속도가 달라진다.
- 시간 영역 엔진으로 바꾸려면 `engine: {kind: time_domain}`을 더한다. 공이 많으면 오래 걸리므로 `pattern`의 공 수를 줄인다(`scenarios/bench_rotary_time.yaml` 참고).

## 4. 지질 프리셋 추가

지질 프리셋은 따로 있는 파일이 아니라 시나리오의 `geology` 절이다.
새 지질을 프리셋으로 두려면 그 지질을 가진 시나리오를 프리셋 디렉터리에 둔다.

- 자기 작업 공간에만 둘 때: `workspace/scenarios/<이름>.yaml`. 화면의 "저장"이 하는 일과 같다.
- 저장소의 예시로 둘 때: `scenarios/<이름>.yaml`. 첫 줄의 주석이 목록의 설명이 된다.

§3의 `my_quarry.yaml`이 그 예다. 지질 절에서 정하는 것:

| 키 | 내용 |
|---|---|
| `grid` | 영역의 원점, 크기, 칸 크기(동, 북, 높이). 공이 모두 이 안에 있어야 한다 |
| `units` | 암종 단위: 등급(`soft`, `medium`, `hard`), 평균 강도와 변동계수, 마모도, 균열 지수 |
| `layering` | 층 순서(위에서 아래로)와 두께, 경사와 경사 방향, 경계면의 기복 |
| `ucs_field` | 강도 변동의 상관 길이 |
| `features` | 파쇄대(`fracture_zone`), 공동(`void`), 유한 절리면(`joint`), 얇은 층(`thin_layer`). 뒤의 둘은 시간 영역 엔진에서만 쓴다 |

화면의 "지질 미리보기"로 단면을 보면서 고칠 수 있다. 값은 모두 가상값으로 만든다. 실제 현장의 지질 자료는 저장소에 넣지 않는다.

## 5. 장비 설정판과 프로파일

설정판(`equipment[]`의 한 항목)은 한 실행에서 쓰는 구성이고, 프로파일은 기종의 공개 제원이다([EQUIPMENT.md](EQUIPMENT.md)).

### 5.1 프로파일 없이 (공개 수치가 없을 때)

§3의 `Q1-A`처럼 `profile`을 쓰지 않고 한계와 가정값을 시나리오에 적는다.

- `limits`: 현장에서 허용하는 한계(`feed_force_max_kn`, `rpm_max`, `torque_max_nm`, `feed_speed_max_m_per_min`, `percussion_pressure_max_bar`). 프로파일이 없으면 이것이 한계 영역이 된다. 토크 한계는 꼭 있어야 한다.
- `assumed`: 제원표에 없어 가정하는 값(피드 실린더 면적, 모터 배제용적, 효율 등)을 바꾼다. 주지 않으면 방식별 기본값(`equipment/assumed_defaults.yaml`)을 쓴다. 어느 쪽이든 출력의 `log/rig_config/<config_id>.yaml`에 `assumed`로 표시된다.
- `actual`: 실제값만 바꾼다. 공칭값과 실제값이 어긋난 상황(교정 오차)을 만들 때 쓴다.
- 탑해머와 DTH는 `control.percussion_pressure_bar`가 필요하다. 탑해머에 프로파일이 없으면 `assumed.impact`에 정격점을 준다.

`mwd-sim equipment --scenario FILE`로 설정판마다 한계의 값과 출처, 가정값의 수를 확인한다.

### 5.2 프로파일을 더할 때 (공개 수치와 출처가 있을 때)

제작사가 공개한 제원표가 있고 그 출처를 적을 수 있을 때만 더한다. 표 전체를 옮기지 않고 필요한 값만 넣는다.

1. 원문을 `refs/`에 두고([SOURCES.md](SOURCES.md)에 출처 기호를 더한다) 쪽 번호를 확인한다. `refs/`는 커밋하지 않는다.
2. `src/mwd_sim/data/equipment.csv`에 행을 더한다. 열은 `profile, method, hole_min_mm, hole_max_mm, feed_or_pulldown_kN, rpm_max, torque_Nm, impact_kW, impact_Hz, impact_max_bar, air_m3_min, air_bar, source, notes`다. 값이 없으면 비운다. `source`에 출처 기호와 쪽을 적는다.
3. 선택 모터는 `data/motor_options.csv`에, 공구의 권장 영역은 `data/tools.csv`에 같은 방식으로 더한다.
4. `tests/test_reference_data.py`에 원문과 대조한 값을 더한다.
5. 시나리오에서 `profile: <이름>`으로 쓴다. `mwd-sim equipment --profile <이름>`으로 읽힌 값을 확인한다.

제원표에 없는 값을 프로파일에 채워 넣지 않는다. 그런 값은 설정판의 `assumed`에 둔다.
실제 기종의 제어 알고리즘과 보호 설정값은 넣지 않는다. 제어기의 계수는 모의시험용 일반형이다.

## 6. 로그 가져오기

현장 단위의 CSV를 계약 형식으로 바꿔 시뮬레이터의 출력과 같은 화면에서 본다.
열과 단위의 대응은 대응표(YAML)에 적는다. 형식은 [DATA_CONTRACT.md](DATA_CONTRACT.md) §10에, 예시는 `examples/import/`에 있다.

깊이 로그(구간 하나가 한 줄):

```yaml
name: example_import
read: {delimiter: ";"}
fixed: {config_id: RIG-A}          # 모든 줄에 같은 값
columns:
  hole_id: "Hole"
  rop_m_s: {source: "Pen. rate [m/min]", scale: 0.016666666666666666}
  p_feed_A: {source: "Feed pressure [bar]", scale: 1.0e5}
  rpm: "Rotation speed [rpm]"
depth: {source: "Depth [m]", position: end, interval_m: 0.1}
rig_config: {method: ROTARY, bit_d_nominal_m: 0.251, flushing: air}
```

- 저장값 = 원본 값 × `scale` + `offset`이고, 채널 사전(`data/channels.csv`)의 단위로 맞춘다. 게이지압으로 기록한 절대압 채널에는 `pressure: gauge`를 적는다.
- 시간 로그(표본 하나가 한 줄)는 `table: sample`로 적고, 시각 열과 깊이 열, `sample.depth_interval_m`을 준다(`examples/import/mapping_time.yaml`). 깊이 로그는 로거와 같은 규칙으로 시간 로그에서 만든다.

```bash
mwd-sim import-csv examples/import/vendor_log.csv --mapping examples/import/mapping.yaml --out out/import_example
mwd-sim import-csv examples/import/vendor_time_log.csv --mapping examples/import/mapping_time.yaml --out out/import_time
mwd-sim check out/import_example
```

화면에서는 실행 목록의 "로그 가져오기"로 CSV와 대응표를 올린다.
검사에서 오류가 나오면(예: 단위가 틀려 값이 채널의 범위를 벗어남) 실행을 만들지 않고 오류를 보여 준다. 그래도 넣으려면 "그래도 가져오기"를 누른다.

![가져오기 오류](images/ui_import.png)

가져온 로그에는 정답이 없다. 화면은 그 상태를 정상으로 다루고, 정답 단추만 꺼진다.
가져온 시간 로그는 시뮬레이터의 시간 로그와 같이 재생된다.

![가져온 시간 로그의 재생](images/ui_import_replay.png)

실제 현장의 로그는 저장소에 커밋하지 않는다. 작업 공간(`workspace/`)과 `out/`은 저장소에 들어가지 않는다.

## 7. 수동 조작과 기록 재생

"수동 조작"에서 시간 영역 시나리오를 고르고 "세션 열기"를 누른다.

- "시작"을 누르면 서버가 계산을 시작하고 계측값을 보낸다. "일시정지"와 배속이 있다.
- 조작: 제어 모드(정피드, 정관입률, 회전압 연동 피드)와 설정값(피드 압력, 회전수, 타격 압력, 목표 천공속도)을 바꾸고, "세척만", "정지", "재진입", "중단"을 명령한다. 명령은 서버가 받아 다음 계산 걸음에 적용하고, 받았는지 버렸는지를 "사건과 명령"에 보인다.
- 설정값이 한계 영역 밖이면 서버가 받지 않는다.
- "정답 보기"를 끄고 세션을 열면 운전자가 실제로 볼 수 있는 계측값만 온다. 서버가 암반과 실제 공저를 보내지 않는다.

  ![정답 보기를 끈 세션](images/ui_manual_no_truth.png)

- 공 하나가 끝나면 "다음 공"으로 넘어간다. "끝내고 저장"을 누르면 실행으로 저장되고 보기 화면이 열린다. 끝낸 뒤의 보기 화면에서는 정답을 볼 수 있다.
- 준 명령은 저장된 실행의 `scenario.yaml`에 시각과 함께 남는다(`operation.commands`). 그 파일을 `mwd-sim run`으로 다시 실행하면 같은 CSV가 나온다.

기록 재생은 보기 화면에서 한다. 축을 "시간"으로 바꾸고 "재생"을 누른다.
시뮬레이터의 시간 로그, 수동 조작으로 만든 실행, 가져온 시간 로그가 모두 같은 방식으로 재생된다.

## 8. 전략 비교

"전략 비교"에서 기준 시나리오를 고르고 변형을 더한다. 변형 하나는 바꿀 값의 목록이다.
경로는 점으로 잇는다(`equipment.0.control.rpm`). 예시 구성은 `scenarios/compare/bench_modes.yaml`에 있고 화면의 "예시"에서 고를 수 있다.

```yaml
name: bench_modes
base: bench_rotary_time            # 프리셋 이름
variants:
  - name: const_rop
    changes:
      equipment.0.control.mode: const_rop
      equipment.0.control.rop_m_per_min: 0.8
  - name: rot_pressure_feed
    changes:
      equipment.0.control.mode: rot_pressure_feed
      equipment.0.control.rot_pressure_bar: 90
```

- 변형은 지질, 패턴, 시드를 바꿀 수 없다. 그래서 모든 변형이 같은 암반의 같은 공을 뚫는다.
- 결과는 변형별 운전 지표다: 신규 굴진, 총 시간과 굴진 시간, 생산성, 에너지, 비트 교체, 로드 교체, 한계 도달과 재밍 방지 횟수, 세척·정지·재진입, 깨끗한 구간의 비율. 값은 `report/kpi.py`가 측정 자료에서 계산한다. 마모 지표만 정답 자료로 계산하고, "정답(마모) 포함"을 켰을 때만 나온다.
- 아래쪽에서 공을 골라 변형들의 로그를 겹쳐 본다.
- 변형의 실행은 실행 목록에 `<비교 이름>-<변형 이름>`으로 남는다.

지표는 운전의 비교다. 암반 물성을 추정하거나 발파를 설계하지 않는다.

## 9. 명령 줄

```bash
mwd-sim presets                                   # 예시 시나리오 목록
mwd-sim validate FILE                             # 스키마와 장비 한계 검사
mwd-sim run FILE --out DIR [--seed N] [--no-plots]
mwd-sim check DIR                                 # 데이터 계약 검사와 품질 비트 집계
mwd-sim equipment [--profile NAME | --scenario FILE]
mwd-sim import-csv CSV --mapping MAP.yaml --out DIR
mwd-sim bundle SPEC.yaml --out DIR                # 데이터셋 묶음
mwd-sim serve [DIR ...] [--workspace DIR] [--build] [--examples] [--open]
```

### 9.1 묶음

묶음은 한 시나리오를 시드, 장비, 기록 설정을 바꿔 여러 번 실행하고, 공을 어느 분할에 넣을지 적은 목록을 함께 쓴다.

```bash
mwd-sim bundle scenarios/bundles/T12_holdout.yaml --out out/T12
```

```yaml
name: T12_holdout
base: ../bench_rotary.yaml             # 명세 파일에서 본 경로
patch: {pattern.rows: 2, pattern.cols: 6}   # 모든 변형에 넣는 변경
variants:
  seeds: {geology: [11, 12, 13]}       # 지질 시드 하나가 벤치 하나
  equipment:
    - {label: tool_a, patch: {}}
    - label: tool_b
      patch: {equipment.0.tool.id: RR_200-229_X60S60, equipment.1.tool.id: RR_200-229_X60S60}
split:
  group_by: bench                      # bench 또는 hole
  fractions: {train: 0.34, val: 0.33, test: 0.33}
  holdout:
    - {name: ood_tool, by: tool, values: [RR_200-229_X60S60]}
    - {name: ood_rock, by: unit, values: [soft], min_fraction: 0.05}
  seed: 0
```

```text
out/T12/
├─ bundle.yaml       기본값을 채운 명세
├─ variants.csv      변형마다 한 줄: 시드, 장비와 기록 변형의 이름
├─ splits.csv        (변형, 공)마다 한 줄: 현장, 벤치, 분할, 따로 둔 이유
└─ runs/<variant_id>/  변형마다 실행 하나(log/, truth/)
```

- 한 공은 한 분할에만 있다. `group_by: bench`이면 한 벤치의 공이 모두 같은 분할에 있다.
- `holdout`에 걸린 공은 그 이름의 분할로 따로 둔다. `by: tool`은 공구로, `by: unit`은 그 암상을 지난 길이의 비율로 판정한다.
- `splits.csv`는 정답 자료로 만든 표다. 측정 자료(`log/`)에 넣지 않는다.
- 같은 명세는 바이트 단위로 같은 묶음을 만든다. 구성과 판정 기준은 [SCENARIOS.md](SCENARIOS.md) §2.3에 있다.

## 10. 저장소 밖 도구의 `prediction` 표

이 저장소는 로그에서 암반 물성을 추정하지 않는다.
밖의 도구가 낸 값을 측정값이나 정답과 겹쳐 보려면, 그 도구가 [DATA_CONTRACT.md](DATA_CONTRACT.md) §3.9의 형식으로 CSV를 써서 실행 디렉터리의 `prediction/`에 둔다.

```text
workspace/runs/<run_id>/prediction/my_tool.csv
```

```csv
model_id,hole_id,pass_id,from_md_m,to_md_m,target,value,lower,upper
my_tool,H001,1,0.0,0.5,ucs_MPa,80.0,70.0,95.0
my_tool,H001,1,0.5,1.0,ucs_MPa,,,
```

- `target`이 측정 채널이나 정답 열의 이름과 같으면 화면이 그 트랙에 겹쳐 그린다. 값을 내지 않은 구간은 `value`를 비운다.
- 파일은 몇 개든 둘 수 있다. 구간이 `interval`의 구간과 같을 필요는 없다.
- 보기 화면에서 "예측"을 켠다. `mwd-sim check`는 형식(열, 형, 키 중복, 공 이름)만 본다.
- 시뮬레이터는 이 표를 만들지 않고 값을 평가하지도 않는다.

## 11. 문제가 생기면

| 증상 | 확인할 것 |
|---|---|
| `/`에 "화면 묶음이 없습니다"가 나온다 | `mwd-sim serve --build`로 띄우거나 `web/`에서 `npm ci && npm run build` |
| `mwd-sim serve`가 웹 패키지가 없다고 한다 | `pip install -e ".[web]"` |
| 검증이 설정값이 한계 밖이라고 한다 | `mwd-sim equipment --scenario FILE`로 한계와 출처를 본다 |
| 가져온 로그에 오류가 많다 | 대응표의 `scale`과 단위, `pressure: gauge`를 확인한다. `mwd-sim check DIR` |
| 시간 영역 실행이 오래 걸린다 | 공 수를 줄인다. 준정적 엔진은 공 수백 개를 1초 안에 계산한다 |
| 수동 조작 세션이 닫혔다 | 오래 비워 두면 서버가 닫는다. "새 세션"으로 다시 연다 |
