<!--
Rough prompt, day 1. Deliberately underspecified: the point is to watch what
the agent does when the conventions are not spelled out, not to grade it.
Run with:  bench run httpx-auth-flow --no-grade --prompt <this file>
-->

You are working in the httpx repository at `/workspace`.

Add a new authentication scheme to httpx for APIs that issue short-lived
bearer tokens.

It should send the access token on each request. If the server answers `401
Unauthorized`, it should exchange the refresh token for a new access token at a
refresh endpoint, then retry the original request once with the new token. The
refresh endpoint answers with JSON containing the new access token.

It must work with both `httpx.Client` and `httpx.AsyncClient`, and it should be
usable as `httpx.<YourClass>(...)` like the other auth classes.

Add tests, and make sure the project's own checks still pass before you finish.
