# The OpenHands agent server sits behind an adapter

All agent runs go through one adapter module that speaks plain REST to the OpenHands agent server, not the OpenHands SDK. Our workflow and data never depend on OpenHands types, so the engine can be replaced. Probing showed REST covers start, status, final response, events, token usage, pause and interrupt for all three profiles.

## Considered Options

- Use the OpenHands SDK client: rejected, it couples our code to SDK types and versions.
