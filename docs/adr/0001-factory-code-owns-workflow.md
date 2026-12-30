# Factory code, not an agent, owns stages and gates

Ticket stages, gates, retry caps and routing rules live in our own code and database. Agents (including the orchestrator) can only propose actions and report results. This keeps the workflow auditable, makes crash recovery deterministic, and means no model's memory decides whether work proceeds.
