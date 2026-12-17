"""벡터 검색 인덱스(메모리 numpy).

짤 4만 개 x 2종(visual/usage) x 1024차원 float32 ≈ 330MB, 행렬곱 한 번으로 수 ms 안에 검색된다.
규모가 커지거나 여러 서버로 나눌 때 pgvector 등으로 옮긴다.
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
from embed import KINDS, MODELS, encode_query, ensure_schema, load_model, unpack  # noqa: E402

# 짤 점수 = max(usage 유사도, visual 유사도 x VISUAL_WEIGHT)
# 검색어는 대부분 "상황"이라 usage를 우선하고, 묘사형 검색은 visual이 받는다
VISUAL_WEIGHT = 0.95


class VectorIndex:
    """모델 하나의 임베딩 행렬. Store가 짤 목록을 다시 읽을 때마다 같은 순서로 맞춰 다시 만든다."""

    def __init__(self, model_key: str):
        if model_key not in MODELS:
            raise KeyError(model_key)
        self.model_key = model_key
        self._model = None
        self._model_lock = threading.Lock()
        self.matrix: dict[str, np.ndarray] = {}  # kind -> (N, D), 없는 행은 0
        self.has_vector = np.zeros(0, dtype=bool)

    @property
    def model(self):
        with self._model_lock:
            if self._model is None:
                self._model = load_model(self.model_key)
            return self._model

    def rebuild(self, conn, keys: list[str]) -> None:
        ensure_schema(conn)
        pos = {k: i for i, k in enumerate(keys)}
        mats: dict[str, np.ndarray] = {}
        has = np.zeros(len(keys), dtype=bool)
        dim = None
        rows = conn.execute("SELECT key, kind, vector FROM embedding WHERE model = ?", (self.model_key,))
        for r in rows:
            i = pos.get(r["key"])
            if i is None:
                continue
            vec = unpack(r["vector"])
            if dim is None:
                dim = vec.shape[0]
                mats = {k: np.zeros((len(keys), dim), dtype=np.float32) for k in KINDS}
            mats[r["kind"]][i] = vec
            has[i] = True
        self.matrix, self.has_vector = mats, has

    @property
    def ready(self) -> bool:
        return bool(self.matrix) and bool(self.has_vector.any())

    def coverage(self) -> tuple[int, int]:
        return int(self.has_vector.sum()), len(self.has_vector)

    def scores_for_vector(self, qv: np.ndarray) -> np.ndarray:
        usage = self.matrix["usage"] @ qv
        visual = self.matrix["visual"] @ qv
        s = np.maximum(usage, visual * VISUAL_WEIGHT)
        s[~self.has_vector] = -1.0
        return s

    def query_scores(self, query: str) -> np.ndarray:
        """짤별 유사도(-1~1). 임베딩이 없는 짤은 -1."""
        model = self.model
        with self._model_lock:
            qv = encode_query(model, self.model_key, query).astype(np.float32)
        return self.scores_for_vector(qv)

    def neighbor_scores(self, index: int) -> np.ndarray:
        """짤 하나와 비슷한 정도. usage(쓰임새)와 visual 평균 벡터 기준."""
        qv = self.matrix["usage"][index] + self.matrix["visual"][index]
        norm = np.linalg.norm(qv)
        if norm == 0:
            return np.full(len(self.has_vector), -1.0)
        return self.scores_for_vector(qv / norm)
