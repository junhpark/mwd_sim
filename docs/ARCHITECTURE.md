# 아키텍처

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

## 3. 디렉터리

```
mwd_sim/
├─ CLAUDE.md
├─ README.md
├─ pyproject.toml
├─ docs/
├─ scenarios/                 # 시나리오 예시(YAML)
├─ src/mwd_sim/
│  ├─ config.py               # 시나리오 스키마(pydantic)와 로더
│  ├─ units.py                # 단위 환산 상수와 함수
│  ├─ geology/
│  │  ├─ grid.py              # RockGrid: 셀 배열, 점 표본 추출
│  │  ├─ fields.py            # 가우시안 무작위장, 층 경계면
│  │  ├─ build.py             # 설정 → RockGrid
│  │  └─ features.py          # 파쇄대, 공동
│  ├─ rigs/
│  │  ├─ base.py              # Rig 프로토콜, RigState
│  │  ├─ rotary.py            # 식 R1~R4
│  │  └─ percussive.py        # 식 P1~P5
│  ├─ drilling/
│  │  ├─ pattern.py           # 공 배치 생성
│  │  ├─ controls.py          # 조작 변수 생성(식 E2, 공구부)
│  │  ├─ effects.py           # 파쇄·공동, 마모, 한계, 로드 교체, 센서 잡음
│  │  ├─ logging.py           # 간격 평균, 시각 생성
│  │  └─ simulate.py          # 공 하나, 전체 실행
│  ├─ io/
│  │  ├─ export.py            # CSV, npz, manifest
│  │  └─ plots.py             # 단면도, 공별 로그
│  ├─ cli.py                  # mwd-sim 명령
│  └─ api/                    # Phase 2: FastAPI
├─ web/                       # Phase 2: React + three.js
└─ tests/
```

## 4. 핵심 인터페이스

```python
@dataclass(frozen=True)
class RockSamples:
    """Rock properties sampled along one hole (arrays of length n)."""
    depth_m: np.ndarray
    unit_id: np.ndarray
    ucs_pa: np.ndarray
    abrasivity: np.ndarray
    fracture_index: np.ndarray
    is_void: np.ndarray


class RockGrid:
    def sample(self, points_xyz: np.ndarray) -> RockSamples: ...
    def section(self, axis: str, position_m: float) -> dict[str, np.ndarray]: ...


class Rig(Protocol):
    id: str
    kind: Literal["rotary", "percussive"]
    control_names: tuple[str, ...]      # rotary: ("feed_force_n", "rot_speed_rps")
    channel_names: tuple[str, ...]      # output column names

    def response(
        self, rock: RockSamples, controls: dict[str, np.ndarray]
    ) -> dict[str, np.ndarray]:
        """Ideal response in SI units, before wear, limits and noise."""


@dataclass
class RigState:
    """Carried from hole to hole in drilling order."""
    bit_id: int
    bit_drilled_m: float
    bit_abrasive_m: float
    clock_s: float


def simulate_hole(hole, grid, rig, state, cfg, rng) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (log rows, truth rows) for one hole and update state."""


def run_scenario(cfg: Scenario) -> SimulationResult: ...
```

- `Rig.response`는 순수 함수로 둔다. 상태(마모, 시각)와 무작위 요소는 `drilling/` 쪽에서 다룬다. 이렇게 하면 식 단위 테스트가 쉽고, Phase 2의 수동 조작에서도 같은 함수를 부른다.
- 공은 장비별 천공 순서대로 차례로 계산한다. 공 하나 안에서는 배열 연산으로 처리한다.
- 난수는 시나리오 시드에서 만든 `numpy.random.SeedSequence`를 지질, 장비별, 공별로 `spawn`해서 쓴다. 공 수나 순서를 바꿔도 지질은 바뀌지 않는다.

## 5. 시나리오 스키마

예시는 `scenarios/`에 있다. 최상위 키는 다음과 같다.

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
- 생략한 계수는 `docs/PHYSICS.md`의 기본값을 쓴다.

## 6. 출력

`--out` 디렉터리에 다음 파일을 만든다.

| 파일 | 내용 |
|---|---|
| `mwd.csv` | 측정 로그. 기록 한 건이 한 행 |
| `truth.csv` | 정답 자료. `mwd.csv`와 행이 1:1로 대응 |
| `holes.csv` | 공 목록: 좌표, 방향, 길이, 장비, 순서 |
| `geology.npz` | 암반 격자 배열과 격자 정보 |
| `scenario.yaml` | 실행에 쓴 시나리오(기본값을 채운 전체) |
| `manifest.json` | 패키지 버전, 시드, 생성 시각, 행 수 |
| `plots/*.png` | 단면도와 공별 로그 (`output.plots: true`일 때) |

### mwd.csv 열

| 열 | 설명 |
|---|---|
| `record_id` | 행 번호(정답 자료와 연결) |
| `hole_id`, `rig_id`, `bit_id`, `operator_id` | 식별자 |
| `x_m`, `y_m`, `z_m` | 기록 구간 중심 좌표 |
| `depth_m` | 기록 구간 중심 심도 |
| `time_s` | 실행 시작부터의 시각 |
| `pr_m_per_min` | 천공속도 |
| 회전식: `feed_force_kn`, `rpm`, `torque_nm`, `air_pressure_bar` | |
| 타격식: `percussion_pressure_bar`, `feed_pressure_bar`, `rotation_pressure_bar`, `damping_pressure_bar` | |
| `event` | `""`, `collar`, `rod_change`, `dropout`, `spike` |

한 실행에 두 방식이 섞이면 해당 없는 열은 비워 둔다.

### truth.csv 열

`record_id`, `unit_id`, `unit_name`, `ucs_mpa`, `abrasivity`, `fracture_index`, `is_void`, `wear_factor`, `se_mpa`(잡음 전 비에너지), 잡음 전 값 `pr_true_m_per_min`.

## 7. CLI

```
mwd-sim run SCENARIO --out DIR [--seed N] [--no-plots]
mwd-sim validate SCENARIO          # 스키마 검사만
mwd-sim presets                    # scenarios/ 목록
```

## 8. Phase 2 구조(예정)

- 백엔드 `src/mwd_sim/api/` (FastAPI)

| 경로 | 기능 |
|---|---|
| `GET /api/presets` | 시나리오 프리셋 목록 |
| `POST /api/geology` | 지질 설정 → 격자 요약과 표시용 축소 배열 |
| `POST /api/simulate` | 시나리오 → 전체 실행, 결과 요약과 내려받기 경로 |
| `WS /api/drill` | 공 하나의 천공을 표본 단위로 전송. 수신 메시지로 조작 변수 변경 |

- 화면 `web/` (Vite, React, TypeScript, three.js, 로그 그래프는 uPlot)
  - 지질 모형 화면과 천공 화면 두 개
  - 화면 상태는 시나리오 객체 하나로 관리하고 YAML로 저장·불러오기
- 수동 조작은 `Rig.response`를 표본 단위로 불러 구현한다. 엔진 쪽 추가 구현은 상태를 한 걸음씩 진행하는 함수 하나로 한정한다.

## 9. 의존성

- 실행: numpy, scipy, pandas, pydantic(v2), pyyaml, typer, matplotlib
- 개발: pytest, ruff
- Phase 2에서 추가: fastapi, uvicorn
