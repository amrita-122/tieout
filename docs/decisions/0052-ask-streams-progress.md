# ADR 0052: POST /ask streams progress events, then the verified answer

- **Status:** accepted
- **Date:** 2026-12-19
- **Decided by:** user (OPEN_QUESTIONS #39, option A)

## Context
BRIEF › API says /ask is "streamed". Streaming the draft's tokens would show numbers before the verifier has checked them, which breaks the "never show an unverified number without ⚠" invariant.

## Decision
- When the client sends `Accept: text/event-stream`, `/ask` streams Server-Sent Events.
- The events are: progress events (`route`, `retrieve`, `generate`, `verify`), then one `answer` event with the same body as the JSON response, then `done`.
- Draft text is never streamed.
- Without that header, `/ask` returns plain JSON, as before.
- Guards, rate limits, the budget and the cache apply in the same way to both forms.

## Consequences
- The stage-6 chat UI can show live progress.
- No new dependency: FastAPI's StreamingResponse is used.
