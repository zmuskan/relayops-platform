# ADR 0003: OpenAI behind LLMClient

## Status

Accepted, 2026-11-22

## Context

The project uses OpenAI for LLM calls, while keeping the option to swap providers without changing agent code. Exact model names are to be checked against OpenAI documentation at setup.

## Decision

Use the official OpenAI SDK through a small `LLMClient` interface, limited to a module and a couple of methods. Configure model names in `.env`.

## Alternatives considered

- Call the OpenAI SDK throughout agent code: makes provider replacement touch those call sites.
- Select another provider now: the design selects OpenAI and mentions Claude as the possible later swap.

## Consequences

Agent code depends on the small client boundary. The interface is an intentional exception to the rule against abstractions before a second real use. Tests use fakes; real OpenAI calls are reserved for demos and evaluations.
