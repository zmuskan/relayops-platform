# 0011 — Console: generated types, plain CSS, browser tests on the real stack

**Status:** Accepted, 2027-01-01

## Context
The console must not assume fields the API does not have, must not look finished where the backend is not, and must never approve something by accident.

## Decision
- Types come from the API's own OpenAPI document (`openapi-typescript`, `openapi-fetch`). Both generated files are committed, and CI fails if either is out of date.
- TanStack Query holds server state. Writes are never repeated and never queued while offline.
- Plain CSS with one set of tokens. No component or chart library: the screens are tables, lists and labelled bars.
- Browser tests run the built app against the real API, MCP server, graph and test database. Only the language model, the classifier and the policy search are scripted, because a clean machine has no models.
- TypeScript stays at 5.9 and ESLint at 9 until `openapi-typescript`, `typescript-eslint` and `eslint-plugin-jsx-a11y` support newer ones.

## Alternatives considered
- Hand-written types: they drift silently.
- Mocked browser tests: fast, but they cannot show that the gate holds.
- A component library: more code to ship and to restyle than these screens need.

## Consequences
- After an API change, run `python tasks.py web-types`.
- The browser tests rebuild the test database and hold its lock, so they wait for a running integration suite.
