"""Embedder tests: deterministic fake vectors and mocked Voyage requests."""

import json

import httpx
import pytest

from app.config import EMBEDDING_DIMENSIONS, EMBEDDING_MODEL
from app.embeddings import FakeEmbedder, VoyageEmbedder


def test_fake_embedder_is_deterministic_and_1024_dimensional() -> None:
    embedder = FakeEmbedder()

    first = embedder.embed_documents(["hello", "world"])
    again = embedder.embed_documents(["hello", "world"])

    assert first == again
    assert len(first) == 2
    assert all(len(vector) == EMBEDDING_DIMENSIONS == 1024 for vector in first)
    assert first[0] != first[1]
    assert embedder.embed_query("hello") == first[0]
    assert len(embedder.embed_query("hello")) == 1024


def test_fake_embedder_rejects_non_positive_dimensions() -> None:
    with pytest.raises(ValueError):
        FakeEmbedder(dimensions=0)


def test_voyage_embedder_requires_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VOYAGE_API_KEY", raising=False)

    with pytest.raises(RuntimeError, match="VOYAGE_API_KEY"):
        VoyageEmbedder()


def test_voyage_embedder_embeds_documents_with_expected_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VOYAGE_API_KEY", "test-key")
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        payload = json.loads(request.content)
        data = [
            {
                "object": "embedding",
                "index": index,
                "embedding": [float(index)] * EMBEDDING_DIMENSIONS,
            }
            for index, _ in enumerate(payload["input"])
        ]
        return httpx.Response(
            200,
            json={"data": data, "object": "list", "model": EMBEDDING_MODEL},
        )

    embedder = VoyageEmbedder(transport=httpx.MockTransport(handler))
    try:
        vectors = embedder.embed_documents(["one", "two"])
    finally:
        embedder.close()

    assert len(requests) == 1
    request = requests[0]
    assert request.url.path == "/v1/embeddings"
    assert request.headers["authorization"] == "Bearer test-key"
    assert json.loads(request.content) == {
        "input": ["one", "two"],
        "model": EMBEDDING_MODEL,
        "input_type": "document",
        "output_dimension": 1024,
    }
    assert vectors == [[0.0] * 1024, [1.0] * 1024]


def test_voyage_embedder_uses_query_input_type(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VOYAGE_API_KEY", "test-key")
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "object": "embedding",
                        "index": 0,
                        "embedding": [0.25] * EMBEDDING_DIMENSIONS,
                    }
                ],
                "object": "list",
                "model": EMBEDDING_MODEL,
            },
        )

    embedder = VoyageEmbedder(transport=httpx.MockTransport(handler))
    try:
        vector = embedder.embed_query("what happened?")
    finally:
        embedder.close()

    assert len(vector) == EMBEDDING_DIMENSIONS
    payload = json.loads(requests[0].content)
    assert payload["input"] == ["what happened?"]
    assert payload["input_type"] == "query"
    assert payload["output_dimension"] == 1024


def test_voyage_embedder_orders_embeddings_by_index(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VOYAGE_API_KEY", "test-key")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "object": "embedding",
                        "index": 1,
                        "embedding": [1.0] * EMBEDDING_DIMENSIONS,
                    },
                    {
                        "object": "embedding",
                        "index": 0,
                        "embedding": [0.0] * EMBEDDING_DIMENSIONS,
                    },
                ],
                "object": "list",
                "model": EMBEDDING_MODEL,
            },
        )

    embedder = VoyageEmbedder(transport=httpx.MockTransport(handler))
    try:
        vectors = embedder.embed_documents(["first", "second"])
    finally:
        embedder.close()

    assert vectors[0] == [0.0] * EMBEDDING_DIMENSIONS
    assert vectors[1] == [1.0] * EMBEDDING_DIMENSIONS


def test_voyage_embedder_rejects_wrong_dimension(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VOYAGE_API_KEY", "test-key")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [{"object": "embedding", "index": 0, "embedding": [0.0, 1.0]}],
                "object": "list",
                "model": EMBEDDING_MODEL,
            },
        )

    embedder = VoyageEmbedder(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(RuntimeError, match="dimensions"):
            embedder.embed_documents(["one"])
    finally:
        embedder.close()


def test_voyage_embedder_rejects_non_json_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VOYAGE_API_KEY", "test-key")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not json")

    embedder = VoyageEmbedder(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(RuntimeError, match="not valid JSON"):
            embedder.embed_documents(["one"])
    finally:
        embedder.close()


def test_voyage_embedder_rejects_malformed_embedding_item(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VOYAGE_API_KEY", "test-key")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [{"object": "embedding", "index": 0, "embedding": "nope"}],
                "object": "list",
                "model": EMBEDDING_MODEL,
            },
        )

    embedder = VoyageEmbedder(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(RuntimeError, match="malformed"):
            embedder.embed_documents(["one"])
    finally:
        embedder.close()


def test_voyage_embedder_rejects_bad_index(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VOYAGE_API_KEY", "test-key")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "object": "embedding",
                        "index": "leaky-token",
                        "embedding": [0.0] * EMBEDDING_DIMENSIONS,
                    }
                ],
                "object": "list",
                "model": EMBEDDING_MODEL,
            },
        )

    embedder = VoyageEmbedder(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(RuntimeError, match="malformed") as exc_info:
            embedder.embed_documents(["one"])
        assert "leaky-token" not in str(exc_info.value)
    finally:
        embedder.close()


@pytest.mark.parametrize(
    "bad_value",
    ["leaky-token", None],
)
def test_voyage_embedder_rejects_non_numeric_embedding_values(
    monkeypatch: pytest.MonkeyPatch, bad_value: object
) -> None:
    monkeypatch.setenv("VOYAGE_API_KEY", "test-key")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "object": "embedding",
                        "index": 0,
                        "embedding": [bad_value] * EMBEDDING_DIMENSIONS,
                    }
                ],
                "object": "list",
                "model": EMBEDDING_MODEL,
            },
        )

    embedder = VoyageEmbedder(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(RuntimeError, match="malformed") as exc_info:
            embedder.embed_documents(["one"])
        assert "leaky-token" not in str(exc_info.value)
    finally:
        embedder.close()


def test_voyage_embedder_retries_429_using_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VOYAGE_API_KEY", "test-key")
    sleeps: list[float] = []
    monkeypatch.setattr("app.embeddings.time.sleep", sleeps.append)
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "7"})
        return httpx.Response(
            200,
            json={
                "data": [
                    {"object": "embedding", "index": 0, "embedding": [0.1] * 1024}
                ],
                "object": "list",
                "model": EMBEDDING_MODEL,
            },
        )

    embedder = VoyageEmbedder(transport=httpx.MockTransport(handler))
    try:
        assert embedder.embed_query("hello") == [0.1] * 1024
    finally:
        embedder.close()

    assert calls == 2
    assert sleeps == [7.0]


def test_voyage_embedder_429_defaults_to_sixty_second_backoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VOYAGE_API_KEY", "test-key")
    sleeps: list[float] = []
    monkeypatch.setattr("app.embeddings.time.sleep", sleeps.append)
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429)
        return httpx.Response(
            200,
            json={
                "data": [
                    {"object": "embedding", "index": 0, "embedding": [0.1] * 1024}
                ],
                "object": "list",
                "model": EMBEDDING_MODEL,
            },
        )

    embedder = VoyageEmbedder(transport=httpx.MockTransport(handler))
    try:
        embedder.embed_query("hello")
    finally:
        embedder.close()

    assert sleeps == [60.0]


def test_voyage_embedder_gives_up_after_three_429_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VOYAGE_API_KEY", "test-key")
    sleeps: list[float] = []
    monkeypatch.setattr("app.embeddings.time.sleep", sleeps.append)
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(429, headers={"Retry-After": "1"})

    embedder = VoyageEmbedder(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(RuntimeError, match="429"):
            embedder.embed_query("hello")
    finally:
        embedder.close()

    assert calls == 4
    assert sleeps == [1.0, 1.0, 1.0]


@pytest.mark.parametrize("retry_after", ["inf", "nan", "3600"])
def test_voyage_embedder_429_clamps_bad_retry_after(
    monkeypatch: pytest.MonkeyPatch, retry_after: str
) -> None:
    monkeypatch.setenv("VOYAGE_API_KEY", "test-key")
    sleeps: list[float] = []
    monkeypatch.setattr("app.embeddings.time.sleep", sleeps.append)
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": retry_after})
        return httpx.Response(
            200,
            json={
                "data": [
                    {"object": "embedding", "index": 0, "embedding": [0.1] * 1024}
                ],
                "object": "list",
                "model": EMBEDDING_MODEL,
            },
        )

    embedder = VoyageEmbedder(transport=httpx.MockTransport(handler))
    try:
        assert embedder.embed_query("hello") == [0.1] * 1024
    finally:
        embedder.close()

    assert sleeps == [60.0]


def test_voyage_embedder_zero_retries_fails_fast(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VOYAGE_API_KEY", "test-key")
    sleeps: list[float] = []
    monkeypatch.setattr("app.embeddings.time.sleep", sleeps.append)
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(429, headers={"Retry-After": "1"})

    embedder = VoyageEmbedder(
        transport=httpx.MockTransport(handler), max_rate_limit_retries=0
    )
    try:
        with pytest.raises(RuntimeError, match="429"):
            embedder.embed_query("hello")
    finally:
        embedder.close()

    assert calls == 1
    assert sleeps == []


def test_voyage_embedder_empty_documents_make_no_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VOYAGE_API_KEY", "test-key")

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no HTTP request expected")

    embedder = VoyageEmbedder(transport=httpx.MockTransport(handler))
    try:
        assert embedder.embed_documents([]) == []
    finally:
        embedder.close()
