# 아키텍처

설계 기준은 연구 키트 v1.0 「광산 천공 MWD 기반 암반물성 평가와 특성화 시뮬레이터 — 기술 배경과 구현 요구사항」이다.
이 문서는 그 가운데 이 저장소가 맡는 부분의 구조를 정한다. Phase 1에서 구현한 엔진의 구현 기준은 [v0/ARCHITECTURE.md](v0/ARCHITECTURE.md)에 있다.

관련 문서: [물리 모형](PHYSICS.md), [데이터 계약](DATA_CONTRACT.md), [장비 프로파일과 공구](EQUIPMENT.md), [가상 실험](SCENARIOS.md), [출처](SOURCES.md), [개발 단계](ROADMAP.md).

## 1. 범위

설계 기준안은 천공 기록 하나를 다섯 모듈이 공유하는 구조를 둔다.

| 모듈 | 입력 → 출력 | 이 저장소 |
|---|---|---|
| ① 장비 운전 | 조작 명령, 모드, 로드 구성 → 힘·회전·타격·유량과 상태 전이 | 포함 |
| ② 암반–비트 상호작용 | 비트 위치, 암반장, 전달 에너지 → 굴진, 토크, 암분, 마모 | 포함 |
| ③ MWD 계측 | 연속 물리량 → 시간 로그, 깊이 로그, 결측, 품질 비트 | 포함 |
| ④ 해석·역산 | 계측값, 장비 이력 → 암반 물성 추정 | 범위 밖 |
| ⑤ 공간 모델·훈련 | 공 궤적, 추정값, 사건 → 단면·블록·운전 재생 | 재생과 표시만 포함. 추정값의 공간 모델은 범위 밖 |

```
운전자·계획 → 제어기 → 유압·공압·전동 구동 → 로드·해머 → 비트 ↔ 암반장
                ↑             ↓                  ↓       ↓
                └── 지연된 피드백 ── 센서        배출 ← 암분
                                    ↓
                             로거 → 품질 판정 → log/   (여기까지가 이 저장소)
```

④와 ⑤의 추정 부분은 `log/`를 읽는 별도 도구의 몫이다. 이 저장소는 그 도구가 결과를 돌려줄 표의 형식(`prediction`)만 정한다.

## 2. 설계 원칙

- 정방향은 지질을 알고 계측값을 만든다. 측정 자료(`log/`)에는 실제 로거에서 얻을 수 있는 정보만 두고, 실제 암반 물성·실제 비트 축력·절리 통과 여부는 정답 자료(`truth/`)에 둔다.
- 측정 자료의 형식은 실제 로그와 같게 한다. 실제 로그를 같은 형식으로 가져오면 같은 검사기와 화면을 쓴다.
- 정방향 모형을 두 계열(`simple_v0`, `kit_v1`)로 유지한다. 한 모형으로 만든 자료를 같은 식으로 되짚은 결과는 단위시험에만 쓸 수 있다.
- 문헌과 제원표에서 온 값, 설계 기준안이 제안한 모형, 이 저장소가 가정한 값을 구분해 적는다([PHYSICS.md](PHYSICS.md) §14).
- 실제 기종의 제어 알고리즘과 보호 설정값을 만들어 내지 않는다. 제어는 모의시험용 일반형이다.
- 물리 계산은 파이썬 패키지 `mwd_sim` 한 곳에만 둔다. CLI, 웹 백엔드, 노트북이 같은 함수를 부른다.
- 시나리오 파일 하나가 실행 전체를 정한다. 같은 시나리오와 시드는 같은 결과를 낸다.

## 3. 계층

```
기준 자료(data/)            시나리오(YAML)
 채널 사전, 장비 프로파일,        │
 공구 표, 품질 비트, 상태         ▼
        │                  설정 검증(config)
        ▼                        │
 장비 설정판(equipment) ◀────────┤
        │                        ▼
        │                 암반장·절리(geology) ──▶ 공 배치·궤적(pattern, trajectory)
        ▼                                                   │
 ┌──────────────────────── 엔진(engine) ◀──────────────────┘
 │  준정적(L0) 또는 시간 영역(L1)
 │   ├─ 역학(mechanics): 축력, 회전, 타격 전달, 공압, 암분, 마모
 │   ├─ 상호작용(interaction): simple_v0, kit_v1
 │   └─ 제어(control): 상태기계, 제어 모드          ← L1만
 ▼
 계측(measurement): 센서, 로거, 품질 판정
 ▼
 계약(contract): 기록기 → log/ , truth/      검사기 · 가져오기
 ▼
 그림(io/plots) · 화면(api, web)
```

## 4. 엔진 두 가지

| | 준정적 엔진 (L0) | 시간 영역 엔진 (L1) |
|---|---|---|
| 계산 축 | 심도 | 시간 |
| 상태 | 공 사이로 넘기는 마모와 시각 | 비트 위치, 공저, 회전수, 구동 출력, 잔류 암분, 마모, 제어기 상태 |
| 제어 | 설정값과 완만한 변동 | 상태기계, 제어 모드, 포화, 지연 |
| 표현하지 못하는 것 | 접촉 소실, 재진입, 세척만 하는 구간, 끼임 대응, 센서 지연 | 타격 하나하나의 파형 |
| 출력 | 깊이 로그, 사건 | 시간 로그, 깊이 로그, 사건 |
| 용도 | 대량 자료 생성, 회귀 기준 | 운전 재현, 수동 조작, 사건 실험 |
| 구현 | Phase 1에서 구현. Phase 2에서 계약과 모형을 맞춤 | Phase 3에서 구현(`kit_v1`만) |

두 엔진은 암반장, 궤적, 장비 설정판, 상호작용 모형, 계약 기록기를 함께 쓴다.

- 엔진은 시나리오의 `engine.kind`로 고른다(`quasi_static`이 기본값). 지질 생성, 공 목록, 시드 나누기, 결과 표 조립은 `engine/run.py`에 있고 두 엔진이 같이 쓴다.
- 시간 영역 엔진은 `kit_v1`만 계산한다. `simple_v0`를 고르면 구성 오류다.
- 시간 영역에서만 뜻이 있는 설정(운전 조작, 유한 절리와 얇은 층, 공급·배출·계측 고장 주입, `const_feed_force` 밖의 제어 모드, 센서 사슬 값, 시간 영역 가정값)을 준정적 엔진에 주면 구성 오류다. 시간 로그(`log_mode: time+depth`)는 시간 영역 엔진에서만 쓴다.
- 준정적 엔진의 출력은 Phase 2와 바이트 단위로 같다. 시간 영역 엔진을 더하면서 바꾸지 않았다.

## 5. 시간 영역 엔진의 한 걸음

```
for 걸음 in 공 하나의 시계(dt_s):
    제어 주기(control_dt_s)이면 센서 사슬의 출력으로 상태기계와 제어기를 갱신한다  (식 K1)
    구동 출력을 명령 쪽으로 1차 지연시키고 공압 운전점과 귀환 유속을 구한다        (식 H6, D1~D9)
    공저 심도에서 암반 계수와 지질 구간을 읽는다. 개구와 공동은 공저를 끝으로 옮긴다  (식 G3, G4)
    타격 전달과 접촉 효율을 구한다                                              (식 W2, W3, D8)
    접촉력과 공저 전진을 함께 푼다                                              (식 A6)
    요구 토크로 회전 속도를 갱신한다                                            (식 H7)
    암분과 마모를 전진시킨다                                                    (식 C1~C8)
    정답 쪽 값을 적산하고 센서 사슬을 한 걸음 전진시킨다
    표본 주기가 차면 표본을 쓰고, 깊이 구간이 닫히면 구간을 쓴다                   (식 L1, L2)
```

- 계산 간격의 기본값은 `dt_s` 0.005초, `control_dt_s` 0.02초다([PHYSICS.md](PHYSICS.md) §11.2). 미리 정한 설계와 구현하면서 정한 것은 [PHASE3.md](PHASE3.md)에 있다.
- 한 걸음을 계산하는 함수(`engine/step.py`의 `step`)는 부동소수 목록 다섯 개(상태, 명령, 암반, 상수, 출력)만 받는다. 설정 객체, 배열 객체, 난수를 읽지 않는다. 필요하면 그대로 컴파일(numba)할 수 있게 하기 위해서다. 지금은 순수 파이썬으로 성능 기준을 지켜서 numba를 쓰지 않는다.
- 공 하나의 실행(`engine/time_domain.py`의 `HoleRun`)이 걸음 함수, 상태기계, 센서 사슬, 로거를 순서대로 부른다. 암반 계수는 공을 시작할 때 심도 방향 배열로 미리 만든다.
- 제어기와 로거는 센서 사슬의 출력만 읽는다. 실제 축력, 실제 공저, 암반 물성은 읽지 않는다.
- 난수는 표본마다 뽑는다. 계산 간격을 바꿔도 뽑는 수와 순서가 같다.
- 접근, 후진, 재진입 중의 이동은 정한 속도의 운동으로 둔다. 로드 연결, 세척만 하는 구간, 정지에서는 공저를 그대로 두고 시간만 보낸다(`idle_step`).
- `HoleRun`은 표본 하나와 깊이 구간 하나가 닫힐 때마다 부르는 콜백(`on_sample`, `on_interval`)과 운전 조작 입력(`command`)을 받는다. 전체 실행(`run_scenario`)은 아직 콜백을 넘기지 않는다. 실행 중에 설정값을 바꾸는 입력과 함께 Phase 4에서 더한다([PHASE4.md](PHASE4.md)).

## 6. 운전 상태

상태 목록과 기록 규칙은 [DATA_CONTRACT.md](DATA_CONTRACT.md) §7에 있다(`data/states.csv`).

- 시뮬레이터의 상태는 제어기가 실제로 가진 상태다. 설정판의 `exports_state`가 거짓이면 측정 자료에 쓰지 않고 정답 자료에만 쓴다.
- `COLLAR`, `DRILL`, `LIMIT`, `REAM`에서만 신규 심도가 늘어난다.
- 진입과 복귀의 임계값과 지속 시간을 따로 둔다(식 K1 아래의 규칙).
- 로드 연결에서는 공저 심도를 유지하고 로드 수, 총 길이, 질량, 연결부를 갱신한다. 첫 로드 길이와 이후 연결 피치가 다를 수 있다.

## 7. 패키지 구조

`있음`은 Phase 3까지 구현한 코드, 숫자는 구현할 단계다.

```
src/mwd_sim/
├─ data/                    # 있음: 기준 자료 표와 load_table
├─ units.py                 # 있음: SI 환산, rad/s, 게이지압·절대압
├─ conventions.py           # 있음: 경사 θ, 방위, ENU, 접선 벡터(식 T1)
├─ config.py                # 있음: 스키마 2판과 1판 변환
├─ equipment/               # 있음
│  ├─ profiles.py           #    프로파일 적재
│  ├─ tools.py              #    공구 표, 보간
│  ├─ rig_config.py         #    장비 설정판(config_id), 한계 영역 검사
│  └─ assumed_defaults.yaml #    제원표에 없는 값의 기본 가정값
├─ geology/                 # 있음: 격자, 층, 강도장, 파쇄대, 공동, 가상 시험값(labels.py)
│  └─ joints.py             #    유한 절리면, 얇은 층, 개구(해석 형상, 식 G3·G4)
├─ trajectory/              # 있음
│  ├─ plan.py               #    계획 궤적, survey 표, 실제·실측 궤적 붙이기
│  ├─ curvature.py          #    최소곡률(식 T2), 궤적 위의 점과 접선
│  └─ deviation.py          #    공구 방향 오차와 휨, 실측 측점
├─ mechanics/               # 있음
│  ├─ axial.py              #    식 A1~A6
│  ├─ impact.py             #    식 W1~W5
│  ├─ rotation.py           #    식 H1~H7
│  ├─ pneumatics.py         #    식 D1~D9, 운전점
│  └─ cuttings.py           #    식 C1~C8
├─ interaction/             # 있음
│  ├─ base.py               #    모형 인터페이스
│  ├─ simple_v0.py          #    식 R1~R4, P1~P5
│  ├─ rotary_kit_v1.py      #    식 M1
│  ├─ percussive_kit_v1.py  #    식 M2, M3
│  ├─ rock_map.py           #    암반 물성 → 모형 계수(§9.3)
│  ├─ energy.py             #    식 S1~S5
│  └─ kernel.py             #    식 M1~M3의 부동소수 판(시간 영역 엔진용)
├─ control/                 # 있음
│  ├─ state_machine.py      #    운전 상태, 사건, 끼임 대응, 운전 조작
│  ├─ modes.py              #    제어 모드 네 가지(식 K1)
│  └─ pi.py                 #    되감기 방지가 있는 PI 제어기
├─ engine/
│  ├─ quasi_static.py       # 있음: 공 하나의 걸음 계산, 구간 집계, 전체 실행
│  ├─ run.py                # 있음: 전체 실행(지질, 공 목록, 시드, 결과 표). 두 엔진이 함께 씀
│  ├─ controls.py           # 있음: 명령 생성(운전 변동, 공구부)
│  ├─ effects.py            # 있음: 파쇄·공동, simple_v0 마모, 로드 교체
│  ├─ time_domain.py        # 있음: 공 하나의 시간 실행
│  └─ step.py               # 있음: 한 걸음 계산(부동소수만 쓰는 순수 함수)
├─ measurement/
│  ├─ channels.py           # 있음: 채널 사전, 물리량 → 측정 채널, 환산 채널
│  ├─ quality.py            # 있음: 품질 비트
│  ├─ sensors.py            # 있음: 이득, 잡음, 탈락, 이상값, 센서 사슬(지연, 양자화, 포화, 고장)
│  └─ logger.py             # 있음: 깊이 구간 집계, 시간 로그에서 깊이 로그로(식 L1), 값 반복 규칙
├─ contract/                # 있음
│  ├─ tables.py             #    표 스키마
│  ├─ writer.py, reader.py  #    log/ 와 truth/ 기록, 읽기
│  ├─ check.py              #    검사기
│  └─ importer.py           #    열 대응표로 외부 로그 가져오기
├─ drilling/pattern.py      # 있음: 벤치 격자, 막장 평행공, 부채꼴 장공, 공 목록
├─ io/plots.py              # 있음: 계약 표로 그리는 단면도, 공별 깊이 로그, 공별 시간 로그
├─ cli.py                   # 있음
├─ engine/session.py        # 4: 수동 조작 세션
├─ store.py                 # 4: 작업 공간(실행 디렉터리 목록)
├─ report/                  # 4: 화면에 보낼 자료(view.py), 운전 지표(kpi.py)
├─ dataset/bundle.py        # 4: 실행 묶음과 분할 목록(T12)
├─ api/                     # 4: FastAPI 서버
└─ web/ (저장소 최상위)      # 4: 화면(Vite, React, three.js)
```

Phase 1의 `rigs/`는 `equipment/`와 `interaction/`으로 나눴고, `drilling/`의 조작 변수·효과·로깅 코드는 `engine/`, `mechanics/`, `measurement/`로 옮겼다.

## 8. 핵심 인터페이스

```python
@dataclass(frozen=True)
class RockSamples:
    """Rock properties sampled along a hole (arrays of equal length)."""
    md_m: np.ndarray
    unit_id: np.ndarray
    ucs_pa: np.ndarray
    abrasivity: np.ndarray
    fracture_index: np.ndarray
    is_void: np.ndarray


@dataclass(frozen=True)
class BitLoad:
    """What reaches the bit. SI units, arrays or scalars."""
    wob_n: ArrayLike
    rot_speed_rad_s: ArrayLike
    impact_energy_j: ArrayLike | None   # absorbed energy per blow; None for rotary
    impact_freq_hz: ArrayLike | None


@dataclass(frozen=True)
class ToolState:
    bit_d_m: float
    eta_clear: ArrayLike
    eta_wear: ArrayLike


@dataclass(frozen=True)
class BitResponse:
    rop_m_s: ArrayLike          # new penetration only
    torque_req_nm: ArrayLike
    params: dict[str, ArrayLike]  # model coefficients actually used -> truth
    abrasivity: ArrayLike | None  # relative abrasivity for the wear model (eq. C4)


class InteractionModel(Protocol):
    name: str                                   # "simple_v0" | "kit_v1"
    method: Literal["rotary", "top_hammer", "dth"]

    def respond(self, rock: RockSamples, load: BitLoad, tool: ToolState) -> BitResponse:
        """Pure function: no state, no randomness."""


@dataclass(frozen=True)
class EquipmentProfile:
    """Published limits of one rig and method. None = not published."""
    profile: str
    method: Literal["TH", "DTH", "ROTARY"]
    hole_d_range_m: tuple[float, float]
    feed_force_max_n: float | None
    rot_speed_max_rad_s: float | None
    torque_max_nm: float | None
    impact_power_w: float | None
    impact_freq_hz: float | None
    impact_pressure_max_pa: float | None
    air_flow_m3_s: float | None
    air_pressure_pa: float | None
    source: str
    notes: str


@dataclass(frozen=True)
class Mechanism:
    feed: FeedMechanism           # areas, ratio, efficiency (eq. A1, A2)
    rotation: RotationDrive       # displacement, ratio, efficiencies (eq. H1)
    string: DrillString           # rod length, mass per metre, joints, attenuation
    impact: ImpactSpec | None     # rated point and contact efficiency (eq. W3, W5)
    wear: WearSpec                # eq. C4, C5


@dataclass(frozen=True)
class RigConfig:
    """One configuration version (config_id): nominal values go to log/, actual to truth/."""
    config_id: str
    method: Literal["TH", "DTH", "ROTARY"]
    profile: EquipmentProfile | None
    tool: ToolSpec | None
    bit_d_m: float
    nominal: Mechanism            # what the site knows
    actual: Mechanism             # what the simulator uses
    limits: OperatingLimits       # intersection of rig, tool and site limits
    sensors: dict[str, SensorSpec]
    logger: LoggerSpec            # log mode, depth interval, exports_state, calibrations
    provenance: dict[str, dict]   # source of every value, and whether it is assumed


def run_scenario(cfg: Scenario) -> RunResult: ...        # dispatches on cfg.engine.kind
def write_run(result: RunResult, out_dir: Path) -> None: ...   # log/ and truth/
def check_run(root: Path) -> tuple[RunData, CheckReport]: ...  # works on simulated or imported logs
```

- 엔진은 `BitLoad`를 만들어 `InteractionModel.respond`를 부른다. 준정적 엔진은 공 하나를 배열로, 시간 영역 엔진은 한 걸음씩 부른다.
- 공칭값과 실제값을 나눈다. `RigConfig`에는 현장이 아는 공칭값과, 시뮬레이터만 아는 실제값(효율, 센서 이득·영점·지연)을 함께 두고, 기록기가 각각 `log/`와 `truth/`로 보낸다.
- 난수는 Phase 1과 같이 시나리오 시드의 `SeedSequence`를 용도별 `spawn_key`로 나눈다. 지질, 운전, 센서 시드를 따로 줄 수 있게 한다. 같은 암반장을 다른 장비로 다시 뚫는 실험에 필요하다.

## 9. 시나리오 스키마 2판

Phase 2에서 확정했고 Phase 3에서 시간 영역 엔진의 필드를 더했다. 1판 파일은 읽을 때 2판으로 바꾼다. 전체 필드와 기본값은 `src/mwd_sim/config.py`에 있고, 실행할 때마다 기본값을 채운 `scenario.yaml`을 출력한다.

```yaml
schema_version: 2
name: bench_rotary
seeds: {geology: 42, operation: 1, sensor: 1}
geology: {...}                      # 1판과 같음
equipment:
  - config_id: R1-A
    profile: DR410i_MRH10
    method: ROTARY
    tool: {id: RR_200-229_X30S30, bit_d_mm: 229}
    control: {mode: const_feed_force, feed_force_kn: 140, rpm: 90}
    limits: {torque_max_nm: 12000}  # 현장 허용 한계
    string: {rod_length_m: 10.0}    # 생략하면 한 번에 뚫는다
    assumed: {...}                  # 제원표에 없는 값(공칭)
    actual: {...}                   # 공칭과 다른 실제값 → truth/
    sensors: {gain: {p_rot_in: 1.05}}
pattern: {type: bench_grid, theta_deg: 0, az_deg: 0, ...}
engine: {kind: quasi_static, dz_m: 0.01}   # quasi_static | time_domain
interaction: {model: kit_v1}        # kit_v1 | simple_v0. 모형 계수와 암반 대응 상수도 여기에 둔다
effects: {...}                      # 1판의 효과와 injections(공구 효율 배율)
logging: {depth_interval_m: 0.05}
labels: [{method: ucs_lab, hole_every: 12, spacing_m: 3.0}]   # 가상 독립 시험값(선택)
output: {plots: true}
```

Phase 3에서 더한 필드. `시간`은 시간 영역 엔진에서만 쓰는 것이고, 준정적 엔진에 주면 구성 오류다.

| 위치 | 필드 | 내용 | 엔진 |
|---|---|---|---|
| `engine` | `kind`, `dt_s`, `control_dt_s`, `max_hole_time_s` | 엔진 선택, 계산 간격(기본 0.005초), 제어 주기(기본 0.02초, `dt_s`의 정수배), 공 하나의 시간 상한 | `kind` 밖은 시간 |
| `equipment[].control` | `mode` | `const_feed_force`(기본), `const_rop`, `const_rpm`, `rot_pressure_feed` | 뒤의 세 가지는 시간 |
| | `rop_m_per_min`, `rot_pressure_bar` | `const_rop`과 `rot_pressure_feed`의 목표값 | 시간 |
| | `tuning` | 제어 계수(이득, 임계값, 지속 시간)를 이름별로 덮어쓴다. 기본값은 `assumed_defaults.yaml`의 `control` | 시간 |
| `equipment[].logger` | `log_mode`, `time_rate_hz` | `time+depth`이면 `log/sample.csv`를 쓴다. 준정적 엔진은 깊이 로그만 쓴다 | 시간 |
| `equipment[].sensors` | `offset`, `tau_s`, `delay_s`, `noise_cv`, `range` | 채널별 센서 사슬 값. `range`는 포화 범위(SI) | 시간 |
| `equipment[].assumed`, `actual` | `feed`, `contact`, `rotation`, `string`, `air`, `water`, `cuttings`의 시간 영역 값 | 움직이는 질량, 접촉 강성, 구동 시상수와 처짐, 공벽 토크, 공압, 수세, 암분의 가정값([EQUIPMENT.md](EQUIPMENT.md) §4) | 시간 |
| `operation.actions` | `type`: `flush_only`, `stop`, `abort`, `reenter` | `at_md_m`에서 하는 운전 조작. `hole_id`나 `config_id`로 대상을 좁힌다 | 시간 |
| `geology.features` | `type: joint` | 유한 절리면(`center_m`, `strike_deg`, `dip_deg`, `radius_m`, `aperture_m`, `filling`, `strength_factor`) | 시간 |
| | `type: thin_layer` | 얇은 층(`point_m`, `strike_deg`, `dip_deg`, `thickness_m`, `unit`) | 시간 |
| `geology.units.<이름>` | `density_kg_m3` | 암분 질량에 쓰는 밀도 | 시간 |
| `effects.cuttings` | `enabled` | 암분 잔류와 배출(기본 켬) | 시간 |
| `effects.injections` | `supply_drop`, `water_head`, `clearing_capacity` | 심도 구간의 공급 저하, 수두, 배출 능력 배율 | 시간 |
| | `sensor_frozen`, `depth_jump` | `at_md_m`에서 `duration_s` 동안의 채널 고정, 심도 오프셋 | 시간 |
| `effects.deviation` | `enabled`, `collar_sigma_deg`, `bend_sigma_deg_per_m`, `station_m` | 실제 궤적의 편차(기본 끔) | 둘 다 |
| `survey.measured` | `enabled`, `station_m`, `sigma_deg` | 실측 측점을 `log/survey.csv`에 더한다(기본 끔) | 둘 다 |
| `pattern` | `type: fan` | 부채꼴 장공(`collar_m`, `plane_az_deg`, `plane_tilt_deg`, `angles_deg`, `hole_length_m` 또는 `lengths_m`) | 둘 다 |

- 설정값이 장비 한계, 공구 권장 영역, 현장 허용 영역의 교집합 밖이면 구성 오류다([EQUIPMENT.md](EQUIPMENT.md) §4).
- 스키마에 없는 키는 오류로 처리한다.
- 암종 단위의 모형 계수를 직접 지정하려면 `geology.units.<이름>.coefficients`에 적는다([PHYSICS.md](PHYSICS.md) §9.3).
- `seeds`를 정수 하나(`seed: 42`)로 주면 세 시드에 같은 값을 쓴다.

## 10. 검증 체계

| 층 | 내용 | 위치 |
|---|---|---|
| 기준 계산값 | 설계 기준안의 산술 예제 | `tests/test_kit_v1_vectors.py`, [PHYSICS.md](PHYSICS.md) §13 |
| 기준 자료 | 채널 사전, 프로파일, 공구, 품질 비트, 상태 | `tests/test_reference_data.py` |
| 기준 파일 | T03의 구간별 천공속도 | `tests/data/kit_v1/synthetic_T03.csv` |
| 모형 성질 | 단조성, 한계, 값이 없는 경우의 처리 | 모듈별 테스트 |
| 수지 | 에너지와 질량 잔차, 시간 간격 절반 재실행 | [SCENARIOS.md](SCENARIOS.md) §3 |
| 가상 실험 | T01~T12 | [SCENARIOS.md](SCENARIOS.md) §2, `tests/test_experiments.py`, `tests/test_experiments_time.py` |
| Phase 1 회귀 | 스키마 1판 시나리오의 천공속도 | `tests/test_v0_regression.py`, `tests/data/v0/` |
| 계약 | 표 스키마, 단위, 정답 분리 | `mwd-sim check` |

## 11. CLI

```
mwd-sim run SCENARIO --out DIR [--seed N] [--no-plots]   # 있음: 엔진은 시나리오의 engine.kind로 고른다
mwd-sim validate SCENARIO                                # 있음
mwd-sim presets [--dir DIR]                              # 있음
mwd-sim version                                          # 있음
mwd-sim equipment [--profile NAME] [--scenario FILE]     # 있음: 프로파일과 공구 표 보기, 한계 영역 검사
mwd-sim check LOGDIR [--write] [--all-holes]             # 있음: 계약 검사와 품질 비트 보고(시간 로그 포함)
mwd-sim import-csv FILE --mapping MAP.yaml --out DIR     # 있음: 외부 로그를 계약 형식으로
mwd-sim serve [DIR...] --workspace DIR                   # 4: API와 화면
mwd-sim bundle SPEC.yaml --out DIR                       # 4: 데이터셋 묶음
```

## 12. 성능 예산

| 대상 | 목표 | 잰 값 |
|---|---|---|
| 준정적 엔진, 공 96개(기록 약 3만 건, 0.05 m 간격) | 그림 없이 5초 안 | 약 0.5초 |
| 시간 영역 엔진, 4 m 막장공 1개 | 순수 파이썬으로 실시간보다 빠름 | 0.55초(모사 시간 266초, 5만 3천 걸음, 걸음당 약 10 μs) |
| 시간 영역 엔진, 20 m 벤치공 1개 | 순수 파이썬 1분 안 | 4.0초(모사 시간 2,525초, 50만 5천 걸음, 걸음당 약 8 μs) |

- 잰 값은 Phase 3을 끝낼 때 개발 환경(파이썬 3.13)에서 그림 없이 잰 것이다. 걸음당 시간에는 센서 사슬과 로거가 들어 있다.
- 시간 영역 엔진의 두 기준은 `tests/test_examples_time.py`에서 확인한다.

## 13. 의존성

- 실행: numpy, scipy, pandas, pydantic(v2), pyyaml, typer, matplotlib
- 개발: pytest, ruff
- 선택: numba(시간 영역 엔진 가속). 순수 파이썬으로 성능 기준을 지켜서 Phase 3에서는 넣지 않았다
- Phase 4에서 추가: 선택 사양 `web`(fastapi, uvicorn, python-multipart), 개발용 httpx. 화면은 `web/`의 Node 의존성([PHASE4.md](PHASE4.md) 설계 1)

## 14. 저장소 밖과의 연계

- 해석 도구는 `log/`만 읽는다. `truth/`는 채점할 때만 쓴다.
- 해석 결과는 `prediction` 표 형식으로 돌려받아 화면에서 정답과 겹쳐 본다.
- 실제 광산 자료는 이 저장소에 커밋하지 않는다. `import-csv`로 계약 형식으로 바꿔 저장소 밖에 둔다.
