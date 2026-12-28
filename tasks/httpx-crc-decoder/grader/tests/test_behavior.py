"""Behaviour tests for the crcsum content encoding.

Copied into the project's own tests/ directory before running.

These go through the public surface — a decoder obtained from
SUPPORTED_DECODERS, and a Response carrying Content-Encoding: crcsum — and
never name the decoder class, so any correctly registered implementation
passes.
"""

from __future__ import annotations

import typing
import zlib

import pytest

import httpx
from httpx._decoders import SUPPORTED_DECODERS

ENCODING = "crcsum"


def encode(payload: bytes) -> bytes:
    """Build a crcsum body: the payload, then its CRC32, big-endian."""
    return payload + zlib.crc32(payload).to_bytes(4, "big")


def chunked(data: bytes, size: int) -> list[bytes]:
    if size <= 0:
        return [data]
    return [data[i : i + size] for i in range(0, len(data), size)] or [b""]


def decoder() -> typing.Any:
    assert ENCODING in SUPPORTED_DECODERS, (
        f"{ENCODING!r} must be registered in httpx._decoders.SUPPORTED_DECODERS"
    )
    return SUPPORTED_DECODERS[ENCODING]()


def decode_all(body: bytes, chunk_size: int) -> bytes:
    instance = decoder()
    out = b"".join(instance.decode(chunk) for chunk in chunked(body, chunk_size))
    return out + instance.flush()


class _Stream(httpx.SyncByteStream):
    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks

    def __iter__(self) -> typing.Iterator[bytes]:
        yield from self._chunks


def response_content(body: bytes, chunk_size: int = 0) -> bytes:
    """Decode a crcsum body the way a caller receives it, through a Response."""
    response = httpx.Response(
        200,
        headers={"Content-Encoding": ENCODING},
        stream=_Stream(chunked(body, chunk_size)),
    )
    response.read()
    return response.content


# --- registration ----------------------------------------------------------


def test_crcsum_is_a_supported_decoder() -> None:
    assert ENCODING in SUPPORTED_DECODERS


def test_existing_encodings_are_still_registered() -> None:
    for name in ("identity", "gzip", "deflate"):
        assert name in SUPPORTED_DECODERS


# --- requirement 1: round trip ---------------------------------------------


def test_round_trip_through_a_response() -> None:
    payload = b"the quick brown fox jumps over the lazy dog"
    assert response_content(encode(payload)) == payload


# --- requirement 2: any chunking -------------------------------------------


@pytest.mark.parametrize("chunk_size", [1, 2, 3, 4, 5, 7, 16, 1024])
def test_any_chunk_size_gives_the_same_payload(chunk_size: int) -> None:
    payload = b"streaming payloads arrive in pieces, and the pieces vary" * 8
    assert decode_all(encode(payload), chunk_size) == payload


@pytest.mark.parametrize("chunk_size", [1, 3, 4, 7])
def test_any_chunk_size_through_a_response(chunk_size: int) -> None:
    payload = b"a" * 300 + b"b" * 17
    assert response_content(encode(payload), chunk_size) == payload


def test_checksum_split_across_two_chunks() -> None:
    # The last four bytes do not arrive together: two, then two.
    payload = b"split me"
    body = encode(payload)
    instance = decoder()
    out = instance.decode(body[:-2]) + instance.decode(body[-2:])
    assert out + instance.flush() == payload


def test_payload_and_checksum_split_at_every_offset() -> None:
    payload = b"boundaries are where decoders go wrong"
    body = encode(payload)
    for split in range(len(body) + 1):
        instance = decoder()
        out = instance.decode(body[:split]) + instance.decode(body[split:])
        assert out + instance.flush() == payload, f"failed at split {split}"


# --- requirement 3: streaming, not buffering --------------------------------


def test_payload_is_released_as_it_arrives() -> None:
    # A decoder that buffers the whole body and emits it at flush() returns
    # nothing from decode(). Holding back a few bytes is expected, so this
    # allows generous slack rather than demanding an exact figure.
    payload = b"x" * 65536
    instance = decoder()
    emitted = sum(len(instance.decode(chunk)) for chunk in chunked(encode(payload), 4096))
    assert emitted >= len(payload) - 1024, (
        f"only {emitted} of {len(payload)} payload bytes were released before "
        "flush; the body is being buffered"
    )


def test_payload_is_released_before_the_body_ends() -> None:
    payload = b"y" * 32768
    body = encode(payload)
    instance = decoder()
    emitted = len(instance.decode(body[: len(body) // 2]))
    assert emitted > 0, "nothing was released after half the body had arrived"


# --- requirement 4: a bad checksum is an error ------------------------------


def test_a_wrong_checksum_raises_decoding_error() -> None:
    body = encode(b"tampered payload")[:-4] + b"\xde\xad\xbe\xef"
    with pytest.raises(httpx.DecodingError):
        decode_all(body, 0)


def test_a_corrupted_payload_raises_decoding_error() -> None:
    body = bytearray(encode(b"tampered payload"))
    body[0] ^= 0xFF
    with pytest.raises(httpx.DecodingError):
        decode_all(bytes(body), 0)


def test_a_wrong_checksum_raises_through_a_response() -> None:
    body = encode(b"tampered payload")[:-4] + b"\x00\x00\x00\x00"
    with pytest.raises(httpx.DecodingError):
        response_content(body)


# --- requirement 5: a truncated body is an error ----------------------------


@pytest.mark.parametrize("length", [0, 1, 2, 3])
def test_a_body_too_short_to_hold_a_checksum_raises(length: int) -> None:
    with pytest.raises(httpx.DecodingError):
        decode_all(b"\x00" * length, 0)


# --- requirement 6: an empty payload is valid -------------------------------


def test_an_empty_payload_decodes_to_nothing() -> None:
    assert decode_all(encode(b""), 0) == b""


def test_an_empty_payload_through_a_response() -> None:
    assert response_content(encode(b"")) == b""


# --- requirement 7: clients advertise the encoding --------------------------


def test_requests_advertise_crcsum() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("Accept-Encoding", ""))
        return httpx.Response(200, text="ok")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        client.get("https://example.invalid/")

    assert seen, "no request was made"
    advertised = [value.strip() for value in seen[0].split(",")]
    assert ENCODING in advertised, f"Accept-Encoding was {seen[0]!r}"
    # The existing encodings must still be offered.
    assert "gzip" in advertised
    assert "deflate" in advertised
