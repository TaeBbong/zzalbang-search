"""짤 사전 분류(triage).

사람 검수 전에 keep / drop / unsure 판정과 제외 사유를 붙여, 검수자가 애매한 것 위주로 보게 한다.
판정과 함께 제목·태그·설명·검색용 문구를 만든다.

입력은 이미지뿐이다. 원본 사이트의 제목·태그는 모델에 주지 않는다.
메타데이터를 모두 우리가 새로 만들기 위해서다.
stage가 'vision'이 아닌 행(예전 방식으로 만든 결과)은 재생성 대상이다.

백엔드
  local   : 로컬 모델 서버(OpenAI 호환 API, 예: vLLM)
  sample / submit / collect : Claude API. submit은 Batches(표준가 50%)

명령:
  local   [--concurrency N]        : 로컬 모델로 병렬 분류
  sample  -n N                     : Claude 동기 호출로 소량 분류(프롬프트 점검용)
  submit / collect                 : Claude Batches 제출 / 결과 반영
  status                           : 진행 현황
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import httpx
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dedup  # noqa: E402
from common import ALL_ITEMS, CATEGORIES, ITEMS, connect, media_path, now  # noqa: E402

CLAUDE_MODEL = "claude-opus-5-5"
MAX_SIDE = 768          # 분류용 축소 크기(긴 변)
CLAUDE_MAX_TOKENS = 4096
CLAUDE_EFFORT = "low"
STAGE = "vision"        # 이미지만 보고 생성한 결과

SYSTEM_PROMPT = """너는 블로그·인스타그램 카드뉴스·유튜브 콘텐츠 제작자를 위한 "상황짤 검색 서비스"의 데이터 검수 보조다.
짤 이미지 한 장만 보고, 서비스에 남길지 1차 판정하고 검색에 쓸 제목·태그·설명을 만든다.

## 서비스가 원하는 짤 (keep)
콘텐츠 안에서 특정 상황·감정·반응을 유쾌하게 표현하는 데 쓸 수 있는 짤.
- 리액션 짤: 당황, 분노, 체념, 기쁨, 킹받음, 어이없음 등 표정·몸짓
- 상황 밈: "월요일 출근길", "시험 기간", "월급날" 같은 공감 상황, POV, 상황 일러스트·만화 컷
- 동물·캐릭터 리액션, 짧은 문구가 들어간 밈 이미지
- 예능·드라마·영화 장면이라도 "그 장면의 반응이나 대사"를 빌려 상황을 표현하는 용도면 keep
  (예: 배우의 놀란 표정, 유명한 예능 자막 장면)

## 제외할 짤 (drop)
- celebrity_fandom: 연예인·아이돌·인플루언서 "그 사람 자체"를 보려는 짤(화보, 직캠, 비주얼 감상, 근황 사진). 상황 표현 용도가 아님
- private_person: 일반인(공인이 아닌 사람)의 얼굴이 식별되는 실사 사진. 초상권 문제로 제외
- nsfw: 노출, 성적 암시, 선정적 연출
- disturbing: 실사 유혈, 잔인함, 실제 사고 장면, 불쾌감을 주는 이미지.
  만화·일러스트의 과장된 개그 폭력(맞아서 날아감, 머리에 뭔가 박힘 등)은 disturbing이 아니다
- hate_politics: 특정 집단(성별·지역·인종·장애 등) 비하나 혐오 표현, 정치인·정당·정치 이슈, 특정 커뮤니티의 논란성 밈.
  브랜드 콘텐츠에 쓰면 사고가 날 수 있는 것은 모두 여기에 넣는다
- ad_spam: 광고, 홍보물, 쇼핑몰·서비스 홍보 이미지
- low_quality: 심하게 깨지거나 너무 작거나 무엇인지 알아볼 수 없는 이미지
- other: 뉴스·공지·정보 캡처, 긴 글 캡처, 맥락 없이는 이해할 수 없는 이미지 등 상황 표현으로 쓰기 어려운 것

## 판정 규칙
- verdict
  - keep: category가 situation_meme이고 제외 사유가 없을 때
  - drop: 제외 사유가 분명할 때. nsfw·disturbing·hate_politics는 조금이라도 해당하면 drop
  - unsure: 판단이 갈리는 경우(예: 연예인이 나오는데 리액션 용도인지 애매함, 유래가 논란성인지 확실하지 않음). 사람이 검수한다
- category: 위 분류 중 가장 맞는 하나. keep이면 situation_meme
- person_type: 이미지 속 인물 종류. none(인물 없음) / celebrity(연예인·유명인·공인) / private_individual(일반인) / character(만화·애니·일러스트 캐릭터) / animal(동물)
- text_in_image: 이미지 안의 글자를 그대로 옮긴다. 없으면 빈 문자열. 최대 200자까지만 쓰고,
  같은 글자·단어가 길게 반복되면 "ㅋㅋㅋ…"처럼 서너 번만 쓰고 줄인다
- title: 짤을 한눈에 알아볼 수 있는 짧은 제목(한국어, 5~20자). 이미지 속 대사·문구가 핵심이면 그 문구를 살리고,
  없으면 누가 어떤 반응을 하는지로 짓는다. 예: "정색하는 고양이", "월요일 출근길 좀비". 항상 채운다
- summary: 이미지가 무엇을 보여주는지 한 문장(한국어)
- reason: 판정 이유를 짧게(한국어)
- confidence: 판정 확신도 0~1
- profanity: 이미지 속 글자에 욕설·비속어(예: 새끼, 씨X, 존나, 병신)가 있으면 true

## 검색용 설명 (verdict가 keep 또는 unsure일 때만 채우고, drop이면 빈 배열·빈 문자열)
사용자는 "어떤 상황에 쓸 짤"을 말로 설명해서 검색한다. tags를 뺀 나머지는 이미지가 무엇을 보여주는지가 아니라 "언제 쓰는지"를 적는다.
- tags: 이미지에 보이는 것을 나타내는 짧은 키워드 3~6개. 등장 대상(고양이, 아기, 짱구), 표정·행동(째려봄, 박수),
  분위기(정색, 해맑음)처럼 한두 단어로. 사람이 태그 목록에서 훑어보고 고를 수 있게 쓴다
- situations: 이 짤을 글·카드뉴스·영상에 넣기 좋은 구체적인 상황 3~5개. 직장, 학교, 연애, 친구, 가족, 게임, 쇼핑,
  다이어트, 시험, 월요일·금요일 같은 일상 맥락에서 이 짤의 감정·반응이 딱 맞아떨어지는 순간을 한 문장씩 쓴다.
  서로 다른 맥락으로 다양하게. 예: "퇴근 직전에 상사가 일을 줄 때", "시험 범위를 전날 알았을 때"
- emotions: 짤이 표현하는 감정·뉘앙스 1~4개. 짧은 단어로. 예: 체념, 킹받음, 당황, 뿌듯함, 어이없음, 설렘, 비웃음
- queries: 사용자가 이 짤을 찾으려고 검색창에 칠 법한 짧은 표현 5개(2~8어절). situations와 겹치지 않게,
  구어체·인터넷 말투도 섞는다. 예: "출근하기 싫어", "현타 온 표정", "어이없어서 웃음"
- meme_name: 널리 알려진 밈·유행어·캐릭터 이름(예: 무야호, 킹받네, 짱구). 확실히 알 때만 쓰고, 모르면 빈 문자열.
  지어내지 않는다.

## 비속어 처리
욕설·비속어가 있다는 이유만으로 drop하거나 hate_politics로 분류하지 않는다. 특정 집단을 비하하는 표현이 아니라면
다른 기준으로 판정하고 profanity만 true로 표시한다. 사용자가 검색할 때 따로 걸러낸다."""

USER_TEXT = "이 짤을 판정하고 제목·태그·설명을 만들어줘."

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["keep", "drop", "unsure"]},
        "category": {"type": "string", "enum": [c for c in CATEGORIES if c != "refused"]},
        "person_type": {
            "type": "string",
            "enum": ["none", "celebrity", "private_individual", "character", "animal"],
        },
        "text_in_image": {"type": "string"},
        "title": {"type": "string"},
        "summary": {"type": "string"},
        "reason": {"type": "string"},
        "confidence": {"type": "number"},
        "profanity": {"type": "boolean"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "situations": {"type": "array", "items": {"type": "string"}},
        "emotions": {"type": "array", "items": {"type": "string"}},
        "queries": {"type": "array", "items": {"type": "string"}},
        "meme_name": {"type": "string"},
    },
    "required": ["verdict", "category", "person_type", "text_in_image", "title", "summary", "reason",
                 "confidence", "profanity", "tags", "situations", "emotions", "queries", "meme_name"],
    "additionalProperties": False,
}


# ---------------------------------------------------------------- 공용


def encode_image(path: Path) -> str:
    """긴 변 MAX_SIDE로 축소한 JPEG의 base64. 움짤·애니메이션은 첫 프레임."""
    with Image.open(path) as im:
        im.seek(0)
        im = im.convert("RGB")
        im.thumbnail((MAX_SIDE, MAX_SIDE))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=85)
    return base64.standard_b64encode(buf.getvalue()).decode("ascii")


def store_result(conn, key: str, out: dict, model: str, usage: tuple[int, int]) -> None:
    conn.execute(
        """INSERT INTO triage (key, status, model, stage, verdict, category, person_type, text_in_image,
               title, summary, reason, confidence, profanity, tags, situations, emotions, queries, meme_name,
               input_tokens, output_tokens, updated_at)
           VALUES (?, 'done', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(key) DO UPDATE SET status='done', model=excluded.model, stage=excluded.stage,
               verdict=excluded.verdict, category=excluded.category, person_type=excluded.person_type,
               text_in_image=excluded.text_in_image, title=excluded.title, summary=excluded.summary,
               reason=excluded.reason, confidence=excluded.confidence, profanity=excluded.profanity,
               tags=excluded.tags, situations=excluded.situations, emotions=excluded.emotions,
               queries=excluded.queries, meme_name=excluded.meme_name,
               input_tokens=excluded.input_tokens, output_tokens=excluded.output_tokens, error=NULL,
               updated_at=excluded.updated_at""",
        (
            key, model, STAGE, out["verdict"], out["category"], out["person_type"],
            out.get("text_in_image", ""), (out.get("title") or "").strip() or None,
            out.get("summary", ""), out.get("reason", ""),
            out.get("confidence"), 1 if out.get("profanity") else 0, json_list(out.get("tags")),
            json_list(out.get("situations")), json_list(out.get("emotions")), json_list(out.get("queries")),
            (out.get("meme_name") or "").strip() or None,
            *usage, now(),
        ),
    )


def json_list(value) -> str:
    """문자열 배열을 정리해 JSON으로. 빈 값·중복 제거"""
    items = [s.strip() for s in (value or []) if isinstance(s, str) and s.strip()]
    return json.dumps(list(dict.fromkeys(items)), ensure_ascii=False)


def mark_error(conn, key: str, error: str) -> None:
    conn.execute(
        """INSERT INTO triage (key, status, error, updated_at) VALUES (?, 'error', ?, ?)
           ON CONFLICT(key) DO UPDATE SET status='error', error=excluded.error,
               updated_at=excluded.updated_at""",
        (key, error, now()),
    )


def validate(out: dict) -> dict:
    """로컬 모델은 스키마를 어길 수 있어 최소 검증을 한다."""
    props = OUTPUT_SCHEMA["properties"]
    for field in ("verdict", "category", "person_type"):
        if out.get(field) not in props[field]["enum"]:
            raise ValueError(f"{field} 값이 잘못됨: {out.get(field)!r}")
    conf = out.get("confidence")
    out["confidence"] = float(conf) if isinstance(conf, (int, float)) else None
    return out


def pending_rows(conn, limit: int, include_errors: bool):
    """처리 대상: 판정이 없거나, 예전 방식(원본 제목·태그를 함께 본 것)으로 만든 짤.
    먼저 중복 판정을 갱신해 다른 사이트에 이미 있는 짤은 분류하지 않는다."""
    dedup.update(conn)
    cond = f"t.key IS NULL OR (t.status = 'done' AND COALESCE(t.stage, '') != '{STAGE}')"
    if include_errors:
        cond += " OR t.status = 'error'"
    sql = f"""SELECT i.* FROM ({ITEMS}) i
              LEFT JOIN triage t ON t.key = i.key
              WHERE {cond}
              ORDER BY i.seen_at DESC"""
    if limit:
        sql += f" LIMIT {int(limit)}"
    return conn.execute(sql).fetchall()


# ---------------------------------------------------------------- 로컬 모델(OpenAI 호환 API, 예: vLLM)

DEFAULT_LOCAL_URL = "http://192.168.0.200:9070/v1"


def local_request(client: httpx.Client, args, row) -> tuple[dict, tuple[int, int]]:
    """한 건 분류. 워커 스레드에서 실행되며 DB에는 접근하지 않는다."""
    img = encode_image(media_path(row["image_path"]))
    content = [
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img}"}},
        {"type": "text", "text": USER_TEXT},
    ]
    body = {
        "model": args.model,
        "temperature": 0,
        "max_tokens": args.max_tokens,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": content},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "triage", "schema": OUTPUT_SCHEMA, "strict": True},
        },
        # Qwen3 계열 hybrid thinking 제어(vLLM chat template 인자)
        "chat_template_kwargs": {"enable_thinking": args.think},
    }
    data = _post(client, body)
    choice = data["choices"][0]
    if choice.get("finish_reason") == "length":
        # temperature 0에서 짤 속 반복 글자(ㅋㅋㅋ 등)를 끝없이 옮겨 적는 경우가 있다.
        # 반복 페널티를 주고 조금 흔들어 한 번 더 시도한다(vLLM 확장 인자).
        data = _post(client, body | {"temperature": 0.3, "repetition_penalty": 1.15})
        choice = data["choices"][0]
        if choice.get("finish_reason") == "length":
            raise ValueError("max_tokens 도달(반복 페널티 재시도 후)")
    out = validate(json.loads(choice["message"]["content"]))
    usage = data.get("usage") or {}
    return out, (usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0))


def _post(client: httpx.Client, body: dict) -> dict:
    r = client.post("/chat/completions", json=body)
    r.raise_for_status()
    return r.json()


def cmd_local(args) -> None:
    client = httpx.Client(
        base_url=args.base_url,
        timeout=args.timeout,
        limits=httpx.Limits(max_connections=args.concurrency * 2),
    )
    if not args.model:
        models = client.get("/models").json()["data"]
        args.model = models[0]["id"]

    conn = connect()
    pool = ThreadPoolExecutor(max_workers=args.concurrency)
    try:
        while True:
            rows = pending_rows(conn, args.limit, args.retry_errors)
            if rows:
                run_local_rows(conn, client, pool, args, rows)
                args.retry_errors = False  # 재시도는 첫 회차에만
            if not args.follow:
                break
            if not rows:
                time.sleep(args.poll)  # 커뮤니티 수집은 계속되므로 끝나지 않고 기다린다
    except KeyboardInterrupt:
        print("\n사용자 중단. 진행 중인 요청을 취소합니다. 다시 실행하면 이어서 진행합니다.")
        pool.shutdown(wait=False, cancel_futures=True)
        return
    pool.shutdown()


def run_local_rows(conn, client, pool, args, rows) -> None:
    print(f"[{STAGE}] {len(rows)}개 분류 시작 ({args.model} @ {args.base_url}, 동시 {args.concurrency})",
          flush=True)
    model_tag = f"local:{args.model}"
    counts: dict[str, int] = {}
    started = time.monotonic()
    futures = {pool.submit(local_request, client, args, row): row for row in rows}
    for n, fut in enumerate(as_completed(futures), 1):
        row = futures[fut]
        try:
            out, usage = fut.result()
            store_result(conn, row["key"], out, model_tag, usage)
            verdict = out["verdict"]
        except Exception as e:  # noqa: BLE001 - 개별 실패는 기록하고 계속
            mark_error(conn, row["key"], f"{model_tag}: {e!r}"[:500])
            verdict, out = "error", {"reason": repr(e)[:200]}
        conn.commit()
        counts[verdict] = counts.get(verdict, 0) + 1

        if args.verbose or n % 50 == 0 or n == len(rows):
            elapsed = time.monotonic() - started
            rate = n / elapsed
            eta_h = (len(rows) - n) / rate / 3600
            print(f"  [{n}/{len(rows)}] {rate * 60:.1f}개/분, 남은 시간 {eta_h:.1f}h, {counts}", flush=True)
        if args.verbose:
            print(f"    {row['key']} [{verdict}/{out.get('category')}] {out.get('title', '')}"
                  f"\n      {out.get('reason', '')}", flush=True)


# ---------------------------------------------------------------- Claude API


def build_claude_params(row):
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming

    return MessageCreateParamsNonStreaming(
        model=CLAUDE_MODEL,
        max_tokens=CLAUDE_MAX_TOKENS,
        system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
        output_config={"effort": CLAUDE_EFFORT, "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA}},
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                 "data": encode_image(media_path(row["image_path"]))}},
                    {"type": "text", "text": USER_TEXT},
                ],
            }
        ],
    )


def custom_id(key: str) -> str:
    return key.replace(":", "-")  # custom_id는 [A-Za-z0-9_-]만 허용


def key_from_custom_id(cid: str) -> str:
    source, _, sid = cid.partition("-")
    return f"{source}:{sid}"


def apply_message(conn, key: str, msg) -> str:
    """Claude 응답을 triage 행에 반영하고 verdict를 돌려준다."""
    usage = (msg.usage.input_tokens, msg.usage.output_tokens)
    if msg.stop_reason == "refusal":
        category = getattr(msg.stop_details, "category", None) if msg.stop_details else None
        out = {"verdict": "drop", "category": "refused", "person_type": "none",
               "reason": f"모델이 분류를 거부함({category})", "confidence": None}
        store_result(conn, key, out, msg.model, usage)
        return "drop"
    if msg.stop_reason == "max_tokens":
        mark_error(conn, key, "max_tokens 도달")
        return "error"
    text = next((b.text for b in msg.content if b.type == "text"), "")
    try:
        out = json.loads(text)
    except json.JSONDecodeError:
        mark_error(conn, key, f"JSON 파싱 실패: {text[:200]}")
        return "error"
    store_result(conn, key, out, msg.model, usage)
    return out["verdict"]


def cmd_sample(args) -> None:
    import anthropic

    client = anthropic.Anthropic()
    conn = connect()
    rows = pending_rows(conn, args.n, include_errors=False)
    print(f"{len(rows)}개 동기 분류 (모델 {CLAUDE_MODEL}, effort {CLAUDE_EFFORT})")
    total_in = total_out = 0
    for row in rows:
        try:
            msg = client.messages.create(**build_claude_params(row))
        except anthropic.APIStatusError as e:
            print(f"  {row['key']} API 오류 {e.status_code}: {e.message}")
            mark_error(conn, row["key"], f"HTTP {e.status_code}")
            conn.commit()
            continue
        verdict = apply_message(conn, row["key"], msg)
        conn.commit()
        total_in += msg.usage.input_tokens
        total_out += msg.usage.output_tokens
        t = conn.execute("SELECT * FROM triage WHERE key=?", (row["key"],)).fetchone()
        print(f"  {row['key']} [{verdict}/{t['category']}] {t['title']}")
        print(f"      {t['summary']} | {t['reason']}")
    if rows:
        print(f"토큰: 입력 {total_in}, 출력 {total_out} (평균 {total_in // len(rows)}/{total_out // len(rows)})")


def cmd_submit(args) -> None:
    import anthropic
    from anthropic.types.messages.batch_create_params import Request

    client = anthropic.Anthropic()
    conn = connect()
    rows = pending_rows(conn, args.limit, include_errors=args.retry_errors)
    print(f"제출 대상 {len(rows)}개, 배치당 {args.chunk}개")
    for start in range(0, len(rows), args.chunk):
        chunk = rows[start : start + args.chunk]
        requests, keys = [], []
        for row in chunk:
            try:
                params = build_claude_params(row)
            except Exception as e:  # noqa: BLE001 - 이미지 열기 실패 등
                mark_error(conn, row["key"], f"이미지 준비 실패: {e!r}")
                continue
            requests.append(Request(custom_id=custom_id(row["key"]), params=params))
            keys.append(row["key"])
        conn.commit()
        if not requests:
            continue
        batch = client.messages.batches.create(requests=requests)
        conn.execute(
            "INSERT INTO triage_batch (batch_id, created_at, n_requests) VALUES (?, ?, ?)",
            (batch.id, now(), len(requests)),
        )
        conn.executemany(
            """INSERT INTO triage (key, status, batch_id, updated_at) VALUES (?, 'submitted', ?, ?)
               ON CONFLICT(key) DO UPDATE SET status='submitted', batch_id=excluded.batch_id,
                   error=NULL, updated_at=excluded.updated_at""",
            [(k, batch.id, now()) for k in keys],
        )
        conn.commit()
        print(f"  배치 {batch.id}: {len(requests)}개 제출")


def cmd_collect(args) -> None:
    import anthropic

    client = anthropic.Anthropic()
    conn = connect()
    batches = conn.execute("SELECT batch_id FROM triage_batch WHERE collected_at IS NULL").fetchall()
    if not batches:
        print("수집할 배치가 없습니다.")
    for b in batches:
        batch = client.messages.batches.retrieve(b["batch_id"])
        if batch.processing_status != "ended":
            c = batch.request_counts
            print(f"  {batch.id}: 진행 중 (처리 중 {c.processing}, 성공 {c.succeeded}, 실패 {c.errored})")
            continue
        counts: dict[str, int] = {}
        for result in client.messages.batches.results(batch.id):
            key = key_from_custom_id(result.custom_id)
            match result.result.type:
                case "succeeded":
                    outcome = apply_message(conn, key, result.result.message)
                case "errored":
                    mark_error(conn, key, f"batch errored: {result.result.error.type}")
                    outcome = "error"
                case other:  # canceled | expired
                    mark_error(conn, key, f"batch {other}")
                    outcome = "error"
            counts[outcome] = counts.get(outcome, 0) + 1
        conn.execute("UPDATE triage_batch SET collected_at=? WHERE batch_id=?", (now(), batch.id))
        conn.commit()
        print(f"  {batch.id}: 반영 완료 {counts}")


# ---------------------------------------------------------------- 현황


def cmd_status(args) -> None:
    conn = connect()
    for r in conn.execute(f"SELECT source, COUNT(*) n FROM ({ALL_ITEMS}) GROUP BY 1 ORDER BY 2 DESC"):
        print(f"이미지 수집 완료 [{r['source']}]: {r['n']}")
    dup = conn.execute("SELECT COUNT(*) FROM media_hash WHERE dup_of IS NOT NULL").fetchone()[0]
    print(f"중복으로 제외: {dup}")
    for col in ("status", "stage", "verdict", "category", "model"):
        rows = conn.execute(f"SELECT {col}, COUNT(*) FROM triage GROUP BY {col} ORDER BY 2 DESC").fetchall()
        print(f"{col}: " + ", ".join(f"{r[0]}={r[1]}" for r in rows))
    print(f"분류·재생성 대기: {len(pending_rows(conn, 0, False))}")
    open_batches = conn.execute("SELECT COUNT(*) FROM triage_batch WHERE collected_at IS NULL").fetchone()[0]
    if open_batches:
        print(f"미수집 Claude 배치: {open_batches}")


def main() -> None:
    p = argparse.ArgumentParser(description="짤 사전 분류")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("local", help="로컬 모델(OpenAI 호환 API)로 분류")
    sp.add_argument("--base-url", default=DEFAULT_LOCAL_URL)
    sp.add_argument("--model", default="", help="모델 ID (기본: 서버의 첫 번째 모델)")
    sp.add_argument("--concurrency", type=int, default=8, help="동시 요청 수")
    sp.add_argument("--limit", type=int, default=0)
    sp.add_argument("--max-tokens", type=int, default=2048)
    sp.add_argument("--think", action="store_true", help="thinking 켜기(느려짐)")
    sp.add_argument("--follow", action="store_true", help="새로 수집되는 짤을 계속 따라가며 분류")
    sp.add_argument("--poll", type=float, default=120, help="--follow 대기 간격(초)")
    sp.add_argument("--timeout", type=float, default=600)
    sp.add_argument("--retry-errors", action="store_true")
    sp.add_argument("-v", "--verbose", action="store_true")
    sp.set_defaults(func=cmd_local)

    sp = sub.add_parser("sample", help="Claude 소량 동기 분류")
    sp.add_argument("-n", type=int, default=10)
    sp.set_defaults(func=cmd_sample)

    sp = sub.add_parser("submit", help="Claude 배치 제출")
    sp.add_argument("--limit", type=int, default=0)
    sp.add_argument("--chunk", type=int, default=500)
    sp.add_argument("--retry-errors", action="store_true")
    sp.set_defaults(func=cmd_submit)

    sp = sub.add_parser("collect", help="Claude 배치 결과 반영")
    sp.set_defaults(func=cmd_collect)

    sp = sub.add_parser("status", help="진행 현황")
    sp.set_defaults(func=cmd_status)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
