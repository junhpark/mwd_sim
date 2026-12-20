# mwd_sim

천공기와 암반 조건을 입력하면 MWD(Measurement While Drilling) 로그를 만들어 내는 시뮬레이터입니다.
가상의 3차원 암반(연암·보통암·경암, 파쇄대, 공동)에 발파공을 뚫을 때 천공속도, 추력(피드), 토크 등이 어떻게 변하는지를 물리 모형으로 계산합니다.

A forward simulator that generates Measurement-While-Drilling logs (penetration rate, feed force, torque, …) from a drill-rig model and a synthetic 3D rock-property field.

## 상태

준정적 엔진과 CLI(Phase 1)까지 구현했습니다. 시나리오 YAML 하나로 가상 암반과 천공 로그를 만들어 CSV와 그림으로 내보냅니다.
다음 단계부터는 설계 기준안(연구 키트 v1.0)에 맞춰 장비 프로파일, 데이터 계약, 시간 영역 엔진을 차례로 올립니다.

| 단계 | 내용 | 상태 |
|---|---|---|
| Phase 1 | 준정적 엔진과 CLI | 완료 |
| Phase 2 | 기반 정렬: 규약, 장비 프로파일, 데이터 계약, `kit_v1` 모형 | 준비 완료, 구현 전 |
| Phase 3 | 시간 영역 엔진: 상태기계, 제어, 구동, 암분, 센서와 로거 | 예정 |
| Phase 4 | 화면과 활용: 웹 시뮬레이터, 전략 비교, 데이터셋 묶음 | 예정 |

## 입력과 출력

- 입력
  - 천공기: 회전식(트리콘) 또는 타격식(탑해머·DTH), 비트 직경, 운전 조건
  - 지질: 암종 단위별 강도 분포, 층 구조, 파쇄대, 공동
  - 천공 패턴: 벤치 격자 또는 막장 평행공
- 출력
  - 회전식: 천공속도, 추력, 회전수, 회전 토크, 배출 공기압
  - 타격식: 천공속도, 타격압, 피드압, 회전압, 댐핑압
  - 정답 자료: 각 기록 위치의 실제 암반 물성(검증용, 별도 파일)

## 범위

이 저장소는 장비 운전, 암반–비트 상호작용, MWD 계측까지의 순방향 모형을 다룹니다.
측정 자료(`log/`)에는 실제 로거에서 얻을 수 있는 정보만 두고, 실제 암반 물성 같은 정답은 따로(`truth/`) 내보냅니다.
천공 로그에서 암반 물성을 추정하는 방법은 이 저장소의 범위가 아닙니다.

## 시작하기

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

예시 시나리오를 실행합니다.

```bash
mwd-sim presets                                                         # 예시 시나리오 목록
mwd-sim validate scenarios/bench_rotary.yaml                            # 스키마 검사
mwd-sim run scenarios/bench_rotary.yaml --out out/bench_rotary          # 노천 벤치, 회전식 2대, 공 96개
mwd-sim run scenarios/drift_percussive.yaml --out out/drift_percussive  # 갱내 막장, 탑해머 2대, 공 42개
```

`run`에 `--seed N`을 주면 시드를 바꾸고, `--no-plots`를 주면 그림을 만들지 않습니다.
같은 시나리오와 시드는 같은 `mwd.csv`를 만듭니다.

`--out` 디렉터리에 만들어지는 파일은 다음과 같습니다.

| 파일 | 내용 |
|---|---|
| `mwd.csv` | 측정 로그(천공속도, 추력·토크 또는 타격압·피드압 등). 기록 한 건이 한 행 |
| `truth.csv` | 정답 자료(암종 단위, 강도, 파쇄 정도, 공동, 마모 계수). `record_id`로 `mwd.csv`와 연결 |
| `holes.csv` | 공 목록: 좌표, 방향, 길이, 장비, 순서 |
| `geology.npz` | 암반 격자 배열 |
| `scenario.yaml` | 기본값을 채운 실행 시나리오 |
| `manifest.json` | 패키지 버전, 시드, 생성 시각, 행 수 |
| `plots/` | 단면도(`section.png`), 공별 평균 천공속도(`plan.png`), 공별 로그(`hole_*.png`) |

파이썬에서 엔진을 직접 부를 수도 있습니다.

```python
from mwd_sim.config import load_scenario
from mwd_sim.drilling.simulate import run_scenario

result = run_scenario(load_scenario("scenarios/bench_rotary.yaml"))
result.mwd      # 측정 로그 (pandas DataFrame)
result.truth    # 정답 자료
```

새 시나리오는 `scenarios/`의 예시를 복사해 고치면 됩니다. 열 이름과 설정 키는 [Phase 1 구현 기준 문서](docs/v0/ARCHITECTURE.md) §5, §6에 있습니다. Phase 2에서 출력 형식이 [데이터 계약](docs/DATA_CONTRACT.md)으로 바뀝니다.

## 출력 예시

벤치 시나리오의 수직 단면(강도 분포와 공 위치)과, 공동을 지나는 공 H021의 로그입니다.
층 경계에서 천공속도와 토크가 바뀌고, 공동 구간(심도 9~11 m)에서 천공속도가 최대 이송 속도까지 오르며 추력과 토크가 떨어집니다.

![벤치 시나리오 수직 단면](docs/images/bench_rotary_section.png)

![벤치 시나리오 공 H021 로그](docs/images/bench_rotary_hole_H021.png)

갱내 막장 시나리오의 단면과 공 H026의 로그입니다. 경암에서 보통암으로 넘어가며 천공속도가 오르고, 파쇄대(심도 2.2~2.5 m)에서 회전압이 오르고 댐핑압이 떨어집니다.

![갱내 시나리오 수직 단면](docs/images/drift_percussive_section.png)

![갱내 시나리오 공 H026 로그](docs/images/drift_percussive_hole_H026.png)

## 문서

- [아키텍처](docs/ARCHITECTURE.md): 범위, 계층, 엔진, 패키지 구조
- [물리 모형](docs/PHYSICS.md): 식, 단위, 기준 계산값, 가정 목록
- [데이터 계약](docs/DATA_CONTRACT.md): 측정 자료와 정답 자료의 표, 채널 사전, 품질 비트
- [장비 프로파일과 공구](docs/EQUIPMENT.md)
- [가상 실험](docs/SCENARIOS.md): T01~T12
- [출처](docs/SOURCES.md)
- [개발 단계](docs/ROADMAP.md)와 [Phase 2 작업 지시서](docs/PHASE2.md)
- [Phase 1 구현 기준 문서](docs/v0/)
