# Browser API

[Start here](../README.md) · [Architecture](architecture.md) · [Operations](operations.md)

All paths below start with `/api/v1/`. The running application serves the OpenAPI contract at
[`/api/v1/schema/`](http://localhost:8000/api/v1/schema/) and
[Swagger UI](http://localhost:8000/api/v1/schema/swagger-ui/).

## Authenticate with JWT

1. Call `GET /auth/jwt/csrf/` to receive the CSRF cookie and a masked `csrf_token`.
2. Call `POST /auth/login/` with `email` and `password`. Include the cookie and send the masked
   token in the `X-CSRFToken` header. The response includes `access`, `user` and `session_id`.
3. Send `Authorization: Bearer <access>` on protected requests. Access tokens last five minutes.
   Keep the token in memory.
4. Call `POST /auth/token/refresh/` on reload or when the access token expires. Include the
   CSRF header and let the browser send the `codeloop_jwt_refresh` cookie. It is HttpOnly,
   scoped to `/api/v1/auth/`, and Secure in production. Each successful refresh replaces the
   cookie, renews its seven-day lifetime and blacklists the previous refresh token.
   The response includes the current `user` and the same `session_id` across rotations.
   Send one refresh request at a time. Retry a request only if the refreshed session matches
   the one that originally sent it.
5. Call `POST /auth/logout/` with the CSRF header and cookies. On HTTP 200, discard the
   in-memory access token. Logout blacklists the refresh token and clears its cookie. An issued
   access token remains usable until its five-minute expiry.

```json
{
  "email": "demo@codeloop.example",
  "password": "<your-demo-password>"
}
```

Use the same public origin for the browser and the API, or send relative URLs through a local
frontend proxy during development. Tutor routes require an active, verified account. The
existing `/auth/jwt/login/`, `/auth/jwt/refresh/` and `/auth/jwt/logout/` paths point to the
same views. Read `csrf_token` from the CSRF endpoint and use the login response's `access`
field. The login serializer leaves the JSON `refresh` field empty and sets the actual refresh
token in the cookie.

## Endpoint reference

| Method and path | Success | Inputs and behavior |
| --- | --- | --- |
| `GET /auth/jwt/csrf/` | 200 | Sets the CSRF cookie and returns a masked `csrf_token` |
| `POST /auth/login/` | 200 | Issues an access JWT and sets the refresh cookie |
| `POST /auth/token/refresh/` | 200 | Rotates the refresh cookie and issues a new access JWT |
| `POST /auth/logout/` | 200 | Blacklists the refresh token and clears its cookie |
| `POST /auth/password-reset/` | 200 | Emails a [reset link](#reset-a-password) when the address belongs to an account |
| `POST /auth/password-reset-confirm/{uid}/{token}/` | 200 | Sets the new password |
| `GET /learning/exercises/` | 200 | Lists active exercises, filtered by optional `topic` and `difficulty` |
| `GET /learning/exercises/{id}/` | 200 | Returns a single active exercise with public options |
| `POST /learning/sessions/` | 201 | Opens a session with an optional `topic` and the learner's initial difficulty |
| `GET /learning/sessions/` | 200 | Lists the signed-in learner's sessions |
| `GET /learning/sessions/{id}/` | 200 | Returns session status and current target difficulty |
| `GET /learning/sessions/{id}/next-exercise/` | 200 | Returns `difficulty` and an available `exercise`, or `exercise: null` when the catalog is exhausted at that level |
| `POST /learning/sessions/{id}/close/` | 200 | Closes the session, returns its `session_xp_earned` from persisted attempts and lets already accepted events finish |
| `POST /learning/attempts/` | 201 / 200 | Submits an answer. HTTP 200 accompanies an exact replay |
| `POST /telemetry/events/` | 202 / 200 | Accepts a `HINT_REQUESTED` event. HTTP 200 accompanies an exact replay |
| `GET /telemetry/events/{id}/` | 200 | Returns the current status and any decision for the event |
| `GET /telemetry/events/?session_id={id}` | 200 | Returns event history. Optional `exercise_id` narrows it to a single exercise |
| `GET /gamification/me/progress/` | 200 | Returns `total_xp` and the learner's completion history |
| `GET /health/ready/` | 200 / 503 | Checks PostgreSQL connectivity. Public endpoint |

Paginated responses contain `count`, `next`, `previous` and `results`. Pages hold up to 25 items.
Follow the server-provided `next` URL to advance. The progress endpoint's `total_xp` covers the
whole ledger, including completions on other pages.

### Submit an answer

Send the session ID, exercise ID, a client-generated UUID and the answer as a JSON string.
The IDs below are illustrative. Obtain real IDs from the session and exercise endpoints.

```json
{
  "session_id": "a2c439b8-d2c3-4786-a5a2-f2b6f819b67f",
  "exercise_id": "e31a5a84-b067-4f20-a047-b089daf77f3a",
  "submission_key": "cff2ab0e-d43a-4c72-96d2-8e159af59701",
  "answer": "b"
}
```

- For `CODE_QUIZ`, send an `options[].id` exactly as returned by the API.
- For `GUIDED_COMPLETION`, send the text entered by the learner. The evaluator normalizes line
  endings and trims surrounding whitespace. Interior whitespace stays significant.
- Keep the original UUID and exact input when retrying the same request after a timeout.
  Generate a new UUID for a new answer. A changed answer or exercise with the same key
  returns HTTP 409.
- The response includes `outcome`, `feedback`, `explanation`, `first_completion`, `xp_awarded`
  and `event_id`. An incorrect answer gets the message authored for that mistake, or a generic
  one. `explanation` says why the solution works. It is filled only when `outcome` is `CORRECT`
  and is `""` otherwise. Exercise endpoints never return feedback or explanations.
  Its `adaptation_status: PENDING` represents submission acceptance. Poll the event for the
  current status.

### Request and display a hint

Post `kind: HINT_REQUESTED`, `session_id`, `exercise_id` and a new UUID as `event_key` to
`/telemetry/events/`. The optional `payload` is an empty object. Reuse the same event key
and input for a transport retry. The response includes the event `id`, `status` and
`sequence_number`.

Poll `GET /telemetry/events/{id}/` while the event is pending. A processed event returns a
`decision` with `action`, `rule_code`, `reason`, `hint` and `next_exercise_id`,
along with difficulty and evidence fields. Display only the hint delivered for the active
exercise. Use filtered event history when reopening an exercise.

Stop automatic polling when the event is processed, fails, or the learner leaves the screen.
An event can remain pending behind a failed predecessor. In that case, `blocked_by_event_id`
identifies the event that requires [operator intervention](operations.md#recover-a-blocked-session).

### Reset a password

1. Post `{"email": "..."}` to `/auth/password-reset/`. The response is HTTP 200 with
   `{"detail": "Password reset e-mail has been sent."}`, also for an unknown address, which
   gets no mail. A mail server failure returns the same 200 and is logged.
   A malformed or missing address returns 400 with `{"email": ["..."]}`.
2. The mail links to the React page `/reset-password/{uid}/{token}` on the host that received
   the request. Call the endpoint through the same-origin proxy, or the link points at Django.
3. From that page, post to `/auth/password-reset-confirm/{uid}/{token}/`. The body must repeat
   `uid` and `token` next to the two passwords.

```json
{"uid": "1", "token": "<token>", "new_password1": "<password>", "new_password2": "<password>"}
```

Registration and reset store passwords exactly as typed, including leading and trailing spaces.

Success is HTTP 200 with `{"detail": "Password has been reset with the new password."}`.
Errors are HTTP 400 and keyed by field, each with a list of messages:

- A used, expired or altered token returns `{"token": ["Invalid value"]}`.
- An unreadable or unknown `uid` returns `{"uid": ["Invalid value"]}`.
- A rejected or mismatched password returns `{"new_password2": ["..."]}`. Field-level errors,
  such as a password that is too long, can also come as `new_password1`.

Neither endpoint needs the CSRF header or a JWT. Omit `Authorization`: an expired access token
in that header returns 401.

### Common error responses

| Status | Meaning |
| --- | --- |
| 400 | Invalid JSON, unsupported fields, invalid answer input or malformed filters |
| 401 | Missing, invalid, expired or revoked JWT |
| 403 | Missing or invalid CSRF token, or an account that fails tutor access checks |
| 404 | Unknown, unavailable or out-of-scope exercise, session or event |
| 409 | Idempotency-key conflict, or a request that requires an active session after it closed |

Tutor requests accept JSON bodies up to 32 KiB. Answers must be nonblank strings of at most
4,000 characters.

## Demo walkthrough

1. [Start the stack and seed the demo account](../README.md#run-locally). Sign in as
   `demo@codeloop.example` through the JWT endpoints.
2. Open a session with `{"topic":"python-basics"}` and fetch its next exercise. With a fresh
   learner, the first exercise is **01. Arithmetic order**.
3. Submit option `a` three times using three separate submission keys. Each response records
   `INCORRECT`. Poll the third event for an R3 decision with hint 1.
4. Request an explicit hint and poll its event. R1 releases hint 2. Submit option `b` to solve
   the exercise. Check that the progress endpoint increased by 10 XP for this version.
5. Replay the successful request with its original key and input. Compare the returned attempt
   ID and check that total XP stays at the same value.
