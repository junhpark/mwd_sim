# CSV 가져오기 예시

현장 단위와 제조사식 열 이름으로 된 깊이 로그와 시간 로그를 데이터 계약 형식으로 바꾸는 예시다.
`vendor_log.csv`와 `vendor_time_log.csv`는 실제 자료가 아니다. 시뮬레이터 출력의 일부를 대응표의 열 이름과 단위로 바꿔 만든 가상 자료다.

| 파일 | 내용 |
|---|---|
| `vendor_log.csv` | 가상 원본. 공 3개, 구분자 `;`, 압력은 bar, 천공속도는 m/min, 공기압은 게이지압 |
| `mapping.yaml` | 대응표: 원본 열 → 채널, 단위 환산, 게이지압·절대압, 고정 필드 |
| `vendor_time_log.csv` | 가상 원본. 시간 로그(10 Hz), 공 하나의 처음 3 m. 상태 열의 일부는 원본의 말(`Drilling` 등) |
| `mapping_time.yaml` | 시간 로그 대응표(`table: sample`): 시각 열, 깊이 열, 상태 말, 깊이 로그의 구간 길이, 공칭 기구 치수 |
| `make_example.py` | 시뮬레이터 실행 결과에서 두 원본을 다시 만드는 스크립트 |

```bash
mwd-sim import-csv examples/import/vendor_log.csv \
    --mapping examples/import/mapping.yaml --out out/import_example
mwd-sim check out/import_example
```

시간 로그는 대응표만 바꿔 같은 명령으로 가져온다. `log/sample.csv`와, 거기서 로거의 규칙으로 만든 `log/interval.csv`가 나온다.

```bash
mwd-sim import-csv examples/import/vendor_time_log.csv \
    --mapping examples/import/mapping_time.yaml --out out/import_time_example
```

화면에서는 실행 목록의 "로그 가져오기"로 같은 두 파일을 올린다.

가져온 로그에는 `log/`만 있고 `truth/`는 없다. 좌표와 비트 이력, 교정 정보가 없으므로 품질 비트 64, 128, 1024가 선다.
대응표의 형식은 [docs/DATA_CONTRACT.md](../../docs/DATA_CONTRACT.md) §10에 있다.

원본을 다시 만들려면 아래처럼 한다. 공기압 채널(게이지압 → 절대압 환산)이 있는 `simple_v0` 회전식 시나리오를 쓴다.

```bash
mwd-sim run scenarios/v0/bench_rotary.yaml --out out/v0_bench_rotary --no-plots
python examples/import/make_example.py out/v0_bench_rotary

mwd-sim run scenarios/bench_rotary_time.yaml --out out/bench_rotary_time --no-plots
python examples/import/make_example.py out/bench_rotary_time
```
