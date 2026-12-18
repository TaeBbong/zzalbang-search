<div align="center">

# 짤찾기

상황을 말로 설명하면 맞는 짤을 찾아 주는 검색 서비스

`월요일 아침 출근하기 싫을 때` `퇴근 직전에 상사가 일 줄 때` `칼퇴하고 신났을 때`

</div>

<p align="center">
  <img src="flutter_app/screenshots/04-detail-desktop.png" alt="짤 상세 화면: 이럴 때 쓰세요, 감정, AI 요약, 이미지 속 글자" width="820">
</p>

블로그, 카드뉴스, 영상을 만들다 보면 상황에 맞는 짤을 넣고 싶은 경우가 많습니다. 그런데 기존 짤 사이트는 제목과 태그로만 찾을 수 있어서 밈 이름을 모르면 찾기 어렵습니다.

짤찾기는 짤마다 언제 쓰면 좋은지를 글로 만들어 두고, 검색어를 그 설명과 비교합니다. 그래서 상황만 적어도 찾을 수 있습니다. 찾은 짤은 이미지 복사 버튼을 눌러 에디터에 바로 붙여 넣으면 됩니다.

---

## 동작 방식

```mermaid
flowchart LR
    A[수집<br/>crawler] --> B[중복 제거<br/>dedup]
    B --> C[AI 분류·설명 생성<br/>triage]
    C --> D[사람 검수<br/>review]
    D --> E[임베딩<br/>embed]
    E --> F[검색 API<br/>api]
    F --> G[웹<br/>Next.js · Flutter]
```

### 1. 이미지만 보고 설명 만들기

원본 사이트의 제목과 태그는 쓰지 않습니다. 비전 모델에 이미지만 주고 아래 항목을 새로 만듭니다.

| 항목 | 예 |
|---|---|
| 제목 | 축구 같이 못하겠다는 분노 |
| 쓰기 좋은 상황 | 동료의 실수로 일이 꼬여서 화가 났을 때 |
| 감정 | 분노, 당황, 체념 |
| 이미지 속 글자 | 아 죄송합니다..! |
| 그 밖에 | 예상 검색어, 밈 이름, 요약, 태그 |

같은 단계에서 노출 여부(keep / drop / unsure)도 판정합니다. 일반인 얼굴 사진(초상권), 연예인 화보·직캠, 선정적·잔인한 이미지, 혐오·정치·논란성 밈, 광고, 저품질 이미지는 drop으로 빠지고, 사람은 unsure만 골라 검수하면 됩니다. 비속어가 들어간 짤은 표시해 두었다가 "순한 맛"에서 뺍니다.

분류는 Claude API(Batches)나 로컬 모델 서버(vLLM 등 OpenAI 호환 API)로 돌립니다.

### 2. 임베딩 두 종류

| 종류 | 무엇을 담나 | 받는 검색어 |
|---|---|---|
| usage | 쓰기 좋은 상황, 감정, 예상 검색어, 밈 이름 | "월요일 아침 출근하기 싫을 때" |
| visual | 제목, 요약, 이미지 속 글자, 태그 | "놀란 고양이" |

검색어는 대부분 상황 설명이라 usage를 우선합니다. 짤 점수는 `max(usage, visual × 0.95)`입니다. 모델은 `BAAI/bge-m3`(1024차원)이고, 벡터는 정규화한 float16으로 저장합니다.

### 3. 하이브리드 검색

키워드 검색은 제목·밈 이름·태그·상황 문장에 필드별 가중치를 주고, 단어가 맞는 만큼 점수를 매깁니다. 밈 이름 같은 고유명사는 이쪽에서 잘 찾습니다. 벡터 검색은 검색어 임베딩과 짤 임베딩의 코사인 유사도로 찾기 때문에, 같은 상황을 다른 말로 적어도 찾습니다. 두 순위는 RRF(Reciprocal Rank Fusion, k=60)로 합칩니다.

### 4. 중복 제거

같은 짤이 여러 사이트에서 리사이즈·재압축된 채로 돌아다니기 때문에 파일 해시로는 잡을 수 없습니다. dHash로 후보를 찾고, 128px 흑백으로 줄여 8×8 구역별로 다시 비교합니다. 같은 장면에 자막만 다른 짤은 다른 짤로 남깁니다.

### 5. 검색 품질 평가

검수 UI의 라벨링 화면에서 검색어별 정답 짤을 표시하고, `eval/run_eval.py`로 검색 방식과 임베딩 모델 조합을 Recall@k, MRR, nDCG@10으로 비교합니다.

---

## 폴더 구성

| 폴더 | 내용 |
|---|---|
| [`crawler/`](crawler/) | 짤 수집기(jjalbang.today, 커뮤니티 인기글)와 수집 상태 점검 |
| [`pipeline/`](pipeline/) | 중복 제거(`dedup`), AI 분류·설명 생성(`triage`), 임베딩(`embed`) |
| [`review/`](review/) | 검수 UI와 평가용 라벨링 화면 |
| [`api/`](api/) | 검색 API (FastAPI) |
| [`eval/`](eval/) | 검색 품질 평가 스크립트와 정답 라벨 |
| [`web/`](web/) | 웹 프론트엔드 (Next.js) |
| [`flutter_app/`](flutter_app/) | 웹 프론트엔드 (Flutter Web). Next.js와 같은 API, 같은 기능으로 만들어 비교 중 |
| [`docs/`](docs/) | [UI 명세](docs/ui-spec.md), [배포·추가 도구 계획](docs/plan-launch.md) |

수집한 이미지와 DB(`data/`)는 저장소에 넣지 않습니다.

---

## 로컬에서 실행

필요한 것: Python 3.12+, [uv](https://docs.astral.sh/uv/), Node.js + pnpm. Flutter 웹을 띄우려면 Flutter SDK도 필요합니다.

```bash
uv sync
```

> `pyproject.toml`은 CUDA용 PyTorch를 받도록 되어 있습니다. GPU가 없으면 임베딩과 API를 `ZZAL_EMBED_DEVICE=cpu`로 돌리면 됩니다.

### 데이터 만들기

```bash
# 수집
uv run python crawler/jjalbang.py sitemap
uv run python crawler/jjalbang.py pages
uv run python crawler/jjalbang.py media
uv run python crawler/community.py crawl --source dc,ruliweb

# 분류·설명 생성 (중복 제거는 triage가 시작할 때 같이 돈다)
export ANTHROPIC_API_KEY=...
uv run python pipeline/triage.py submit
uv run python pipeline/triage.py collect
#   또는 로컬 모델 서버로: uv run python pipeline/triage.py local --base-url http://localhost:8001/v1

# 임베딩
uv run python pipeline/embed.py build
```

### 서버 띄우기

```bash
uv run uvicorn api.main:app --port 8000        # 검색 API, 문서는 /docs
uv run uvicorn review.app:app --port 8765      # 검수·라벨링 UI

cd web && pnpm install && pnpm dev             # http://localhost:3000
flutter run -d chrome --dart-define=API_BASE=http://localhost:8000   # flutter_app/ 에서
```

### 평가

```bash
uv run python eval/run_eval.py --api http://127.0.0.1:8000
```

### 검색 API

| 엔드포인트 | 설명 |
|---|---|
| `GET /api/search?q=&offset=0&limit=40&safe=false` | `q`가 비면 최신순. `safe=true`면 비속어 짤 제외 |
| `GET /api/items/{id}?related=12` | 짤 하나 + 비슷한 짤 |
| `GET /api/stats` | 짤 개수, 임베딩 현황 |

응답 필드는 [UI 명세](docs/ui-spec.md#api-공용-apimainpy)에 정리되어 있습니다.

---

## 추가 도구 (준비 중)

검색 사이트에 들어오지 않아도, 글을 쓰는 자리에서 바로 짤을 찾을 수 있게 하는 도구들입니다. 자세한 설계는 [배포·추가 도구 계획](docs/plan-launch.md)에 있습니다.

### 크롬 확장: 선택한 문장으로 짤 찾기

블로그 에디터에서 문장을 선택하고 우클릭 → "짤 찾기"를 누르면 그 자리에 후보 짤이 뜹니다. 고른 짤은 복사해서 붙이거나 에디터로 끌어다 놓으면 됩니다. 네이버 블로그, 티스토리, 브런치, velog, 워드프레스, 노션에서 동작을 확인할 예정입니다.

### 에이전트 스킬: 글에 짤 넣기

콘텐츠를 에이전트로 만드는 분들을 위한 스킬입니다. 에이전트가 글에서 짤이 들어갈 자리를 고르고, "~할 때" 형태로 검색해 맞는 짤을 받아 넣은 뒤 출처를 남깁니다. Python 표준 라이브러리만 쓰기 때문에 따로 설치할 패키지가 없습니다.

### 회원 짤모음

인터넷을 돌아다니다 마음에 드는 짤을 발견하면 우클릭으로 내 짤모음에 저장합니다. 회원 기능과 함께 만들 예정입니다.

---

## 배포 (계획)

| 역할 | 사용 |
|---|---|
| 이미지 | Cloudflare R2 |
| 짤 데이터·벡터 | Supabase Postgres + pgvector |
| 검색 API | Cloudflare Workers |
| 검색어 임베딩 | Workers AI `@cf/baai/bge-m3` |

수집·분류·검수는 로컬에서 하고, 결과만 R2와 Supabase에 올립니다.

---

## 데이터와 출처

- 수집기는 수집기임을 밝힌 User-Agent를 쓰고, 요청 사이에 지연을 두며, 차단되면 우회하지 않고 멈춥니다. 커뮤니티 수집기는 요청 전에 robots.txt도 확인합니다.
- 원본 사이트의 제목·태그·본문은 서비스에 쓰지 않습니다. 검색에 쓰는 설명은 모두 이미지를 보고 새로 만든 것입니다.
- 짤은 원래 출처가 불분명한 채로 돌아다닙니다. 그래서 짤 모음 사이트에서 가져온 짤도 그 사이트를 원본 출처로 보지 않습니다.
- 다른 곳에 짤을 넣을 때 남기는 출처 링크는, 원본 출처가 확인된 짤이면 원본이고 아니면 짤찾기 상세 페이지입니다.
- 권리자의 게시 중단 요청을 받는 창구는 서비스 공개 전에 만들 예정입니다.
