# 짤찾기 서비스 배포 + 크롬 확장·에이전트 스킬 계획

작성: 2026-12-18 · 상태: 초안

## 목표와 범위

1. **서비스 배포**: 지금 로컬에서 돌고 있는 검색 API·웹을 공개 도메인에 올린다. 이미지는 오브젝트 스토리지(버킷)에서 서빙한다.
2. **에이전트 스킬**: 에이전트로 콘텐츠를 만드는 사람이 설치하면, 에이전트가 글에서 짤이 들어갈 자리를 고르고 우리 API로 짤을 찾아 넣는다.
3. **크롬 확장**: 글을 쓰다가 텍스트를 선택하고 우클릭 메뉴에서 "짤 찾기"를 누르면, 그 자리에 후보 짤 팝오버가 뜨고 바로 본문에 넣을 수 있다.
4. **회원 기능**(이미지 우클릭 → 내 짤모음 저장)은 별도로 계획한다. 여기서는 배포 구성과 확장 구조에 들어갈 자리만 남긴다.

데이터 수집·분류(크롤러, triage, 검수, 임베딩)는 로컬에 그대로 둔다. 데이터 구조는 나중에 전반적으로 다시 작업할 예정이므로, 이 계획은 지금 구조를 크게 바꾸지 않고 배포할 수 있는 방법을 다룬다.

---

## 1. 배포 구성

### 구성도

```
[로컬]                                       [Cloudflare]                       [Supabase]
crawler → triage → review → embed            img.<도메인>  ← R2 버킷(이미지)
                                  │                ▲
                                  └─ publish ──────┤
                                                   │
                                  └─ publish ──────┼───────────────────────────→ Postgres + pgvector
                                                   │                               (짤 데이터·벡터,
브라우저 / 크롬 확장 / 에이전트 스킬                  │                                나중에 Auth)
   │                                               │                                     ▲
   ├─ <도메인>      → 웹 (Next.js, Workers)          │                                     │
   └─ api.<도메인>  → 검색 Worker ── Workers AI(bge-m3, 검색어 임베딩)                       │
                          └──────────── RPC search_jjal() ──────────────────────────────┘
```

### 구성 요소

| 역할 | 선택 | 이유 |
|---|---|---|
| 이미지 저장·서빙 | **Cloudflare R2** + 커스텀 도메인 `img.<도메인>` | 외부로 나가는 트래픽 요금이 없다. 짤은 블로그·확장·스킬로 퍼져 나가는 트래픽이 핵심이라 이 점이 가장 크다. 무료 범위 10GB이고 지금 이미지는 278MB다 |
| 짤 데이터·벡터 | **Supabase Postgres + pgvector** | 검색(키워드+벡터+순위 합치기)을 SQL 함수 하나로 만들 수 있다. 나중에 회원 기능의 로그인(Supabase Auth)과 권한(RLS)을 그대로 쓴다 |
| 검색 API | **Cloudflare Worker** (TypeScript, Hono) | 서버 관리가 없다. Workers AI, 캐시, 요청 제한을 바로 붙일 수 있다 |
| 검색어 임베딩 | **Workers AI `@cf/baai/bge-m3`** | 지금 쓰는 임베딩 모델과 같은 모델이다. 검색 서버에 torch와 모델(약 2GB 메모리)을 올리지 않아도 된다. 검색어는 짧아서 비용이 거의 없다 |
| 웹 | Next.js를 Cloudflare Workers에 배포(OpenNext 어댑터). Flutter 웹은 정적 파일로 배포 | 계정 하나로 모은다. Next 16.5 호환이 막히면 Vercel로 간다 |
| 수집·분류 | 로컬 유지 + **publish** 단계 추가 | Claude 배치 분류, 검수 UI는 로컬 작업이다. 결과만 올린다 |

### 검토했지만 고르지 않은 것

- **FastAPI를 서버(VPS, Cloudflare Containers)에 그대로 올리기**: 코드 변경은 가장 적다. 하지만 bge-m3와 torch 때문에 메모리 2GB 이상인 서버를 상시 켜 둬야 하고, 컨테이너는 콜드 스타트 때 모델 로딩이 수십 초 걸린다.
- **Cloudflare만 쓰기(D1 + Vectorize)**: Vectorize는 메타데이터를 함께 받을 때 한 번에 50개까지만 돌려준다. 지금 하이브리드 검색은 벡터 후보 300개를 받아 키워드 순위와 합친다. D1은 한국어 부분 일치 검색이 약하고, 회원 로그인도 따로 만들어야 한다.
- **이미지를 Supabase Storage에 두기**: 무료 플랜은 나가는 트래픽 5GB, Pro는 250GB를 넘으면 GB당 $0.09가 붙는다. 이미지 핫링크를 허용하면 비용이 트래픽에 따라 늘어난다.

---

## 2. 데이터 올리기: `pipeline/publish.py`

Supabase와 R2는 **로컬 데이터의 복제본**이다. 기준 데이터는 로컬 `data/pipeline.sqlite`와 이미지 폴더이고, 서비스 쪽이 망가지면 publish를 다시 돌려 채운다.

publish가 하는 일(반복 실행해도 되게, 바뀐 것만 처리):

1. 노출 대상을 계산한다. 지금 `api/main.py`의 `VISIBLE_SQL`과 같은 조건이다.
2. 이미지를 R2에 올린다.
   - 원본: `img/<id>.<확장자>`
   - 썸네일: `thumb/<id>.webp`(긴 변 480px, Pillow로 생성). 그리드는 썸네일을 쓰고, 상세·복사·다운로드는 원본을 쓴다
   - 파일 해시를 비교해 바뀐 것만 올린다. S3 호환 API를 쓴다(`boto3` 의존성 추가)
3. `jjal` 테이블에 upsert한다. 노출 대상에서 빠진 짤은 `hidden = true`로 둔다.
4. `jjal_vector` 테이블에 벡터를 upsert한다.
5. 데이터 버전을 올린다(`meta` 테이블). Worker는 이 버전을 캐시 키에 넣으므로 이전 검색 결과 캐시가 자연스럽게 무효화된다.

비밀값(Supabase service role 키, R2 접근 키)은 로컬 `.env`에 둔다. 지금 `.gitignore`에 `.env`가 없으므로 같이 추가한다.

### DB 스키마 (Supabase)

```sql
create extension if not exists vector;

create table jjal (
  id                  bigint primary key,   -- 서비스 ID (item_id 테이블과 같은 값)
  title               text not null,
  tags                text[] not null default '{}',
  summary             text,
  text_in_image       text,
  situations          text[] not null default '{}',
  emotions            text[] not null default '{}',
  queries             text[] not null default '{}',  -- 검색용(응답에는 안 나감)
  meme_name           text,
  profanity           boolean not null default false,
  width               int,
  height              int,
  image_key           text not null,        -- R2 키
  thumb_key           text not null,
  original_source_url text,                 -- 원작 출처. jjalbang.today 수집분은 전부 null
  upload_date         date,
  hidden              boolean not null default false,  -- 검수 제외·게시 중단
  updated_at          timestamptz not null default now()
);

create table jjal_vector (
  id        bigint not null references jjal(id) on delete cascade,
  kind      text not null check (kind in ('usage', 'visual')),
  embedding halfvec(1024) not null,         -- float16, 지금 로컬 저장 방식과 같다
  primary key (id, kind)
);
create index on jjal_vector using hnsw (embedding halfvec_cosine_ops);

create table meta (key text primary key, value text not null);  -- data_version 등
```

크기: 지금 약 4,900짤 × 2종 × 1024차원 × 2바이트 ≈ 20MB. 4만 짤이 되어도 인덱스를 포함해 수백 MB 수준이다.

jjalbang.today 페이지 주소(지금의 `sourceUrl`)는 서비스 DB에 올리지 않는다. 출처 정책에 따라 원본 출처가 아니기 때문이다. 수집 이력은 로컬 DB에만 남는다.

---

## 3. 검색 API (Cloudflare Worker)

### 엔드포인트

지금 FastAPI와 같은 경로를 쓴다: `GET /api/search`, `GET /api/items/{id}`, `GET /api/stats`. 검색 파라미터(`q, offset, limit, safe`)도 같다. 비교 실험용 `mode`, `model` 파라미터는 서비스 API에서 뺀다. 형식 필터(`media`)는 움짤을 서비스에서 뺐으므로 받기만 하고 무시한다.

### 응답 `Item` 변경

| 필드 | 변경 |
|---|---|
| `imageUrl` | R2 절대 주소(`https://img.<도메인>/img/...`). R2 버킷에 CORS(GET 전체 허용)를 걸어, 웹에서 이미지를 받아 PNG로 바꿔 복사하는 기능이 그대로 동작한다. Next의 `/media` 프록시는 없앤다 |
| `thumbUrl` | 추가. 그리드용 썸네일 |
| `pageUrl` | 추가. 우리 사이트 상세 주소 `https://<도메인>/jjal/<id>` |
| `originalSourceUrl` | 추가. 원작 출처, 없으면 `null`(지금은 전부 `null`) |
| `attributionUrl` | 추가. `originalSourceUrl ?? pageUrl`. 확장과 스킬은 출처를 표기할 때 이 값만 쓴다 |
| `sourceUrl` | 삭제. 웹·Flutter의 "원본 보기"는 `originalSourceUrl`이 있을 때만 보이게 바꾼다 |
| `videoUrl`, `mediaType` | 움짤을 서비스에서 뺐으므로 삭제(`mediaType`은 클라이언트 정리 전까지 `"image"` 고정으로 둬도 됨) |

웹(`web/src/lib/api.ts`, `DetailView.tsx`, `actions.ts`)과 Flutter(`api.dart`, `actions.dart`)를 이에 맞춰 고친다. `docs/ui-spec.md`의 API 절도 함께 고친다.

### 검색 흐름

1. `q` 앞뒤 공백 정리, 최대 200자로 자르기
2. 캐시 확인: Cloudflare Cache API, 키 = 정규화한 검색어 + 필터 + `data_version`, 10분
3. `q`가 비어 있으면 최신순. 아니면 Workers AI bge-m3로 검색어 임베딩
4. Supabase RPC `search_jjal(q, q_embedding, safe, offset, limit)` 한 번 호출. 이 SQL 함수가 지금 `api/main.py`의 로직을 그대로 옮긴다.
   - 키워드 순위: 필드별 가중치(제목·밈 이름 3, 태그·상황 2, 감정·짤 속 글자 1.5, 요약 1), 한 글자 단어 제외, 맞은 단어 비율, 제목 구절 일치 가산
   - 벡터 순위: `max(usage 유사도, visual 유사도 × 0.95)`, 상위 300개
   - 두 순위를 RRF(k=60)로 합쳐 정렬, 전체 개수와 함께 반환
   - 지금 짤 수(수천~수만 개)에서는 키워드 쪽을 전체 스캔해도 수 ms 수준이다. 느려지면 `pg_trgm` 인덱스를 붙인다
5. `/api/items/{id}`의 비슷한 짤은 벡터 이웃 조회 SQL 함수 `related_jjal(id, n)`로 만든다

### 그 밖의 설정

- **CORS**: 읽기 전용 공개 엔드포인트는 GET 전체 허용. 쿠키를 쓰지 않는다. 회원 API는 나중에 허용 출처를 따로 둔다
- **요청 제한**: Workers Rate Limiting으로 IP당 분당 60회부터 시작해 조정
- **호출 채널 집계**: `client=web|ext|skill` 파라미터를 받아 Workers Analytics Engine에 개수만 기록한다. 검색어와 사용자를 엮어 저장하지 않는다
- **Supabase 접근**: Worker 비밀값에 키를 두고 PostgREST RPC로 호출한다. 테이블은 RLS로 막고, `search_jjal`·`related_jjal` 함수만 열어 둔다

### 옮겨도 품질이 같은지 확인

1. **임베딩 호환**: 같은 텍스트 100개를 로컬 sentence-transformers bge-m3와 Workers AI bge-m3로 각각 임베딩해 코사인 유사도를 비교한다. 평균 0.99 이상이면 로컬에서 만든 벡터를 그대로 올린다. 아니면 문서 쪽 벡터도 Workers AI로 다시 만든다(전체 약 1만 개 텍스트, 약 100만 토큰, 비용 1센트 수준). 이때 `pipeline/embed.py`에 Workers AI 제공자를 추가한다.
2. **검색 결과**: `eval/run_eval.py --api <스테이징 Worker 주소>`로 지금 FastAPI와 같은 평가셋을 돌려 Recall@10, MRR, nDCG@10을 비교한다. 차이가 0.02 이내면 넘어간다.
3. **문장형 검색어**: 블로그 본문에서 뽑은 "선택 문장" 형태 쿼리 20~30개를 평가셋에 추가한다. 확장에서 들어올 입력 형태다. 결과가 나쁘면 그때 긴 문장을 상황 한 줄로 바꾸는 단계(`rewrite=1`, Workers AI의 작은 LLM)를 붙인다.

전환 후 FastAPI(`api/`)는 임베딩 모델 비교 같은 로컬 실험용으로만 남긴다. 서비스에 대한 판단(평가 수치 등)은 항상 Worker 기준으로 한다.

---

## 4. 웹 배포

- 도메인: `<도메인>` 웹, `api.<도메인>` 검색 Worker, `img.<도메인>` R2. 도메인 DNS는 Cloudflare에 둔다.
- Next.js는 OpenNext 어댑터(`@opennextjs/cloudflare`)로 Workers에 올린다. 지금 설정(`cacheComponents`, `partialPrefetching`, Next 16.5)이 돌아가는지 먼저 짧게 확인하고, 막히면 Vercel로 간다. Vercel 무료(Hobby) 플랜은 비상업 용도만 허용하므로 광고 등을 붙이면 Pro가 필요하다.
- `next.config.ts`의 `/api` 리라이트는 Worker 주소로 바꾸고, `/media` 리라이트는 지운다.
- 상세 페이지 `/jjal/[id]`는 서버에서 그려 공유 미리보기(OG 이미지·제목)가 나오게 한다. 확장과 스킬이 출처 링크로 이 주소를 쓰므로 중요하다.
- Flutter 웹은 빌드 결과(정적 파일)를 Workers 정적 자산으로 올린다. 두 웹 중 무엇을 기본으로 서비스할지는 정해야 한다.

### 오픈 전에 있어야 하는 것

- **게시 중단 요청**: 사이트 하단 링크 → 신청 폼(짤 주소, 사유, 연락처). 처리는 로컬 검수 UI에서 `takedown` 표시 → publish가 DB에서 숨기고 R2에서 파일을 지우고 데이터 버전을 올린다. 처리 기록을 남긴다.
- **이용약관, 개인정보 처리방침** 페이지. 크롬 웹스토어 제출에도 필요하다.
- **스테이징 환경**: Supabase 프로젝트 2개(무료 플랜도 2개까지 가능), R2 버킷 2개, Worker 환경 2개(staging, production).
- **백업**: 로컬 `data/`는 git에 없다. `pipeline.sqlite`를 주기적으로 R2 `backup/`에 올린다.
- **모니터링**: 처음에는 Workers 로그·분석과 Supabase 대시보드로 충분하다. 오류 알림은 사용량을 보고 붙인다.

### 비용 (지금 규모 기준)

| 항목 | 무료 범위 | 예상 |
|---|---|---|
| R2 | 저장 10GB, 읽기 월 1,000만 회, 나가는 트래픽 무료 | 0원. 이미지 앞단 CDN 캐시로 읽기 횟수도 줄어든다 |
| Workers | 하루 10만 요청 | 오픈 후 Paid $5/월 권장(요청 한도, 로그 보존) |
| Workers AI | 하루 1만 뉴런. bge-m3는 100만 토큰당 약 1,075뉴런 | 짧은 검색어 기준 하루 수십만 건까지 무료 범위 |
| Supabase | DB 500MB, 나가는 트래픽 5GB, **1주 동안 활동이 없으면 일시정지** | 개발 중 무료, 공개 오픈 때 Pro $25/월. 검색 응답도 트래픽에 잡히므로 Worker 캐시가 중요하다 |

합계: 오픈 전 0원, 오픈 후 약 $30/월 + 도메인.

---

## 5. 에이전트 스킬

만드는 비용이 가장 적고, 배포한 API를 처음 실제로 쓰는 사례라서 빠진 것을 찾기에 좋다. 배포(1~4절) 다음 순서로 만든다.

### 구조

```
skills/zzal-finder/
  SKILL.md          # 언제 쓰는지 + 작업 순서
  scripts/zzal.py   # 표준 라이브러리만 쓰는 CLI (search / get / download)
  references/api.md # 응답 필드 설명, 에이전트가 필요할 때만 읽음
```

Agent Skills 형식(`SKILL.md` + frontmatter)을 따르면 Claude Code 말고도 이 형식을 읽는 다른 에이전트 도구에서 쓸 수 있다.

### `scripts/zzal.py`

- `search "<상황 문장>" [--limit 5] [--safe]`: 에이전트가 고르는 데 필요한 필드만 JSON으로 출력한다. `id, title, summary, situations, emotions, textInImage, profanity, imageUrl, pageUrl, originalSourceUrl, attributionUrl, width, height`
- `get <id>`: 짤 하나와 비슷한 짤
- `download <id> --out <폴더>`: 파일로 저장하고 저장 경로를 출력
- API 주소는 `ZZAL_API_BASE` 환경변수로 받고, 기본값은 배포 주소. 요청에 `client=skill`을 붙인다
- Python 표준 라이브러리(`urllib`, `json`, `argparse`)만 쓴다. 사용자 환경에 아무것도 설치하지 않게 하기 위해서다

### `SKILL.md` 작업 순서

1. 글을 읽고 짤을 넣을 자리를 정한다. 기본은 글 길이에 따라 2~5곳이고, 감정이 드러나거나 반전·웃음 포인트가 있는 곳을 고른다. 모든 문단에 넣지 않는다.
2. 자리마다 검색어를 **"~할 때" 형태의 상황 문장**으로 쓴다. 우리 데이터의 `situations`가 이 형태라서 결과가 잘 맞는다.
3. `search`로 후보 5개를 받는다. 사용자가 따로 말하지 않으면 `--safe`(비속어 제외)를 쓴다.
4. `summary`, `situations`, `textInImage`를 보고 고른다. 이미지를 볼 수 있는 에이전트라면 받아서 직접 확인해도 된다. 맞는 게 없으면 검색어를 바꿔 한 번 더 찾고, 그래도 없으면 그 자리는 건너뛴다.
5. 같은 짤을 두 번 쓰지 않는다.
6. 기본은 `download`로 받아 글의 이미지 폴더에 저장한다(예: `assets/`, `images/`. 프로젝트에 있는 폴더를 따른다). 핫링크를 허용하기로 하면 사용자가 원할 때 `imageUrl`을 바로 넣는 방식도 쓴다.
7. 글 형식에 맞게 넣는다: Markdown `![제목](경로)`, HTML `<img>`, MDX 등. alt 텍스트는 `title`을 쓴다.
8. 짤 바로 아래에 출처를 한 줄 남긴다. 링크는 `attributionUrl`을 쓴다.
   - 원본 출처가 있을 때: `출처: [<원본 도메인>](<originalSourceUrl>)`
   - 없을 때: `출처: [짤찾기](<pageUrl>)`
   - HTML이면 `<figcaption>` 등 그 글의 기존 캡션 방식을 따른다.
9. 끝나면 넣은 위치, 고른 짤, 검색어를 사용자에게 짧게 보고한다.

### 배포

- GitHub 저장소에 올리고, Claude Code 플러그인 마켓플레이스 형식(`.claude-plugin/marketplace.json`)으로도 설치할 수 있게 한다.
- MCP 서버(`search_jjal`, `get_jjal` 도구)는 2차로 미룬다. 스킬 사용 반응을 보고, Claude Desktop이나 Cursor 쪽 요청이 있으면 같은 API를 감싸서 만든다. Worker에 MCP 엔드포인트를 붙이는 방식이면 서버를 따로 띄우지 않아도 된다.

### 검증

- 샘플 글 3~4개(블로그 후기, 카드뉴스 원고, 유튜브 대본)로 스킬을 돌려 본다.
- 볼 것: 짤 개수가 적당한지, 상황과 맞는지, 중복은 없는지, 파일 경로와 삽입 문법, 출처 줄이 맞는지.
- `skill-creator`의 평가 기능으로 같은 샘플을 반복 실행해 결과를 비교한다.

---

## 6. 크롬 확장 MVP: 선택 → 후보 → 복사·끌어놓기

### 기술 선택

- Manifest V3, TypeScript
- 빌드: WXT(MV3 매니페스트 생성, 개발 중 자동 새로고침). 의존성을 줄이고 싶으면 Vite + 직접 쓴 manifest로 바꿔도 된다
- 팝오버 UI는 Shadow DOM 안에 그린다. 블로그 페이지 CSS와 서로 섞이지 않게 하기 위해서다. 프레임워크 없이 작은 TS로 시작한다(카드 6개 그리드 수준)

### 구조

```
extension/
  wxt.config.ts
  src/
    entrypoints/
      background.ts      # 우클릭 메뉴 등록, 클릭 시 해당 프레임에 팝오버 주입
      popover/           # 주입되는 팝오버 (Shadow DOM)
      options/           # 설정: 순한 맛 기본값, 후보 개수
    lib/
      api.ts             # 검색 호출 (client=ext)
      clipboard.ts       # web/src/lib/actions.ts 의 toPng·copyImage 이식
      insert/            # 에디터별 삽입 어댑터 (7절)
```

### 권한

- `contextMenus`, `storage`, `activeTab`, `scripting`
- `<all_urls>` 상시 content script는 쓰지 않는다. 메뉴를 누를 때만 `activeTab` + `scripting.executeScript`로 주입한다. 설치할 때 "모든 사이트의 데이터 읽기" 경고가 뜨지 않고, 웹스토어 심사도 쉽다.
- `host_permissions`에는 `api.<도메인>`, `img.<도메인>`만 넣는다.

### 동작 흐름

1. 텍스트를 선택하고 우클릭 → "짤 찾기: '<선택 앞부분>'"
2. background가 `info.selectionText`와 `info.frameId`를 받아, **그 프레임에** 팝오버 스크립트를 주입한다. 네이버 블로그처럼 에디터가 iframe 안에 있는 경우를 위해서다.
3. 팝오버는 선택 영역(`getSelection().getRangeAt(0).getBoundingClientRect()`) 근처에 뜬다. 선택 범위는 나중에 삽입할 때 쓰도록 저장해 둔다.
4. 검색어는 선택 텍스트를 앞뒤 공백 정리 후 200자로 자른다. 후보 6개를 2×3 그리드(썸네일)로 보여준다. 로딩 중에는 스켈레톤을 보이고, 결과가 없으면 "다른 문장을 선택해 보세요"를 띄운다.
5. 카드마다 동작:
   - **복사**(기본): 원본 이미지를 PNG로 클립보드에 넣고 "본문에 Ctrl+V 하세요" 안내. 거의 모든 에디터에서 된다.
   - **끌어놓기**: 카드를 에디터로 끌면 이미지 파일로 들어간다(`dragstart`에서 `dataTransfer.items.add(file)`).
   - **사이트에서 보기**: `pageUrl` 새 탭
   - 복사·끌어놓기 뒤 토스트에 **"출처 링크 복사"** 버튼을 단다(`attributionUrl`). 클립보드에는 이미지 한 장만 넣을 수 있어서 출처는 따로 복사한다. 이미지와 출처를 한 번에 넣는 건 7절 직접 삽입에서 한다.
6. 하단에 "더 보기"(우리 사이트 검색 결과로 이동)와 순한 맛 토글
7. Esc, 바깥 클릭, 스크롤 시 닫는다. 화살표 키로 카드를 옮기고 Enter로 복사한다.

### 먼저 확인할 것 (스파이크, 1~2일)

구현 전에 작은 테스트 확장으로 확인한다. 결과에 따라 위 흐름을 고친다.

- `activeTab`으로 iframe 안(네이버 SmartEditor ONE, 티스토리) 프레임에 주입이 되는가
- 팝오버 버튼 클릭 직후 클립보드 이미지 쓰기가 되는가(페이지 포커스, 사용자 동작 조건)
- 끌어놓기로 넣은 파일을 각 에디터가 업로드하는가
- 대상 에디터: 네이버 블로그, 티스토리, 브런치, velog, 워드프레스(Gutenberg), 노션

### 검증

- 위 6개 에디터에서 "선택 → 복사 → 붙여넣기"와 "끌어놓기"가 되는지 표로 정리
- 웹스토어 제출 준비: 개인정보 처리방침(선택한 텍스트가 검색을 위해 서버로 전송된다는 점과 저장하지 않는다는 점), 단일 목적 설명, 권한별 사용 이유

---

## 7. 크롬 확장: 에디터에 바로 넣기

MVP를 써 보고 붙여넣기가 번거롭다는 반응이 있으면 진행한다.

- 어댑터 인터페이스: `{ match(location, editableEl): boolean; insert(file, item, range): Promise<boolean> }`
- 순서: 맞는 어댑터를 찾아 `insert` → 실패하거나 맞는 어댑터가 없으면 복사로 대체하고 안내
- 1차 어댑터:
  - 일반 리치 에디터: 저장한 범위에 커서를 되돌린 뒤 파일이 담긴 합성 `paste` 이벤트를 보낸다
  - Markdown 에디터(velog 등): `![제목](imageUrl)` 텍스트를 넣는다. 우리 R2 이미지를 직접 불러가므로 핫링크를 허용하기로 정한 뒤에 켠다
- 이미지 바로 아래에 출처 한 줄(스킬과 같은 형식, `attributionUrl`)을 함께 넣는다. 설정에서 끌 수 있게 한다
- 사용량이 많은 에디터 1~2개만 만들고, 나머지는 복사로 둔다. 에디터가 바뀌면 어댑터가 깨지므로 개수를 늘리지 않는다.

---

## 8. 이후: 회원 기능 (별도 계획)

배포 구성에서 미리 맞춰 둔 것:

- 로그인은 Supabase Auth(구글·카카오 등 소셜 로그인), 데이터 권한은 RLS
- 회원이 저장한 이미지는 R2 `user/<회원 ID>/...`에 둔다
- 같은 크롬 확장에 넣는다. 확장을 두 개로 나누지 않는다. 메뉴 등록은 `background.ts` 한곳에 모으고, API 클라이언트에 인증 헤더를 넣을 자리를 둔다

기능 방향:

- 이미지 우클릭 메뉴 "내 짤모음에 저장"(로그인했을 때만 보임)
- 저장한 이미지는 `pipeline/triage.py`로 제목·태그·상황 설명을 자동으로 붙인다
- 저장한 페이지 주소를 원본 출처로 자동 기록하지 않는다. 그 페이지도 퍼온 곳일 수 있어서다. 원본 출처는 사용자가 알 때만 입력하게 한다
- 1차는 비공개 모음집만. 공개 등록은 검수(`review/`) 대기열과 신고·삭제 절차가 생긴 뒤에 연다

---

## 정한 것

- **출처 표기** (2026-12-18): 원본 출처가 있으면 원본, 없으면 우리 사이트 링크(`attributionUrl = originalSourceUrl ?? pageUrl`). jjalbang.today 수집분은 전부 원본 출처 없음으로 본다. jjalbang.today도 출처가 불분명한 짤을 모은 곳이라 그 페이지는 원본 출처가 아니다.
- **이미지는 버킷에 둔다** (2026-12-18): Cloudflare 또는 Supabase 계정 사용. 이 계획은 R2를 제안한다(1절).

## 정할 것

1. **배포 구성**: 1절 구성(R2 + Supabase + Worker + Workers AI)으로 갈지
2. **기본으로 서비스할 웹**: Next.js와 Flutter 중 무엇을 `<도메인>`에 올릴지
3. **이미지 핫링크 허용 여부**: R2는 나가는 트래픽 요금이 없으므로 허용해도 비용 부담은 작다(제안: 허용). 허용하면 스킬의 URL 삽입과 Markdown 에디터 직접 삽입을 켠다
4. **순한 맛 기본값**: 확장과 스킬 모두 비속어 제외를 기본으로 켤지(제안: 켬)
5. **도메인과 이름**: 서비스 도메인, 확장과 스킬 이름
6. **Supabase Pro 전환 시점**: 공개 오픈 때(제안) 또는 사용량을 보고

## 일정 (대략)

| 단계 | 내용 | 기간 |
|---|---|---|
| 1 | 배포 기반: Cloudflare·Supabase 설정, 스키마, `publish.py`, 임베딩 호환 확인 | 3~4일 |
| 2 | 검색 Worker + SQL 함수 + 평가 비교(문장형 평가셋 포함) | 3~4일 |
| 3 | 웹 배포: 도메인, OpenNext 확인, 응답 형식 변경 반영, 게시 중단·약관 페이지 | 2~3일 |
| 4 | 에이전트 스킬 + 샘플 검증 | 2~3일 |
| 5a | 확장 스파이크 | 1~2일 |
| 5b | 확장 MVP + 에디터 검증 + 웹스토어 제출 | 1주 |
| 6 | 에디터 직접 삽입 | 반응 보고 결정 |
| 7 | 회원 기능 | 별도 계획 |
