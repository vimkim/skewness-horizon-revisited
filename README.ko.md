<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/hero-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/hero-light.svg">
    <img src="./assets/readme/hero-light.svg" width="100%" alt="skewness-horizon: 2017년 맥길대 FINE 547 원본 아카이브와 2026년 OLTP/OLAP 재검증">
  </picture>
</p>

<p align="center"><a href="./README.md">English</a> · <strong>한국어</strong></p>

이 저장소는 2017년 맥길대학교 FINE 547 학부 연구 원본(`archived-2017-mcgill/`)을 불변 타임캡슐로 보존하고, 2026년 기준 `uv`, `just`, SQLite(OLTP), DuckDB + ZSTD Parquet(OLAP) 스택으로 재검증한 프로젝트입니다. 개별 미국 주식 로그수익률의 왜도가 투자 지평 $n$이 길어질수록 이론식 $1/\sqrt{n}$대로 줄어드는지 다시 검증합니다.

## 동작 구조

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/how-it-works-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./assets/readme/how-it-works-light.svg">
    <img src="./assets/readme/how-it-works-light.svg" width="100%" alt="NASDAQ Trader와 yfinance 데이터를 SQLite OLTP와 DuckDB OLAP로 처리하는 skewness-horizon 데이터 흐름">
  </picture>
</p>

`skewness-horizon`은 NASDAQ Trader 상장 목록에서 미국 보통주를 선별해 SQLite에 종목 카탈로그와 배치 수집 상태를 기록하고, `yfinance`에서 내려받은 수정 일봉을 ZSTD 압축 Parquet으로 저장합니다. DuckDB는 SQL 윈도우 함수로 로그수익률, 단순수익률, 21일 시장 변동성 국면을 계산하며, 통계 엔진이 2017년 원본 재현, 몬테카를로 노이즈 함정 증명, 균형 코호트 감쇠 검정을 수행합니다. 2017년 MATLAB 코드, 논문 PDF, 원본 그림은 `archived-2017-mcgill/` 안에서 SHA-256 해시로 보호됩니다.

## 빠른 시작

```sh
uv sync
just ingest-sample
just reproduce
```

전체 약 2,200개 종목을 수집하려면 `just ingest`를 실행하고, 전체 작업 목록에서 고르려면 `just --choose`를 사용하세요.

## 핵심 결과 (2017 vs 2026)

| 항목 | 2017년 원본 (MATLAB) | 2026년 재검증 (SQLite + DuckDB) |
|---|---|---|
| 데이터셋 | Quandl Wiki EOD (3,194사, 15,153,834행) | NASDAQ + `yfinance` (2,192사, 12,906,385행) |
| 전체 분석 소요 시간 | 140.5분 (전처리 120분 + 로딩 20분 + 계산 30초) | `iusefedorabtw` 기준 10.36초 (813.6배 단축) |
| 2017년 `is1` / `is4` 비율 재현 | 48.89% / 41.95% | 50.46% / 43.76% (코드 한도 256일 기준) |
| 순수 i.i.d. 정규분포 `is1` 통과율 | 미검증 | 6.20% (소표본 노이즈 함정 입증) |
| 균형 코호트 $\lvert G_1 \rvert$ log2 기울기 (1d~256d) | 미검증 (이론 i.i.d. = -0.50) | +0.0408 겹침 (+0.0575 비겹침) |
| 단순수익률 왜도 중앙값 (1d~512d) | 미검증 | +0.3223에서 +1.2074로 상승 (512d 양수 비율 97.1%) |

결론의 방향은 2017년 논문과 같지만, 증명 방식과 세부 판단은 달라졌습니다. 2017년 원본의 비율 검정만으로는 주식이 i.i.d.가 아님을 증명할 수 없었습니다. 비겹침 2배 합산마다 표본 수가 반감하면서 왜도 표준오차가 $\sqrt{n}$으로 커지는 반면 신호는 $1/\sqrt{n}$으로 작아져 순수 i.i.d. 정규분포조차 `is1` 통과율이 6.20%에 그쳤고, `main.m`이 `IHlimit = 10`에 `NaN(1, IHlimit-1)`과 `plot(2:length+1, ...)`을 써서 실제 최대 지평은 256거래일이었는데 논문에는 1024일로 잘못 표기되었기 때문입니다. 두 결함을 제거한 1,535개 균형 코호트 교정 검정에서 비로소 미국 주식 로그수익률이 i.i.d.가 아님이 증명됩니다. 순수 i.i.d. 분포의 부호 있는 왜도는 이론대로 $1/\sqrt{n}$ 감쇠하지만, 실제 주식은 표본이 넉넉한 1~32일 구간(Z-점수 12.35 -> 3.33)에서 부호 있는 왜도 중앙값이 -0.2189에서 -0.5133으로 오히려 2배 이상 깊어지고 $\lvert G_1 \rvert$가 0.5555까지 커집니다(log2 기울기 +0.0408, 윈저화 +0.2562). 아울러 평온한 장세에서는 감쇠가 회복될 것이라는 2017년 논문의 보조 가설은 저변동 국면에서도 기울기 +0.0351이 나오며 기각되었고, 단순 복리수익률은 512일 지평에서 중앙값 +1.2074(97.1% 양수)로 뚜렷하게 우편향 발산했습니다.

<p align="center">
  <img src="./reports/figures/fig2_sampling_noise_trap.png" width="49%" alt="2017년 원본, 2026년 재현, 순수 i.i.d. 몬테카를로 비교">
  <img src="./reports/figures/fig3_log_vs_simple_decay.png" width="49%" alt="균형 코호트 왜도 감쇠 비교 및 로그수익률 대 단순수익률 왜도">
</p>

- 2017년 원본 논문 PDF: [archived-2017-mcgill/main.pdf](./archived-2017-mcgill/main.pdf)
- 2017년 논문·코드 정밀 지적 리포트: [docs/critique-2017.md](./docs/critique-2017.md)
- 2026년 유효성 재검증 리포트: [docs/revalidation-2026.md](./docs/revalidation-2026.md)
- 2017~2026년 시스템 개발자 회고록 및 성능 분해 벤치마크: [docs/retrospective-2017-2026.md](./docs/retrospective-2017-2026.md)

## 사용법과 명령어

| 명령어 | 설명 |
|---|---|
| `just ingest` | 상위 2,200개 미국 보통주 일봉 수집 (SQLite 기반 이어받기 지원) |
| `just analyze` | DuckDB OLAP 집계, 몬테카를로 증명, 변동성 국면 분석 실행 |
| `just plot` | `reports/figures/` 아래 4개 검증 그래프 생성 |
| `just benchmark` | 알고리즘·스토리지·스레드 스케일링 벤치마크 실행 |
| `just status` | SQLite 카탈로그 종목 수와 Parquet 데이터 크기 조회 |
| `just verify-archive` | `archived-2017-mcgill/SHA256SUMS`와 `archive-2017-original` 태그 검증 |
| `just check` | `ruff` 린트, `pytest` 테스트, 아카이브 무결성 일괄 검사 |

## 원본 아카이브 보존

2017년 맥길대 FINE 547 원본 파일(`main.pdf`, `main.m`, `makeFirmsByTicker.m`, `double_ih.m`, 당시 플롯, `README.md`, `test.txt`, macOS `Icon\r`)은 `archived-2017-mcgill/` 디렉토리와 Git 태그 `archive-2017-original`에 그대로 보존되어 있습니다. `just verify-archive`로 언제든 해시 무결성을 확인할 수 있으며, 당시 작업 메모(`load chirp` 비프음, Colemak 타자 연습 흔적 등)는 [archived-2017-mcgill/ARCHIVE_NOTES.md](./archived-2017-mcgill/ARCHIVE_NOTES.md)에 정리했습니다.

## 개발 및 라이선스

`duckdb`, `pyarrow`, `numpy`, `scipy` 바이너리 휠 호환을 위해 `.python-version`은 Python 3.12로 고정되어 있습니다. 변경 후 `just check`로 검사하고, [assets/readme/source/how-it-works.json](./assets/readme/source/how-it-works.json)을 수정했다면 `just readme-diagrams`로 SVG를 다시 생성하세요. 소스 코드와 문서는 MIT 라이선스를 따르며, 원본 출처 정보는 [archived-2017-mcgill/ARCHIVE_NOTES.md](./archived-2017-mcgill/ARCHIVE_NOTES.md)에 있습니다.
