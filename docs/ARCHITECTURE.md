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
| 구현 | Phase 1에서 구현. Phase 2에서 계약과 모형을 맞춤 | Phase 3 |

두 엔진은 암반장, 궤적, 장비 설정판, 상호작용 모형, 계약 기록기를 함께 쓴다.

## 5. 시간 영역 엔진의 한 걸음

```
for t in 시뮬레이션 시계:
    지연된 센서 값을 읽는다
    제어 주기이면 상태와 명령을 갱신한다
    구동 한계와 유체 수지를 푼다            (식 H5, D1~D4)
    비트 위치에서 암반장과 이전 공저를 읽는다  (식 G3, G4)
    접촉, 회전, 관입을 푼다                 (식 A3~A6, H3, H7, M1~M3)
    공구 위치, 공저, 암분, 마모를 전진시킨다   (식 C1~C5)
    정답 자료를 따로 쓴다
    지연·잡음·양자화를 넣어 센서를 표본한다
    에너지, 체적, 사건을 적산하고 깊이 구간을 닫는다  (식 S4, L1)
```

- 계산 간격의 시작값은 [PHYSICS.md](PHYSICS.md) §11.2에 있다. 걸음 안의 자세한 순서와 미리 정한 설계는 [PHASE3.md](PHASE3.md)에 있다.
- 한 걸음을 계산하는 함수는 부동소수와 배열만 받는 순수 함수로 둔다. 필요하면 그대로 컴파일(numba)할 수 있게 하기 위해서다.
- 닫힌 깊이 구간마다 부르는 콜백을 둔다. 화면과 외부 도구가 여기에 붙는다.

## 6. 운전 상태

상태 목록과 기록 규칙은 [DATA_CONTRACT.md](DATA_CONTRACT.md) §7에 있다(`data/states.csv`).

- 시뮬레이터의 상태는 제어기가 실제로 가진 상태다. 설정판의 `exports_state`가 거짓이면 측정 자료에 쓰지 않고 정답 자료에만 쓴다.
- `COLLAR`, `DRILL`, `LIMIT`, `REAM`에서만 신규 심도가 늘어난다.
- 진입과 복귀의 임계값과 지속 시간을 따로 둔다(식 K1 아래의 규칙).
- 로드 연결에서는 공저 심도를 유지하고 로드 수, 총 길이, 질량, 연결부를 갱신한다. 첫 로드 길이와 이후 연결 피치가 다를 수 있다.

## 7. 패키지 구조

`있음`은 Phase 2까지 구현한 코드, 숫자는 구현할 단계다.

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
│                           #   → 3: 유한 절리, 얇은 층, 추가 물성장
├─ trajectory/plan.py       # 있음: 계획 궤적, survey 표 → 3: 편차, 최소곡률(식 T2)
├─ mechanics/
│  ├─ axial.py              # 있음: 식 A1~A4 → 3: 식 A5, A6
│  ├─ impact.py             # 있음: 식 W1~W5
│  ├─ rotation.py           # 3: 식 H1~H7
│  ├─ pneumatics.py         # 3: 식 D1~D9, 운전점
│  └─ cuttings.py           # 3: 식 C1~C8
├─ interaction/             # 있음
│  ├─ base.py               #    모형 인터페이스
│  ├─ simple_v0.py          #    식 R1~R4, P1~P5
│  ├─ rotary_kit_v1.py      #    식 M1
│  ├─ percussive_kit_v1.py  #    식 M2, M3
│  ├─ rock_map.py           #    암반 물성 → 모형 계수(§9.3)
│  ├─ energy.py             #    식 S1~S5
│  └─ kernel.py             # 3: 식 M1~M3의 부동소수 판(시간 영역 엔진용)
├─ control/                 # 3: 상태기계, 제어 모드(식 K1), 끼임 대응
├─ engine/
│  ├─ quasi_static.py       # 있음: 공 하나의 걸음 계산, 구간 집계, 전체 실행
│  ├─ run.py                # 3: 전체 실행을 quasi_static.py에서 떼어 두 엔진이 함께 씀
│  ├─ controls.py           # 있음: 명령 생성(운전 변동, 공구부)
│  ├─ effects.py            # 있음: 파쇄·공동, simple_v0 마모, 로드 교체
│  ├─ time_domain.py        # 3: 공 하나의 시간 실행
│  └─ step.py               # 3: 한 걸음 계산(부동소수만 쓰는 순수 함수)
├─ measurement/
│  ├─ channels.py           # 있음: 채널 사전, 물리량 → 측정 채널, 환산 채널
│  ├─ quality.py            # 있음: 품질 비트
│  ├─ sensors.py            # 있음: 이득, 잡음, 탈락, 이상값 → 3: 지연, 양자화, 포화, 고장
│  └─ logger.py             # 있음: 깊이 구간 집계 → 3: 시간 로그에서 깊이 로그로(식 L1)
├─ contract/                # 있음
│  ├─ tables.py             #    표 스키마
│  ├─ writer.py, reader.py  #    log/ 와 truth/ 기록, 읽기
│  ├─ check.py              #    검사기
│  └─ importer.py           #    열 대응표로 외부 로그 가져오기
├─ drilling/pattern.py      # 있음: 벤치 격자, 막장 평행공, 공 목록 → 3: 부채꼴 장공
├─ io/plots.py              # 있음: 계약 표로 그리는 단면도와 공별 로그
├─ cli.py                   # 있음
├─ api/                     # 4
└─ web/ (저장소 최상위)      # 4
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

Phase 2에서 확정했다. 1판 파일은 읽을 때 2판으로 바꾼다. 전체 필드와 기본값은 `src/mwd_sim/config.py`에 있고, 실행할 때마다 기본값을 채운 `scenario.yaml`을 출력한다.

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
engine: {kind: quasi_static, dz_m: 0.01}   # time_domain은 Phase 3
interaction: {model: kit_v1}        # kit_v1 | simple_v0. 모형 계수와 암반 대응 상수도 여기에 둔다
effects: {...}                      # 1판의 효과와 injections(공구 효율 배율)
logging: {depth_interval_m: 0.05}
labels: [{method: ucs_lab, hole_every: 12, spacing_m: 3.0}]   # 가상 독립 시험값(선택)
output: {plots: true}
```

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
| 가상 실험 | T01~T12 | [SCENARIOS.md](SCENARIOS.md) §2, `tests/test_experiments.py` |
| Phase 1 회귀 | 스키마 1판 시나리오의 천공속도 | `tests/test_v0_regression.py`, `tests/data/v0/` |
| 계약 | 표 스키마, 단위, 정답 분리 | `mwd-sim check` |

## 11. CLI

```
mwd-sim run SCENARIO --out DIR [--seed N] [--no-plots]   # 있음
mwd-sim validate SCENARIO                                # 있음
mwd-sim presets [--dir DIR]                              # 있음
mwd-sim version                                          # 있음
mwd-sim equipment [--profile NAME] [--scenario FILE]     # 있음: 프로파일과 공구 표 보기, 한계 영역 검사
mwd-sim check LOGDIR [--write] [--all-holes]             # 있음: 계약 검사와 품질 비트 보고
mwd-sim import-csv FILE --mapping MAP.yaml --out DIR     # 있음: 외부 로그를 계약 형식으로
mwd-sim serve                                            # 4
```

## 12. 성능 예산

| 대상 | 목표 |
|---|---|
| 준정적 엔진, 공 96개(기록 약 3만 건, 0.05 m 간격) | 그림 없이 5초 안 |
| 시간 영역 엔진, 4 m 막장공 1개 | 순수 파이썬으로 실시간보다 빠름 |
| 시간 영역 엔진, 20 m 벤치공 1개 | 순수 파이썬 1분 안, 컴파일하면 수 초 |

## 13. 의존성

- 실행: numpy, scipy, pandas, pydantic(v2), pyyaml, typer, matplotlib
- 개발: pytest, ruff
- 선택: numba(시간 영역 엔진 가속, Phase 3)
- Phase 4에서 추가: fastapi, uvicorn

## 14. 저장소 밖과의 연계

- 해석 도구는 `log/`만 읽는다. `truth/`는 채점할 때만 쓴다.
- 해석 결과는 `prediction` 표 형식으로 돌려받아 화면에서 정답과 겹쳐 본다.
- 실제 광산 자료는 이 저장소에 커밋하지 않는다. `import-csv`로 계약 형식으로 바꿔 저장소 밖에 둔다.
