# <Feature key>: plan for <owner/repo>

| | |
|---|---|
| Design | features/<control-id>/design.md |
| Stories | <KEY-1>, <KEY-2> |
| Repository | owner/repo (changes on agentic-sdlc/feature/<control-id>) |
| PCI scope | <none, or what this repository's part touches> |

## Summary
## Changes
| File | Change | Story |
|---|---|---|
## Database migrations
<Each migration, whether it can run before the code ships, and how it is rolled back. None: say so.>
## Order of work
1. ...
## Tests
- The tests that prove each story, and where they go. For a bug fix, the failing test first.
- Idempotency: a test that repeats each money-moving request with the same key.
- Card data: a test that no log line or error carries a card number.
## Feature flag and rollout
## Risks
## Out of scope
## Open questions
