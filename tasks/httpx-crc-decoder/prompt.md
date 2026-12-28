You are working in the `httpx` repository at `/workspace`.

## What to do

Add support for a new `Content-Encoding` called `crcsum`.

A `crcsum` body is the payload followed by a 4-byte big-endian CRC32 checksum
of that payload — the value `zlib.crc32` returns for it. There is no header,
no compression and no framing: the encoding exists only to let a client detect
a truncated or corrupted body.

```
+-----------------------------+-------------------+
| payload (0 or more bytes)   | CRC32, 4 bytes BE |
+-----------------------------+-------------------+
```

Register it in `httpx._decoders.SUPPORTED_DECODERS` under the key `"crcsum"`,
the same way the existing encodings are registered.

## Behaviour we will check

1. **Round trip.** A response sent with `Content-Encoding: crcsum` exposes the
   payload, with the checksum removed.

2. **Any chunking.** The body arrives in chunks of sizes you do not control.
   Decoding must give the same payload whether it arrives as one chunk, as
   single bytes, or as anything in between. The checksum may be split across
   chunks.

3. **Streaming, not buffering.** Payload bytes must be handed on as they
   arrive. A decoder that holds the whole body until the end and only then
   emits it does not pass. Holding back the few bytes that might turn out to
   be the checksum is expected and fine.

4. **A bad checksum is an error.** If the CRC32 does not match the payload,
   raise `httpx.DecodingError`.

5. **A truncated body is an error.** A body with fewer than 4 bytes in total
   cannot carry a checksum; raise `httpx.DecodingError`.

6. **An empty payload is valid.** A 4-byte body holding the CRC32 of `b""`
   decodes to `b""`.

7. **Clients ask for it.** Requests advertise `crcsum` in their
   `Accept-Encoding` header alongside the other supported encodings.

## Notes

- How you implement this is up to you.
- Do not change the behaviour of any existing encoding.
- Run the project's own checks before you finish.
