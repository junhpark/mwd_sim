# CSV 가져오기 예시

현장 단위와 제조사식 열 이름으로 된 깊이 로그를 데이터 계약 형식으로 바꾸는 예시다.
`vendor_log.csv`는 실제 자료가 아니다. 시뮬레이터 출력의 일부를 `mapping.yaml`의 열 이름과 단위로 바꿔 만든 가상 자료다.

| 파일 | 내용 |
|---|---|
| `vendor_log.csv` | 가상 원본. 공 3개, 구분자 `;`, 압력은 bar, 천공속도는 m/min, 공기압은 게이지압 |
| `mapping.yaml` | 대응표: 원본 열 → 채널, 단위 환산, 게이지압·절대압, 고정 필드 |
| `make_example.py` | 시뮬레이터 실행 결과에서 `vendor_log.csv`를 다시 만드는 스크립트 |

```bash
mwd-sim import-csv examples/import/vendor_log.csv \
    --mapping examples/import/mapping.yaml --out out/import_example
mwd-sim check out/import_example
```

가져온 로그에는 `log/`만 있고 `truth/`는 없다. 좌표와 비트 이력, 교정 정보가 없으므로 품질 비트 64, 128, 1024가 선다.
대응표의 형식은 [docs/DATA_CONTRACT.md](../../docs/DATA_CONTRACT.md) §10에 있다.

원본을 다시 만들려면 아래처럼 한다. 공기압 채널(게이지압 → 절대압 환산)이 있는 `simple_v0` 회전식 시나리오를 쓴다.

```bash
mwd-sim run scenarios/v0/bench_rotary.yaml --out out/v0_bench_rotary --no-plots
python examples/import/make_example.py out/v0_bench_rotary
```
