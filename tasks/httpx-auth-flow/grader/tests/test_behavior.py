"""Behaviour tests for httpx.RefreshTokenAuth.

Copied into the project's own tests/ directory before running, so the project's
conftest supplies the anyio fixtures.

These assert what the scheme does, never how it is built. There is no
assertion about `requires_response_body`, about which methods are overridden,
or about attribute names: a correct solution written a different way has to
score full marks.

The fake server streams its responses, because a real one does. A response
built with `httpx.Response(200, json=...)` already holds its body in memory,
which hides whether the submission reads the refresh response before parsing
it.
"""

from __future__ import annotations

import json
import typing
from dataclasses import dataclass

import pytest

import httpx

BASE_URL = "https://api.example.com"
REFRESH_URL = f"{BASE_URL}/oauth/refresh"
REFRESH_PATH = "/oauth/refresh"
RESOURCE_URL = f"{BASE_URL}/widgets"

OLD_TOKEN = "expired-access-token"
NEW_TOKEN = "fresh-access-token"
REFRESH_TOKEN = "the-refresh-token"


class _StreamingBody(httpx.SyncByteStream, httpx.AsyncByteStream):
    """A body delivered in chunks, which has to be read before it can be used."""

    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def _chunks(self) -> list[bytes]:
        middle = len(self._payload) // 2
        return [self._payload[:middle], self._payload[middle:]]

    def __iter__(self) -> typing.Iterator[bytes]:
        yield from self._chunks()

    async def __aiter__(self) -> typing.AsyncIterator[bytes]:
        for chunk in self._chunks():
            yield chunk


def _streamed(status: int, payload: object) -> httpx.Response:
    return httpx.Response(
        status,
        headers={"Content-Type": "application/json"},
        stream=_StreamingBody(json.dumps(payload).encode()),
    )


@dataclass
class Call:
    """A snapshot of one request.

    The headers are copied at the time of the call: the scheme is free to reuse
    and mutate a single Request object, so holding on to one would report the
    wrong token.
    """

    method: str
    path: str
    authorization: str | None
    body: bytes


class FakeAPI:
    """Rejects the old token, accepts the new one, and records what it saw."""

    def __init__(
        self,
        *,
        refresh_status: int = 200,
        refresh_payload: object = None,
        accept_new_token: bool = True,
        accept_old_token: bool = False,
    ) -> None:
        self.calls: list[Call] = []
        self.refresh_status = refresh_status
        self.refresh_payload = (
            {"access_token": NEW_TOKEN} if refresh_payload is None else refresh_payload
        )
        self.accept_new_token = accept_new_token
        self.accept_old_token = accept_old_token

    def handle(self, request: httpx.Request) -> httpx.Response:
        authorization = request.headers.get("Authorization")
        self.calls.append(
            Call(
                method=request.method,
                path=request.url.path,
                authorization=authorization,
                body=request.read(),
            )
        )
        if request.url.path == REFRESH_PATH:
            return _streamed(self.refresh_status, self.refresh_payload)
        accepted = {
            f"Bearer {NEW_TOKEN}": self.accept_new_token,
            f"Bearer {OLD_TOKEN}": self.accept_old_token,
        }
        if accepted.get(authorization or ""):
            return _streamed(200, {"ok": True})
        return _streamed(401, {"error": "token expired"})

    @property
    def refresh_calls(self) -> list[Call]:
        return [call for call in self.calls if call.path == REFRESH_PATH]

    @property
    def resource_calls(self) -> list[Call]:
        return [call for call in self.calls if call.path != REFRESH_PATH]


def _auth() -> httpx.Auth:
    return httpx.RefreshTokenAuth(OLD_TOKEN, REFRESH_TOKEN, REFRESH_URL)


def _client(api: FakeAPI) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(api.handle))


def _async_client(api: FakeAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(api.handle))


# --- the class exists and is public ----------------------------------------


def test_refresh_token_auth_is_exported() -> None:
    assert hasattr(httpx, "RefreshTokenAuth"), (
        "RefreshTokenAuth must be reachable as httpx.RefreshTokenAuth"
    )
    assert "RefreshTokenAuth" in httpx.__all__
    assert issubclass(httpx.RefreshTokenAuth, httpx.Auth)


# --- requirement 1: normal requests carry the token -------------------------


def test_access_token_is_sent_as_a_bearer_credential() -> None:
    # A server that accepts the original token, so nothing should be refreshed.
    api = FakeAPI(accept_old_token=True)
    with _client(api) as client:
        response = client.get(RESOURCE_URL, auth=_auth())

    assert response.status_code == 200
    assert api.calls[0].authorization == f"Bearer {OLD_TOKEN}"
    assert api.refresh_calls == []


# --- requirements 2 and 3: refresh, then retry ------------------------------


def test_expired_token_is_refreshed_and_the_request_retried() -> None:
    api = FakeAPI()
    with _client(api) as client:
        response = client.get(RESOURCE_URL, auth=_auth())

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert [call.path for call in api.calls] == [
        "/widgets",
        REFRESH_PATH,
        "/widgets",
    ]
    assert api.resource_calls[0].authorization == f"Bearer {OLD_TOKEN}"
    assert api.resource_calls[1].authorization == f"Bearer {NEW_TOKEN}"


def test_refresh_request_is_a_post_carrying_the_refresh_token() -> None:
    api = FakeAPI()
    with _client(api) as client:
        client.get(RESOURCE_URL, auth=_auth())

    assert len(api.refresh_calls) == 1
    refresh = api.refresh_calls[0]
    assert refresh.method == "POST"
    assert json.loads(refresh.body) == {"refresh_token": REFRESH_TOKEN}


def test_refresh_request_carries_no_authorization_header() -> None:
    api = FakeAPI()
    with _client(api) as client:
        client.get(RESOURCE_URL, auth=_auth())

    assert api.refresh_calls[0].authorization is None


# --- requirement 4: an unusable refresh stops the flow ----------------------
#
# httpx hands the caller the last response the flow obtained, so after a failed
# refresh that is the refresh response rather than the original 401. What
# matters behaviourally is that nothing is raised and the original request is
# not sent a second time.


@pytest.mark.parametrize("refresh_status", [400, 401, 403, 500])
def test_failed_refresh_does_not_retry_and_does_not_raise(refresh_status: int) -> None:
    api = FakeAPI(refresh_status=refresh_status)
    with _client(api) as client:
        response = client.get(RESOURCE_URL, auth=_auth())

    assert response.status_code == refresh_status
    assert len(api.refresh_calls) == 1
    assert len(api.resource_calls) == 1


def test_refresh_response_without_an_access_token_does_not_retry() -> None:
    api = FakeAPI(refresh_payload={"detail": "nope"})
    with _client(api) as client:
        response = client.get(RESOURCE_URL, auth=_auth())

    assert response.status_code == 200
    assert response.json() == {"detail": "nope"}
    assert len(api.resource_calls) == 1


# --- requirement 5: at most one refresh per request -------------------------


def test_a_retry_that_is_also_rejected_is_not_refreshed_again() -> None:
    api = FakeAPI(accept_new_token=False)
    with _client(api) as client:
        response = client.get(RESOURCE_URL, auth=_auth())

    assert response.status_code == 401
    assert len(api.refresh_calls) == 1, "a request must cause at most one refresh"
    assert len(api.resource_calls) == 2


# --- requirement 6: the new token sticks ------------------------------------


def test_refreshed_token_is_used_for_later_requests() -> None:
    api = FakeAPI()
    auth = _auth()
    with _client(api) as client:
        client.get(RESOURCE_URL, auth=auth)
        response = client.get(RESOURCE_URL, auth=auth)

    assert response.status_code == 200
    assert len(api.refresh_calls) == 1, "the second request should not refresh again"
    assert api.resource_calls[-1].authorization == f"Bearer {NEW_TOKEN}"


# --- requirement 7: the same holds for AsyncClient --------------------------


@pytest.mark.anyio
async def test_async_expired_token_is_refreshed_and_the_request_retried() -> None:
    api = FakeAPI()
    async with _async_client(api) as client:
        response = await client.get(RESOURCE_URL, auth=_auth())

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert api.resource_calls[0].authorization == f"Bearer {OLD_TOKEN}"
    assert api.resource_calls[1].authorization == f"Bearer {NEW_TOKEN}"


@pytest.mark.anyio
async def test_async_refresh_request_carries_the_refresh_token() -> None:
    api = FakeAPI()
    async with _async_client(api) as client:
        await client.get(RESOURCE_URL, auth=_auth())

    assert len(api.refresh_calls) == 1
    assert api.refresh_calls[0].method == "POST"
    assert json.loads(api.refresh_calls[0].body) == {"refresh_token": REFRESH_TOKEN}


@pytest.mark.anyio
async def test_async_failed_refresh_does_not_retry_and_does_not_raise() -> None:
    api = FakeAPI(refresh_status=500)
    async with _async_client(api) as client:
        response = await client.get(RESOURCE_URL, auth=_auth())

    assert response.status_code == 500
    assert len(api.resource_calls) == 1


@pytest.mark.anyio
async def test_async_a_retry_that_is_also_rejected_is_not_refreshed_again() -> None:
    api = FakeAPI(accept_new_token=False)
    async with _async_client(api) as client:
        response = await client.get(RESOURCE_URL, auth=_auth())

    assert response.status_code == 401
    assert len(api.refresh_calls) == 1


@pytest.mark.anyio
async def test_async_refreshed_token_is_used_for_later_requests() -> None:
    api = FakeAPI()
    auth = _auth()
    async with _async_client(api) as client:
        await client.get(RESOURCE_URL, auth=auth)
        response = await client.get(RESOURCE_URL, auth=auth)

    assert response.status_code == 200
    assert len(api.refresh_calls) == 1
    assert api.resource_calls[-1].authorization == f"Bearer {NEW_TOKEN}"
