# mwd_sim

천공기와 암반 조건을 입력하면 MWD(Measurement While Drilling) 로그를 만들어 내는 시뮬레이터입니다.
가상의 3차원 암반(연암·보통암·경암, 파쇄대, 공동)에 발파공을 뚫을 때 천공속도, 추력(피드), 토크 등이 어떻게 변하는지를 물리 모형으로 계산합니다.

A forward simulator that generates Measurement-While-Drilling logs (penetration rate, feed force, torque, …) from a drill-rig model and a synthetic 3D rock-property field.

## 상태

설계와 저장소 골격까지 준비된 단계입니다. 시뮬레이션 엔진은 Phase 1에서 구현합니다.

| 단계 | 내용 | 상태 |
|---|---|---|
| Phase 1 | 시뮬레이션 엔진과 CLI | 준비 완료, 구현 전 |
| Phase 2 | 웹 시뮬레이터(3D 지질·천공 화면) | 예정 |
| Phase 3 | 데이터셋 일괄 생성, 시나리오 확장, 배포 | 예정 |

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

이 저장소는 암반에서 천공 로그를 만드는 순방향 모형만 다룹니다.
천공 로그에서 암반 물성을 추정하는 방법은 이 저장소의 범위가 아닙니다.

## 시작하기

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

Phase 1이 끝나면 다음과 같이 실행합니다.

```bash
mwd-sim run scenarios/bench_rotary.yaml --out out/bench_rotary
```

## 문서

- [아키텍처](docs/ARCHITECTURE.md)
- [물리 모형](docs/PHYSICS.md)
- [개발 단계](docs/ROADMAP.md)
- [Phase 1 작업 지시서](docs/PHASE1.md)
