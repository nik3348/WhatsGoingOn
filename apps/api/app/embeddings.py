"""Embedding interfaces plus offline and Voyage implementations.

Chunks are embedded with ``input_type="document"`` and questions with
``input_type="query"``. The model and dimension are fixed by
``app.config``; retrieval rejects any other ``embedding_model``. Tests use
:class:`FakeEmbedder` and ``httpx.MockTransport`` — never a paid API.
"""

from __future__ import annotations

import hashlib
import math
import os
import time
from types import TracebackType
from typing import Any, Protocol, Self

import httpx

from app.config import EMBEDDING_DIMENSIONS, EMBEDDING_MODEL

VOYAGE_API_URL = "https://api.voyageai.com/v1"
VOYAGE_API_KEY_ENV = "VOYAGE_API_KEY"

# Voyage accepts up to 1000 inputs per request; keep batches modest so a
# long episode never becomes one huge request.
_BATCH_SIZE = 128
_RATE_LIMIT_RETRIES = 3
_RATE_LIMIT_DEFAULT_WAIT = 60.0


# Stored with fake vectors so they can never be ranked against real ones.
FAKE_EMBEDDING_MODEL = "fake"


class Embedder(Protocol):
    """Embedding interface used by ingestion and retrieval."""

    @property
    def model(self) -> str:
        """Name stored with each vector; only equal names are compared."""
        ...

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed chunk texts as documents, preserving input order."""
        ...

    def embed_query(self, text: str) -> list[float]:
        """Embed a viewer question as a query."""
        ...


class FakeEmbedder:
    """Deterministic, dependency-free 1024-dim embeddings for tests."""

    model = FAKE_EMBEDDING_MODEL

    def __init__(self, dimensions: int = EMBEDDING_DIMENSIONS) -> None:
        if dimensions <= 0:
            raise ValueError("dimensions must be positive")
        self._dimensions = dimensions

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)

    def _embed(self, text: str) -> list[float]:
        values: list[float] = []
        counter = 0
        while len(values) < self._dimensions:
            digest = hashlib.sha256(f"{counter}:{text}".encode()).digest()
            for offset in range(0, len(digest), 4):
                raw = int.from_bytes(digest[offset : offset + 4], "big")
                values.append((raw / 0xFFFFFFFF) * 2.0 - 1.0)
            counter += 1
        return values[: self._dimensions]


class VoyageEmbedder:
    """Voyage AI embeddings client (``POST /v1/embeddings`` via httpx)."""

    def __init__(
        self,
        *,
        model: str = EMBEDDING_MODEL,
        dimensions: int = EMBEDDING_DIMENSIONS,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
        client: httpx.Client | None = None,
        max_rate_limit_retries: int = _RATE_LIMIT_RETRIES,
    ) -> None:
        if client is not None and transport is not None:
            raise ValueError("pass either client or transport, not both")
        if dimensions <= 0:
            raise ValueError("dimensions must be positive")
        if max_rate_limit_retries < 0:
            raise ValueError("max_rate_limit_retries must be non-negative")
        self._max_rate_limit_retries = max_rate_limit_retries

        api_key = os.environ.get(VOYAGE_API_KEY_ENV, "").strip()
        if not api_key:
            raise RuntimeError(
                f"{VOYAGE_API_KEY_ENV} is not set; add it to the environment "
                "(or repo-root .env) or use FakeEmbedder for offline runs"
            )

        self.model = model
        self._dimensions = dimensions
        self._owns_client = client is None
        self._client = client or httpx.Client(
            base_url=VOYAGE_API_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
            transport=transport,
        )

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors: list[list[float]] = []
        for start in range(0, len(texts), _BATCH_SIZE):
            batch = texts[start : start + _BATCH_SIZE]
            vectors.extend(self._request(batch, input_type="document"))
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return self._request([text], input_type="query")[0]

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def _request(self, texts: list[str], *, input_type: str) -> list[list[float]]:
        payload = {
            "input": texts,
            "model": self.model,
            "input_type": input_type,
            "output_dimension": self._dimensions,
        }
        for attempt in range(self._max_rate_limit_retries + 1):
            try:
                response = self._client.post("/embeddings", json=payload)
                if (
                    response.status_code == 429
                    and attempt < self._max_rate_limit_retries
                ):
                    wait = _RATE_LIMIT_DEFAULT_WAIT
                    retry_after = response.headers.get("Retry-After", "").strip()
                    if retry_after:
                        try:
                            parsed = float(retry_after)
                        except ValueError:
                            parsed = math.nan
                        if math.isfinite(parsed):
                            wait = min(max(parsed, 0.0), _RATE_LIMIT_DEFAULT_WAIT)
                    time.sleep(wait)
                    continue
                response.raise_for_status()
                break
            except httpx.HTTPError as exc:
                raise RuntimeError(f"Voyage embeddings request failed: {exc}") from exc

        try:
            body: Any = response.json()
        except ValueError as exc:
            raise RuntimeError("Voyage response was not valid JSON") from exc
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, list) or len(data) != len(texts):
            raise RuntimeError(
                "Voyage response did not contain one embedding per input"
            )

        items: list[dict[str, Any]] = []
        for item in data:
            if not isinstance(item, dict):
                raise RuntimeError(  # noqa: TRY004 — provider failures must surface as RuntimeError
                    "Voyage response contained a malformed embedding"
                )
            items.append(item)
        try:
            items.sort(key=lambda item: int(item.get("index", 0)))
        except (TypeError, ValueError) as exc:
            raise RuntimeError(
                "Voyage response contained a malformed embedding"
            ) from exc

        vectors: list[list[float]] = []
        for item in items:
            embedding = item.get("embedding")
            if not isinstance(embedding, list):
                raise RuntimeError(  # noqa: TRY004 — provider failures must surface as RuntimeError
                    "Voyage response contained a malformed embedding"
                )
            try:
                vector = [float(value) for value in embedding]
            except (TypeError, ValueError) as exc:
                raise RuntimeError(
                    "Voyage response contained a malformed embedding"
                ) from exc
            if len(vector) != self._dimensions:
                raise RuntimeError(
                    f"Voyage returned {len(vector)} dimensions; "
                    f"expected {self._dimensions}"
                )
            vectors.append(vector)
        return vectors
