# mwd_sim

천공기와 암반 조건을 입력하면 MWD(Measurement While Drilling) 로그를 만들어 내는 시뮬레이터입니다.
가상의 3차원 암반(연암·보통암·경암, 파쇄대, 공동)에 발파공을 뚫을 때 천공속도, 추력(피드), 토크 등이 어떻게 변하는지를 물리 모형으로 계산합니다.

A forward simulator that generates Measurement-While-Drilling logs (penetration rate, feed force, torque, …) from a drill-rig model and a synthetic 3D rock-property field.

## 상태

엔진이 둘 있습니다. 준정적 엔진은 심도 방향으로 계산해 공 수백 개의 깊이 로그를 빠르게 만들고, 시간 영역 엔진(Phase 3)은 상태기계, 제어 모드, 구동, 암분, 센서와 로거를 시간 순서로 계산해 시간 로그와 깊이 로그를 함께 만듭니다.
시나리오 YAML 하나로 가상 암반과 천공 로그를 만들어 계약 형식의 CSV와 그림으로 내보내고, 검사기로 확인합니다.
웹 화면(Phase 4, 5)은 천공 과정의 순서로 짜여 있습니다. 가상 현장을 골라 3차원 천공기가 공을 뚫는 것을 계기와 실시간 로그로 보고, 암반을 켜서 로그의 변화가 어디서 왔는지 확인합니다. "분석" 아래에서는 기록을 깊이 축과 시간 축으로 보고, 현장 설정을 고쳐 계산하고, 같은 암반에서 운전 방법을 비교합니다.

| 단계 | 내용 | 상태 |
|---|---|---|
| Phase 1 | 준정적 엔진과 CLI | 완료 |
| Phase 2 | 기반 정렬: 규약, 장비 프로파일, 데이터 계약, `kit_v1` 모형 | 완료 |
| Phase 3 | 시간 영역 엔진: 상태기계, 제어, 구동, 암분, 센서와 로거 | 완료 |
| Phase 4 | 화면과 활용: 웹 시뮬레이터, 전략 비교, 데이터셋 묶음 | 완료 |
| Phase 5 | 운전석 화면: 현장 선택, 3차원 천공기, 계기판, 암반 보기 | 완료 |

## 입력과 출력

- 입력
  - 장비 설정판: 장비 프로파일(제원표 한계), 방식(회전식·탑해머·DTH), 공구, 운전 명령과 제어 모드, 현장 허용 한계
  - 지질: 암종 단위별 강도 분포, 층 구조, 파쇄대, 공동, 유한 절리면과 얇은 층(시간 영역)
  - 천공 패턴: 벤치 격자, 막장 평행공, 부채꼴 장공, 공 목록. 궤적 편차와 실측 측점(선택)
  - 운전 조작과 주입(시간 영역): 세척만 하기, 정지, 재진입, 공급 저하, 수두, 배출 능력 저하, 계측 고장
- 출력
  - 측정 자료(`log/`): 깊이 구간별 천공속도, 피드·회전 압력, 회전수, 타격압과 타격 주파수(탑해머), 환산 축력·토크, 구간 일과 비에너지, 품질 비트. 시간 영역 엔진은 표본별 시간 로그(명령, 측정값, 운전 상태)와 사건도 씁니다
  - 정답 자료(`truth/`): 각 구간의 실제 암반 물성, 실제 축력·토크, 전달·접촉·마모 효율, 지질 사건. 시간 영역 엔진은 표본별 실제값(공저, 잔류 암분, 실제 상태)도 씁니다

## 범위

이 저장소는 장비 운전, 암반–비트 상호작용, MWD 계측까지의 순방향 모형을 다룹니다.
측정 자료(`log/`)에는 실제 로거에서 얻을 수 있는 정보만 두고, 실제 암반 물성 같은 정답은 따로(`truth/`) 내보냅니다.
천공 로그에서 암반 물성을 추정하는 방법은 이 저장소의 범위가 아닙니다.
지질, 운전 조건, 제원표에 없는 기구 치수와 효율은 모두 가상값이거나 가정값입니다.

## 화면으로 시작하기

Docker가 있으면 명령 하나로 뜹니다. 브라우저에서 <http://localhost:8000/>을 엽니다.

```bash
docker compose up
```

파이썬으로 띄우려면(화면을 빌드할 Node.js 22가 필요합니다):

```bash
python -m venv .venv && source .venv/bin/activate    # Windows 명령 프롬프트: .venv\Scripts\activate
pip install -e ".[web]"
mwd-sim serve --build --examples --open
```

첫 화면에서 가상 현장을 고르고 "천공 시작"을 누르면 바로 뚫기 시작합니다.
서버는 자기 컴퓨터에서 혼자 쓰는 도구입니다. 주소는 `127.0.0.1`이고 인증은 없습니다. 화면은 인터넷 없이 동작합니다.
시연하는 순서, 화면별 사용법, 단축키, 현장 설정과 장비 설정을 만드는 법은 [사용 설명서](docs/USER_GUIDE.md)에 있습니다.

현장 선택 화면입니다. 현장은 모두 가상입니다: 노천 벤치(회전식, DTH), 갱내 막장(탑해머), 갱내 장공(부채꼴).

![현장 선택 화면](docs/images/ui_sites.png)

천공 화면입니다. 가운데에서 천공기가 공을 뚫고, 아래의 계기와 오른쪽의 실시간 로그가 같은 계측값을 보입니다. 자동으로 뚫게 두거나 피드압, 회전수, 타격압을 직접 맞춥니다. 준 명령은 기록의 시나리오에 남아, 다시 실행하면 같은 로그가 나옵니다.

![천공 화면](docs/images/ui_drill_bench.png)

암반은 가린 채 시작합니다. "암반 보기"를 켜면 뚫은 곳까지 또는 전체의 실제 암반이 나옵니다. 켜기 전에는 서버가 암반을 보내지 않습니다.

![암반 보기](docs/images/ui_rock_all.png)

공을 모두 뚫으면 결과 화면이 열리고, 저장된 기록과 가져온 시간 로그를 운전석 화면에서 다시 볼 수 있습니다. 발표 모드(F)와 단축키가 있습니다.

![결과 화면](docs/images/ui_review.png)

"분석" 아래의 기록 보기입니다. 왼쪽은 공의 궤적과 암반 단면, 오른쪽은 고른 공의 깊이 로그입니다. 점선은 명령, 파란 선은 측정값, 검은 선은 정답입니다. 축을 시간으로 바꾸면 사건, 운전 상태, 깊이, 채널별 곡선이 나옵니다. 현장 장비의 로그도 대응표로 가져와 같은 화면에서 봅니다.

![기록 보기: 깊이 로그와 3차원](docs/images/ui_viewer_depth.png)

현장 설정 화면에서는 예시에서 시작해 지질, 장비와 제어, 패턴을 고치면 서버가 검증하고 암반을 미리 보여 줍니다. 운전 방법 비교는 같은 암반과 시드에서 제어 모드나 설정값만 바꾼 변형의 운전 지표를 나란히 놓습니다.

![운전 방법 비교 화면](docs/images/ui_compare.png)

## 명령 줄로 시작하기

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

예시 시나리오를 실행하고 검사합니다.

```bash
mwd-sim presets                                                         # 예시 시나리오 목록
mwd-sim validate scenarios/bench_rotary.yaml                            # 스키마와 장비 한계 검사
mwd-sim run scenarios/bench_rotary.yaml --out out/bench_rotary          # 노천 벤치, 회전식 2대, 공 96개
mwd-sim run scenarios/drift_percussive.yaml --out out/drift_percussive  # 갱내 막장, 탑해머 붐 2개, 공 42개
mwd-sim check out/bench_rotary                                          # 데이터 계약 검사와 품질 비트 집계
mwd-sim run scenarios/drift_percussive_time.yaml --out out/drift_time   # 시간 영역: 탑해머 붐 하나, 4 m 공 6개
mwd-sim run scenarios/bench_rotary_time.yaml --out out/bench_time       # 시간 영역: 회전식 15 m 공 2개, 파이프 연결과 공동
mwd-sim equipment --scenario scenarios/bench_rotary.yaml                # 설정판별 운전 한계와 출처
mwd-sim bundle scenarios/bundles/T12_holdout.yaml --out out/T12         # 데이터셋 묶음: 변형 6개와 분할 목록
mwd-sim serve out/                                                      # 위에서 만든 실행을 화면으로 본다
```

엔진은 시나리오의 `engine.kind`(`quasi_static` 또는 `time_domain`)로 고릅니다.
`run`에 `--seed N`을 주면 시드를 바꾸고, `--no-plots`를 주면 그림을 만들지 않습니다.
같은 시나리오와 시드는 바이트 단위로 같은 CSV를 만듭니다.

`--out` 디렉터리에 만들어지는 파일은 다음과 같습니다. 표와 열의 정의는 [데이터 계약](docs/DATA_CONTRACT.md)에 있습니다.

| 파일 | 내용 |
|---|---|
| `log/interval.csv` | 깊이 로그. 깊이 구간 하나가 한 행: 측정 채널, 환산 채널, 구간 일, 비에너지, 품질 비트 |
| `log/sample.csv` | 시간 로그(시간 영역 엔진, `log_mode: time+depth`). 표본 하나가 한 행: 시각, 깊이 센서와 신뢰 공저, 명령, 측정 채널, 운전 상태, 품질 비트 |
| `log/hole.csv`, `log/survey.csv` | 공 목록(계획 좌표와 방향, 시각)과 측점(계획, 켜면 실측) |
| `log/rig_config.csv`, `log/rig_config/<config_id>.yaml` | 설정판: 방식, 공구, 공칭 기구 치수와 교정, 값의 출처 |
| `log/tool_run.csv`, `log/event.csv` | 비트 사용 이력과 사건(공구부, 로드 연결, 한계 개입, 비트 교체, 시간 영역의 끼임 대응·세척·정지·재진입·계측 이상) |
| `log/label.csv` | 가상 시험값(시나리오에 `labels`가 있을 때) |
| `truth/interval_truth.csv` | `interval.csv`와 같은 키의 정답: 암반 물성, 모형 계수, 실제 축력·토크, 효율, 마모도 |
| `truth/sample_truth.csv` | `sample.csv`와 같은 키의 정답(시간 영역 엔진): 비트 위치와 실제 공저, 실제 축력·토크·회전수, 잔류 암분, 실제 상태 |
| `truth/event_truth.csv`, `truth/tool_truth.csv` | 지질 사건과 주입한 원인, 비트별 마모도 |
| `truth/joints.csv`, `truth/survey_truth.csv` | 유한 절리면·얇은 층과 공의 교차(있을 때), 실제 궤적(편차를 켰을 때) |
| `truth/rig_truth.yaml`, `truth/geology.npz` | 실제 기구 치수·센서 이득, 암반 격자 배열 |
| `scenario.yaml`, `manifest.json` | 기본값을 채운 실행 시나리오, 계약 판·시드·행 수·SHA-256 |
| `plots/` | 단면도(`section.png`), 공별 평균 천공속도(`plan.png`), 공별 깊이 로그(`hole_*.png`), 공별 시간 로그(`time_*.png`, 시간 로그가 있을 때) |

파이썬에서 엔진을 직접 부를 수도 있습니다.

```python
from mwd_sim.config import load_scenario
from mwd_sim.engine import run_scenario   # engine.kind에 따라 두 엔진 가운데 하나를 부른다

result = run_scenario(load_scenario("scenarios/bench_rotary.yaml"))
result.interval          # 깊이 로그 (pandas DataFrame)
result.interval_truth    # 같은 키의 정답 자료
result.log["event"]      # 그 밖의 표는 result.log, result.truth에 이름으로 들어 있다
result.log.get("sample") # 시간 로그 (시간 영역 엔진에서만)
```

새 시나리오는 `scenarios/`의 예시를 복사해 고치면 됩니다. 설정 키는 [아키텍처 문서](docs/ARCHITECTURE.md) §9, 장비 프로파일과 가정값은 [장비 문서](docs/EQUIPMENT.md)에 있습니다.

- `scenarios/experiments/`: 원인을 하나씩 바꾸는 [가상 실험](docs/SCENARIOS.md) T01~T11. 준정적 엔진의 실험과 시간 영역 엔진의 실험이 함께 있습니다
- `scenarios/v0/`: Phase 1 형식(스키마 1판)의 같은 두 예시. `simple_v0` 모형으로 실행되고 회귀 시험에 씁니다.
- `scenarios/compare/`: 전략 비교의 예시 구성(같은 암반에서 제어 모드만 바꾼 변형)
- `scenarios/bundles/`: 데이터셋 묶음의 명세(T12: 공구와 암상을 따로 둔 분할)
- `examples/import/`: 현장 단위의 CSV(깊이 로그, 시간 로그)를 계약 형식으로 가져오는 예시(`mwd-sim import-csv`, 화면의 "로그 가져오기")

## 출력 예시

벤치 시나리오의 수직 단면(강도 분포와 공 위치)과, 공동을 지나는 공 H021의 로그입니다. 파란 선은 측정 자료, 검은 선은 정답 자료입니다.
층 경계(심도 6.5 m, 12.75 m)에서 천공속도가 떨어지고, 공동 구간(심도 9~11 m)에서 천공속도가 최대 이송 속도까지 오르며 피드 압력과 회전 압력이 떨어집니다.

![벤치 시나리오 수직 단면](docs/images/bench_rotary_section.png)

![벤치 시나리오 공 H021 로그](docs/images/bench_rotary_hole_H021.png)

갱내 막장 시나리오의 단면과 공 H026의 로그입니다. 경암에서 보통암으로 넘어가며(심도 1.2 m) 천공속도가 오르고, 파쇄대(심도 2.2~2.5 m)에서 천공속도가 이송 속도 상한에 닿습니다.

![갱내 시나리오 수직 단면](docs/images/drift_percussive_section.png)

![갱내 시나리오 공 H026 로그](docs/images/drift_percussive_hole_H026.png)

시간 영역 엔진으로 뚫은 벤치 공 H001의 시간 로그입니다. 위에서부터 사건, 운전 상태, 깊이(깊이 센서, 로거의 신뢰 공저, 실제 공저), 채널별 곡선입니다. 점선은 명령, 파란 선은 측정값, 검은 선은 정답입니다.
공구부에서 명령이 올라가고, 공동(약 330초)에서 비트가 이송 속도 상한으로 전진하다 다시 접촉하며, 10 m에서 파이프를 연결하는 90초 동안 구동이 모두 꺼집니다.

![벤치 시나리오 공 H001 시간 로그](docs/images/bench_rotary_time_H001.png)

같은 공의 깊이 로그입니다. 로거가 시간 로그의 표본에서 만든 것이고, 공동 구간(심도 5.5~6.5 m)에서는 접촉이 끊겨 축력과 토크가 0에 가깝습니다.

![벤치 시나리오(시간 영역) 공 H001 깊이 로그](docs/images/bench_rotary_time_hole_H001.png)

갱내 막장 공 H003의 시간 로그입니다. 공구부(`COLLAR`)를 지나 정상 굴진으로 넘어가고, 파쇄대(약 707~713초)에서 천공속도가 오르며 회전 압력의 잡음이 커집니다.

![갱내 시나리오 공 H003 시간 로그](docs/images/drift_percussive_time_H003.png)

## 문서

- [사용 설명서](docs/USER_GUIDE.md): 설치와 실행, 화면, 시나리오·지질·장비 설정판 만들기, 로그 가져오기, 묶음
- [아키텍처](docs/ARCHITECTURE.md): 범위, 계층, 엔진, 패키지 구조
- [물리 모형](docs/PHYSICS.md): 식, 단위, 기준 계산값, 가정 목록
- [데이터 계약](docs/DATA_CONTRACT.md): 측정 자료와 정답 자료의 표, 채널 사전, 품질 비트
- [장비 프로파일과 공구](docs/EQUIPMENT.md)
- [가상 실험](docs/SCENARIOS.md): T01~T12
- [출처](docs/SOURCES.md)
- [개발 단계](docs/ROADMAP.md), [Phase 5 작업 지시서](docs/PHASE5.md), [Phase 4 작업 지시서](docs/PHASE4.md), [Phase 3 작업 지시서](docs/PHASE3.md), [Phase 2 작업 지시서](docs/PHASE2.md)
- [Phase 1 구현 기준 문서](docs/v0/)
