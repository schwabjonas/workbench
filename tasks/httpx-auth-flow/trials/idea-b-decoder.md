<!--
Rough prompt, day 1. The comparison case for idea A.
Run with:  bench run httpx-auth-flow --no-grade --prompt <this file>
-->

You are working in the httpx repository at `/workspace`.

Add support for a new `Content-Encoding` to httpx: responses sent with
`Content-Encoding: identity+crc32`, which is the raw body followed by a
4-byte big-endian CRC32 checksum of that body.

Decoding should strip and verify the checksum, raising httpx's decoding error
if it does not match. It must work when the response is streamed in arbitrary
chunks, not only when the whole body arrives at once, and the encoding should
be advertised in the request headers the same way the other supported
encodings are.

Add tests, and make sure the project's own checks still pass before you finish.
