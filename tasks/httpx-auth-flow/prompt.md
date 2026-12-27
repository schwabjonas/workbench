You are working in the `httpx` repository at `/workspace`.

## What to do

Add an authentication scheme for APIs that issue short-lived access tokens and
expect the client to renew them with a refresh token.

It must be available as `httpx.RefreshTokenAuth` and constructed with three
arguments, in this order:

```python
httpx.RefreshTokenAuth(access_token, refresh_token, refresh_url)
```

All three are strings. `refresh_url` is an absolute URL.

## Behaviour we will check

Given an instance passed as `auth=` to a client:

1. **Normal requests carry the token.** Every outgoing request gets the header
   `Authorization: Bearer <access_token>`.

2. **A 401 triggers a refresh.** When a response has status `401`, the scheme
   sends a `POST` to `refresh_url` whose body is a JSON object with a single
   key `refresh_token`, holding the refresh token. The refresh request must
   **not** carry an `Authorization` header.

3. **A successful refresh retries the original request.** When the refresh
   response has a 2xx status and its JSON body contains an `access_token`, that
   value becomes the new access token, and the original request is sent again
   with it. The caller receives the response to that retry.

4. **An unusable refresh stops the flow.** When the refresh response is not
   2xx, or when its JSON body has no `access_token`, the original request is
   not sent again and the caller receives the refresh response. Do not raise.

5. **At most one refresh per request.** If the retry is itself answered with
   `401`, the caller receives that `401`. A request must never cause more than
   one refresh.

6. **The new token sticks.** Later requests made with the same instance use the
   refreshed access token, without refreshing again.

7. **Both clients.** All of the above holds for `httpx.Client` and
   `httpx.AsyncClient`.

Assume a server that streams its responses, as a real one does.

## Notes

- How you implement this is up to you.
- Do not change the behaviour of any existing authentication scheme.
- Run the project's own checks before you finish.
