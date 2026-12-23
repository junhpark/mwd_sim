# 사용 설명서

mwd_sim을 설치해 화면을 띄우고, 현장을 골라 뚫어 보고, 현장 설정을 만들어 계산하고, 결과를 보는 방법을 적는다.
식과 표의 정의는 [PHYSICS.md](PHYSICS.md)와 [DATA_CONTRACT.md](DATA_CONTRACT.md)에 있고, 여기서는 쓰는 순서만 다룬다.

이 문서의 숫자와 이름은 모두 가상값이다.
화면은 현장의 말을 쓰고, 파일과 명령 줄은 코드의 말을 쓴다. 둘의 대응은 §2.7의 표에 있다.

## 시연하는 순서

처음 띄워서 공 하나를 뚫고 결과를 보기까지의 순서다. 다섯 분이면 된다.

**1. 설치한다.** Python 3.10 이상과 Node.js 22가 필요하다(Docker로 띄우려면 §1.1).

| | bash (macOS, Linux) | Windows 명령 프롬프트 |
|---|---|---|
| 가상 환경 | `python -m venv .venv && source .venv/bin/activate` | `python -m venv .venv && .venv\Scripts\activate` |
| 설치 | `pip install -e ".[web]"` | `pip install -e ".[web]"` |

**2. 띄운다.** 두 쪽 모두 같은 명령이다. 브라우저가 <http://localhost:8000/>을 연다.

```text
mwd-sim serve --build --examples --open
```

**3. 현장을 고른다.** 첫 화면에 가상 현장 넷이 카드로 나온다. 카드를 누르면 오른쪽에 그 현장에서 볼 것이 나온다.

![현장 선택](images/ui_sites.png)

**4. 뚫는다.** "천공 시작"을 누르면 천공 화면이 열리고 바로 뚫기 시작한다. 가운데에서 천공기가 공을 뚫고, 아래의 계기와 오른쪽의 로그가 같은 값을 보인다.

![천공 화면](images/ui_drill_bench.png)

**5. 암반을 본다.** 처음에는 운전자처럼 계측값만 본다. 위쪽 줄의 "암반"을 "뚫은 곳"으로 바꾸면(R) 비트가 지난 깊이까지 실제 암반이 나오고, 로그의 변화가 어디서 왔는지 보인다.

![뚫은 곳의 암반](images/ui_rock_drilled.png)

**6. 결과를 본다.** 공을 모두 뚫으면 기록이 저장되고 결과 화면이 열린다. "다시 보기"로 같은 기록을 운전석 화면에서 되돌려 본다.

![결과](images/ui_review.png)

프로젝터로 보일 때는 F로 발표 모드에 들어가고, Space로 멈추고, 1~5로 배속을 바꾼다(§2.5).
같은 현장을 다시 보이려면 "처음부터 다시"를 두 번 누른다. 결과는 매번 같다.
화면은 인터넷 없이 동작한다. 글꼴이나 그림을 밖에서 받지 않는다.

## 1. 설치와 실행

### 1.1 Docker로

Docker만 있으면 된다. bash와 Windows 명령 프롬프트에서 같은 명령이다.

```text
docker compose up
```

브라우저에서 <http://localhost:8000/>을 연다.
처음 뜰 때 예시 현장 설정을 계산해 두므로 천공 기록에 그 결과가 보인다(몇 초 걸린다).
천공 기록과 저장한 현장 설정은 `workspace` 볼륨에 남는다. 지우려면 `docker compose down -v`를 쓴다.

- 서버에는 인증이 없다. `docker-compose.yml`은 포트를 이 컴퓨터(`127.0.0.1`)에만 연다. 이 줄을 바꿔 다른 컴퓨터에 열지 않는다.
- 기본 이미지를 다른 저장소에서 받으려면 `docker compose build --build-arg NODE_IMAGE=... --build-arg PYTHON_IMAGE=...`로 바꾼다.
- 자기 컴퓨터의 디렉터리를 작업 공간으로 쓰려면 `docker-compose.yml`의 `workspace:/workspace`를 `./workspace:/workspace`로 바꾼다. 컨테이너는 root가 아닌 사용자로 돌므로 그 디렉터리에 쓸 수 있어야 한다.

### 1.2 파이썬으로

Python 3.10 이상과 Node.js 22(화면을 빌드할 때만)가 필요하다.

bash (macOS, Linux):

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[web]"            # 개발까지 하려면 ".[dev]"
mwd-sim serve --build --examples --open
```

Windows 명령 프롬프트:

```bat
python -m venv .venv && .venv\Scripts\activate
pip install -e ".[web]"
mwd-sim serve --build --examples --open
```

- `--build`는 화면 묶음(`web/dist`)이 없거나 화면의 원본(`web/src`, `web/index.html`, `web/package.json` 등)이 묶음보다 새로우면 `npm run build`를 돌린다. 패키지를 아직 받지 않았거나 `package.json`이 바뀌었으면 `npm ci`를 먼저 돌린다. 화면 아래쪽 줄의 "화면 빌드"에 지금 보는 묶음의 버전과 커밋이 나온다.
- `--examples`는 예시 시나리오 가운데 작업 공간에 실행이 없는 것을 실행해 둔다.
- `--open`은 브라우저를 연다.
- `--workspace DIR`로 작업 공간을 고른다(기본 `./workspace`, Windows에서는 `--workspace .\workspace`처럼 쓴다). `--port`, `--host`도 있다. `--host`를 `127.0.0.1` 밖으로 바꾸면 인증이 없다는 경고가 나온다.
- `mwd-sim serve out/bench_rotary out/`처럼 실행 디렉터리(또는 그것들이 든 디렉터리)를 주면 읽기 전용으로 목록에 넣는다. `mwd-sim run`으로 만들어 둔 결과를 볼 때 쓴다.

화면 없이 쓰려면 `pip install -e .`만으로 충분하다(§9의 명령 줄).
이 문서의 나머지 명령은 bash로 적는다. Windows 명령 프롬프트에서는 경로의 `/`를 `\`로 바꾸고, 줄 끝의 `#` 주석을 빼고, `mkdir -p DIR` 대신 `mkdir DIR`을 쓴다. `mwd-sim` 명령과 그 인자는 같다.

### 1.3 작업 공간

서버는 작업 공간 밖의 파일을 읽거나 쓰지 않는다.

```text
workspace/
├─ runs/<run_id>/       천공 기록(실행): log/, truth/, scenario.yaml, manifest.json (있으면 prediction/)
├─ scenarios/           화면에서 저장한 현장 설정. 직접 넣어도 목록에 나온다
└─ compare/             운전 방법 비교의 결과
```

## 2. 화면

위쪽 띠는 `현장 선택 · 천공 · 결과 · 분석 ▾`이다. 앞의 셋은 천공 과정의 순서이고, "분석" 아래에 자료를 자세히 보는 화면(천공 기록, 현장 설정, 운전 방법 비교)이 있다.
화면은 계산하지 않는다. 값은 모두 서버가 패키지의 함수로 계산해 보낸다.

### 2.1 현장 선택

![현장 선택](images/ui_sites.png)

- 왼쪽에 예시 현장의 카드가 있다: 노천 벤치(회전식, DTH), 갱내 막장(탑해머), 갱내 장공(부채꼴). 카드에는 현장의 단면, 장비, 공 수와 깊이가 나온다. 현장은 모두 가상이다.
- 카드를 누르면 오른쪽에 요약과 "볼 것"이 나온다. 그 아래에서 둘을 고른다.
  - 운전: "자동"은 계획한 설정값대로 천공기가 스스로 뚫는다. "직접"은 실제 속도로 시작해 피드압, 회전수, 타격압을 손으로 맞춘다. 자동으로 열어도 도중에 손을 댈 수 있다.
  - 암반: "가리고 시작"이 기본이다. "보이고 시작"은 뚫은 곳의 암반을 처음부터 보인다.
- "천공 시작"을 누르면 천공 화면이 열리고 바로 뚫는다.
- "저장한 현장"에는 현장 설정 화면에서 저장한 것 가운데 뚫어 볼 수 있는 것이 나온다. "최근 기록"의 줄을 누르면 그 기록의 결과 화면이 열린다.
- 암반, 장비, 공 배치를 바꾸려면 "직접 설정"으로 현장 설정 화면에 간다(§2.6).

### 2.2 천공

![갱내 막장의 천공](images/ui_drill_drift.png)

- 가운데가 3차원이다. 현장(벤치, 막장, 갱도)과 천공기, 뚫는 공이 보인다. 헤드가 피드를 따라 내려가고, 로드를 이을 때는 헤드가 물러났다가 새 로드를 물고 돌아온다. "보는 자리"는 단면, 운전석, 전체 가운데서 고른다(C). 끌어서 돌리고 바퀴로 당긴다.

  ![로드 교체](images/ui_drill_fan_rod_change.png)

- 왼쪽의 "공 배치"에서 끝난 공, 지금 공, 남은 공을 본다.
- 아래 왼쪽은 계기다: 관입률, 피드압, 회전압, 회전수, 그리고 방식에 따라 타격압이나 공기압. 눈금의 색 띠는 장비 설정의 한계에서 왔다. "환산"이 붙은 계기는 센서가 직접 잰 값이 아니다.
- 오른쪽은 실시간 로그다. 깊이 구간 하나가 닫힐 때마다 한 줄씩 자란다. "트랙 고르기"로 볼 값을 고른다. 점선은 명령, 파란 선은 계측값이다.
- 위쪽 줄에 공 번호, 상태 등(천공 중, 로드 교체, 한계 도달 등), 공 시계, 깊이가 있다. "시작"과 "일시정지"(Space), 배속 1·5·20·60·최대(1~5)가 있다.
- 사건이 시작되면 3차원 아래에 자막이 4초 동안 뜬다(예: "로드 교체 · 3.66 m").
- 공이 끝나면 "다음 공으로 자동"이 켜져 있을 때 3초 뒤 다음 공으로 간다. 끄면 "다음 공"(N)을 눌러야 간다. 마지막 공이 끝나면 기록을 저장하고 결과 화면을 연다. 도중에 그만두려면 "끝내고 저장"을 누른다.
- "처음부터 다시"는 같은 현장을 같은 선택으로 새로 연다. 한 번 누르면 확인을 묻고, 다시 누르면 지금 기록을 저장하지 않고 버린다.

직접 운전은 §7에서 다룬다.

### 2.3 암반 보기

위쪽 줄의 "암반"은 셋 가운데 하나다(R로 차례로 바뀐다).

| 선택 | 보이는 것 |
|---|---|
| 가림 | 계측값만. 서버가 암반과 실제 공저를 보내지 않는다 |
| 뚫은 곳 | 비트가 지난 깊이까지의 실제 암반. 3차원의 단면과 로그 옆의 암종 띠에 나온다 |
| 전체 | 현장 전체의 실제 암반 |

![전체 암반](images/ui_rock_all.png)

- 켜면 범례(암종, 공동)와 실제 공저의 깊이가 함께 나온다. 암반 쪽의 사건(암종 경계, 공동)도 자막이 된다.
- 끄면 화면이 받아 둔 암반을 버리고, 서버도 다시 보내지 않는다.
- 암반 보기는 결과에 영향을 주지 않는다. 배속, 보는 자리, 자동 진행도 마찬가지다.

### 2.4 결과와 다시 보기

![결과](images/ui_review.png)

- 결과 화면(`/review/<run_id>`)은 천공 기록 하나의 요약이다: 굴진 길이, 걸린 시간, 생산성, 로드 교체, 한계 도달과 끼임 풀기의 횟수, 그리고 공마다의 깊이–관입률 그림.
- "다시 보기"는 기록을 운전석 화면에서 되돌려 본다. "자세히 분석"은 기록 보기 화면으로 간다(§2.6). "내려받기"는 기록 전체를 zip으로 받는다.

![다시 보기](images/ui_replay_rod_change.png)

- 다시 보기(`/replay/<run_id>`)는 천공 화면과 같은 모양이고, 계산하지 않고 저장된 시간 기록을 읽는다. 아래의 시각 막대를 끌어 옮기고, 배속 1×·10×·60×·300×로 재생한다.
- 직접 운전의 기록이면 준 명령이 시각과 함께 나온다.
- 시뮬레이터의 기록에서는 암반 보기를 쓸 수 있다. 가져온 로그에는 실제 암반이 없고, 현장의 모양도 없어 공과 비트만 그린다.

  ![가져온 시간 로그의 다시 보기](images/ui_replay_imported.png)

- 시간 기록이 없는 기록(빠른 계산의 결과, 가져온 깊이 로그)은 다시 볼 수 없다. 결과 화면과 기록 보기는 쓸 수 있다.

### 2.5 발표 모드와 단축키

"발표 모드"(F)는 위쪽 띠를 숨기고 전체 화면으로 띄우며 글자를 키운다. 천공 화면과 다시 보기에서 쓴다.

![발표 모드](images/ui_present_1920.png)

| 키 | 천공 화면 | 다시 보기 |
|---|---|---|
| Space | 시작, 일시정지 | 재생, 일시정지 |
| 1 2 3 4 5 | 배속 1, 5, 20, 60, 최대 | 배속 1×, 10×, 60×, 300× (1~4) |
| R | 암반 보기: 가림 → 뚫은 곳 → 전체 | 같음(실제 암반이 있는 기록) |
| C | 보는 자리 바꾸기 | 같음 |
| N | 다음 공(공이 끝났을 때) | 다음 공 |
| F | 발표 모드 들어가기, 나가기 | 같음 |
| Esc | 발표 모드 나가기, 도움말 닫기 | 같음 |
| ? | 단축키 도움말 | 같음 |

- 글자를 적는 칸(숫자 칸, 목록)에 초점이 있을 때는 Esc만 듣는다.
- 키는 자판의 자리로 알아보므로 한글 입력 상태에서도 듣는다.

### 2.6 분석

"분석 ▾" 아래의 화면은 자료를 자세히 본다. 여기서는 코드의 말(엔진, YAML, 시드)도 쓴다.

#### 천공 기록

![천공 기록](images/ui_runs.png)

- 작업 공간의 천공 기록이 한 줄씩 나온다: 이름, 종류(시뮬레이션, 직접 운전, 가져온 로그), 계산 방식(빠른 계산, 실시간 계산), 공 수, 시간 기록과 실제 암반이 있는지.
- 줄을 누르면 기록 보기가 열린다. "내려받기"는 기록 디렉터리 전체(`log/`, `truth/`, `scenario.yaml`, `manifest.json`)를 zip으로 받는다. 작업 공간의 기록은 지울 수 있고, 읽기 전용으로 넣은 기록은 지울 수 없다.
- "로그 가져오기"는 §6에서 다룬다.

#### 기록 보기

![깊이 로그](images/ui_viewer_depth.png)

- 위쪽 줄에서 공을 고른다. 왼쪽이 3차원 화면, 오른쪽이 로그 트랙, 아래가 깊이 구간의 상세다.
- 선의 뜻은 그림과 같다: 점선은 명령, 파란 선은 계측값, 검은 선은 실제 암반 쪽의 값이다.
- 바퀴로 확대하고 끌어서 옮긴다. 두 번 누르면 전체가 보인다. 구간을 누르면 그 구간의 값과 종류(센서, 환산, 명령), 장비 설정, 공구, 교정, 세워진 자료 품질 표시가 아래에 나온다.
- "실제 암반"을 끄면 화면이 그 값을 다시 받지 않는다. 암종 띠와 검은 선이 사라지고, 서버도 보내지 않는다. 가져온 로그에는 실제 암반이 없어 이 단추가 꺼져 있다.

  ![실제 암반을 끈 화면](images/ui_viewer_no_truth.png)

- "축"을 "시간"으로 바꾸면 시간 기록이 나온다(실시간 계산의 기록과 가져온 시간 로그). 위에서부터 사건, 운전 상태, 깊이, 채널 순서다. "재생"을 누르면 기록을 시간 순서로 다시 보여 준다.

  ![시간 로그](images/ui_viewer_time.png)

- "3차원"을 켜면 공의 궤적과 암반 단면이 나온다. 공의 색(신규 관입률 등)과 단면의 위치를 고를 수 있다. 암반은 실제 암반을 켰을 때만 나온다.

  ![3차원 보기](images/ui_viewer_3d.png)

- "운전석 화면으로 다시 보기"는 보고 있던 공의 다시 보기로 간다(§2.4).
- "예측"은 기록에 `prediction/` 표가 있을 때 켤 수 있다(§10).

#### 현장 설정

![현장 설정](images/ui_scenario.png)

- 예시 현장을 골라 시작한다. 저장소의 `scenarios/`와 작업 공간의 `scenarios/`에 있는 파일이 목록에 나온다.
- "폼" 탭에서 지질(격자, 암종 단위, 층 순서, 구조), 장비와 제어(프로파일, 공구, 제어 모드, 설정값), 패턴, 계산 방식과 기록, 시드를 고친다. 폼에 없는 필드는 "YAML" 탭에서 고친다. 폼에서 고치면 YAML의 주석은 사라진다.
- 고칠 때마다 서버가 검증한다. 틀린 값은 그 입력 옆에 이유가 붙고, 문제가 있으면 "계산" 단추가 꺼진다. 설정값이 장비·공구·현장 한계 밖이면 어긴 한계의 값과 출처가 나온다.

  ![한계 밖의 설정값](images/ui_scenario_limit.png)

- 오른쪽의 "지질 미리보기"는 지금 설정으로 만든 암반의 단면이다. "운전 한계"는 설정값의 허용 범위다.
- "저장"은 작업 공간의 `scenarios/`에 YAML로 저장한다. 실시간 계산이고 장비 설정이 하나이면 현장 선택의 "저장한 현장"에 나와 바로 뚫어 볼 수 있다. 계산 단추는 서버에서 끝까지 계산하고, 끝나면 기록 보기를 연다.
- 천공 기록을 내려받으면 그 안에 `scenario.yaml`(기본값을 채운 실행 시나리오)이 있다. 그 파일을 `mwd-sim run`으로 실행하면 같은 CSV가 나온다.

#### 운전 방법 비교

![운전 방법 비교](images/ui_compare.png)

같은 암반에서 설정 몇 개만 바꾼 변형을 계산해 운전 지표를 나란히 놓는다. §8에서 다룬다.

### 2.7 용어 대응표

화면의 말과 코드·문서의 말은 다음과 같이 대응한다. 현장 선택과 천공 화면에는 오른쪽 열의 말이 나오지 않는다.

| 화면의 말 | 코드와 문서의 말 |
|---|---|
| 현장 설정 | 시나리오 (`scenario.yaml`) |
| 예시 현장 | 프리셋 (`scenarios/`의 파일) |
| 천공 기록 | 실행 (run, `runs/<run_id>/`) |
| 직접 운전 | 수동 조작 (`kind: manual`) |
| 운전 방법 비교 | 전략 비교 (`mwd_sim.compare`) |
| 빠른 계산 | 준정적 엔진 (`engine.kind: quasi_static`) |
| 실시간 계산 | 시간 영역 엔진 (`engine.kind: time_domain`) |
| 실제 암반 | 정답 자료 (`truth/`) |
| 계측값 | 측정 자료 (`log/`) |
| 깊이 구간 | 구간 (`log/interval`) |
| 시간 기록 | 표본 (`log/sample`) |
| 자료 품질 표시 | 품질 비트 (`quality_flags`) |
| 장비 설정 | 설정판 (`equipment[]`, `rig_config`) |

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

화면에서는 "분석 ▾"의 "현장 설정"에서 예시 현장 목록에 `my_quarry`가 나온다(서버를 다시 띄울 필요는 없다). 골라서 "계산"을 누르면 기록 보기가 열린다.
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

### 4.1 현장 카드를 더하는 법

현장 선택 화면에 현장을 더하는 길은 둘이다. 어느 쪽이든 실시간 계산(`engine: {kind: time_domain}`)이고 장비 설정이 하나인 시나리오여야 뚫어 볼 수 있다.

**저장한 현장으로(자기 작업 공간).** 현장 설정 화면에서 "저장"을 누르거나 `workspace/scenarios/<이름>.yaml`을 직접 둔다. 현장 선택의 "저장한 현장"에 이름으로 나온다. 요약과 "볼 것"은 없다.

**카드로(저장소의 예시).** 그림과 글이 있는 카드는 `scenarios/catalog.yaml`에 적는다. 카드의 글만 여기에 두고, 물리 설정은 시나리오 파일에만 둔다.

```yaml
sites:
  - id: my_quarry                  # 영문 소문자, 숫자, _ -
    scenario: my_quarry_time.yaml  # scenarios/ 안의 시나리오 파일
    title: 석회암 벤치 · 회전식
    summary: 12 m 수직공 3개. 풍화대 아래의 석회암을 뚫고 가파른 파쇄대를 한 번 지난다.
    watch:                         # 시연에서 볼 것, 다섯 줄까지
      - 풍화대를 벗어나면 관입률이 떨어진다
    speed: 20                      # 처음 배속: 1, 5, 20, 60 가운데 하나
```

- 카드의 단면 그림, 장비 종류, 공 수와 깊이는 서버가 시나리오에서 읽어 붙인다. 따로 적지 않는다.
- 글은 시나리오가 실제로 만드는 것과 맞아야 한다. 깊이나 횟수를 적었으면 시나리오를 실행해 확인한다. 저장소의 카드는 `tests/test_catalog.py`가 확인하고, 공 하나가 고른 배속으로 3분 안에 끝나는지도 본다.
- 시연용 현장은 공을 몇 개만 둔다. 공이 많으면 공 배치가 복잡해지고 끝까지 보는 데 오래 걸린다.
- 카드의 글에는 현장의 말을 쓴다(§2.7). 실제 현장의 이름을 쓰지 않는다.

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

현장 단위의 CSV를 계약 형식의 천공 기록으로 바꿔 시뮬레이터의 출력과 같은 화면에서 본다.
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

화면에서는 천공 기록(분석 ▾) 화면의 "로그 가져오기"로 CSV와 대응표를 올린다.
검사에서 오류가 나오면(예: 단위가 틀려 값이 채널의 범위를 벗어남) 기록을 만들지 않고 오류를 보여 준다. 그래도 넣으려면 "그래도 가져오기"를 누른다.

![가져오기 오류](images/ui_import.png)

가져온 로그에는 실제 암반(정답)이 없다. 화면은 그 상태를 정상으로 다루고, 실제 암반 단추와 암반 보기만 꺼진다.
가져온 시간 로그는 시뮬레이터의 시간 기록과 같이 재생된다. 기록 보기의 시간 축에서도, 운전석 화면의 다시 보기(§2.4)에서도 볼 수 있다. 다시 보기의 계기는 장비 설정이 없으므로 로그의 값에서 눈금을 정한다.

![가져온 시간 로그의 재생](images/ui_import_replay.png)

실제 현장의 로그는 저장소에 커밋하지 않는다. 작업 공간(`workspace/`)과 `out/`은 저장소에 들어가지 않는다.

## 7. 직접 운전과 기록

현장 선택에서 운전을 "직접"으로 고르고 "천공 시작"을 누른다. 자동으로 연 천공에서도 같은 조작부를 쓸 수 있다. 조작부는 천공 화면의 아래 오른쪽에 있다.

![한계에 닿은 직접 운전](images/ui_console_limit.png)

- 설정값: 피드압, 회전수, 타격압(타격식)을 슬라이더나 숫자로 바꾼다. 손을 대면 그 값은 "직접 설정"이 되고, "계획값으로"를 누르면 지금 깊이의 계획값으로 돌아간다. 한계 밖의 값은 서버가 받지 않고 그 한계를 알린다.
- 제어 모드: 정피드, 정관입률, 회전압 연동 피드 가운데서 고르고 "적용"을 누른다. 목표값이 필요한 모드는 값을 넣어야 적용된다.
- 명령: "세척", "정지"(이어지는 시간을 초로 준다), "재진입", "공 중단". 명령은 서버가 받아 다음 계산 걸음에 적용하고, 받았는지 받지 않았는지를 "사건과 명령"에 보인다. 지금 상태에서 뜻이 없는 명령은 받지 않는다.
- 계기의 색 띠와 상태 등으로 한계에 닿았는지 본다. 암반 보기가 "가림"이면 운전자가 실제로 볼 수 있는 계측값만 온다.
- "끝내고 저장"을 누르거나 마지막 공이 끝나면 천공 기록으로 저장되고 결과 화면이 열린다. 저장된 기록에서는 실제 암반을 볼 수 있다.
- 준 명령은 기록의 `scenario.yaml`에 시각과 함께 남는다(`operation.commands`). 그 파일을 `mwd-sim run`으로 다시 실행하면 같은 CSV가 나온다. 배속, 암반 보기, 보는 자리, 자동 진행은 기록에 남지 않고 결과도 바꾸지 않는다.
- 서버는 천공을 한 번에 넷까지 열어 둔다. 5분 동안 화면이 붙어 있지 않은 천공은 닫힌다.

기록은 두 곳에서 다시 본다. 운전석 화면의 다시 보기(§2.4)는 천공기와 계기로, 기록 보기(§2.6)의 시간 축은 트랙으로 보인다.
시뮬레이터의 시간 기록, 직접 운전의 기록, 가져온 시간 로그가 모두 같은 방식으로 재생된다.

## 8. 운전 방법 비교

"분석 ▾"의 "운전 방법 비교"(코드의 말로는 전략 비교)에서 기준 현장 설정을 고르고 변형을 더한다. 변형 하나는 바꿀 값의 목록이다.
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
- 결과는 변형별 운전 지표다: 신규 굴진, 총 시간과 굴진 시간, 생산성, 에너지, 비트 교체, 로드 교체, 한계 도달과 재밍 방지 횟수, 세척·정지·재진입, 깨끗한 구간의 비율. 값은 `report/kpi.py`가 측정 자료에서 계산한다. 마모 지표만 정답 자료로 계산하고, "실제 암반(마모) 포함"을 켰을 때만 나온다.
- 아래쪽에서 공을 골라 변형들의 로그를 겹쳐 본다.
- 변형의 계산 결과는 천공 기록에 `<비교 이름>-<변형 이름>`으로 남는다.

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
- 기록 보기에서 "예측"을 켠다. 다시 보기에서는 예측 표가 있으면 로그 옆에 함께 나온다. `mwd-sim check`는 형식(열, 형, 키 중복, 공 이름)만 본다.
- 시뮬레이터는 이 표를 만들지 않고 값을 평가하지도 않는다.

## 11. 문제가 생기면

| 증상 | 확인할 것 |
|---|---|
| `/`에 "화면 묶음이 없습니다"가 나온다 | `mwd-sim serve --build`로 띄우거나 `web/`에서 `npm ci && npm run build` |
| `mwd-sim serve`가 웹 패키지가 없다고 한다 | `pip install -e ".[web]"` |
| 검증이 설정값이 한계 밖이라고 한다 | `mwd-sim equipment --scenario FILE`로 한계와 출처를 본다 |
| 가져온 로그에 오류가 많다 | 대응표의 `scale`과 단위, `pressure: gauge`를 확인한다. `mwd-sim check DIR` |
| 시간 영역 실행이 오래 걸린다 | 공 수를 줄인다. 준정적 엔진은 공 수백 개를 1초 안에 계산한다 |
| 천공 화면에 "끝났거나 오래 비워 두어 닫혔습니다"가 나온다 | 화면이 5분 동안 붙어 있지 않으면 서버가 천공을 닫는다. 현장 선택에서 다시 연다 |
| "천공 시작"이 열 수 없다고 한다 | 천공은 한 번에 넷까지 열린다. 다른 창의 천공을 "끝내고 저장"으로 닫는다 |
| 발표 모드에서 전체 화면이 되지 않는다 | 브라우저가 막은 것이다. 위쪽 띠는 숨겨지므로 브라우저의 전체 화면 키(F11)를 함께 쓴다 |
| 단축키가 듣지 않는다 | 숫자 칸이나 목록에 초점이 있으면 듣지 않는다. 빈 곳을 한 번 누른다 |
