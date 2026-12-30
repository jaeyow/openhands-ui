# One shared agent container with per-ticket clones

The agent server runs in its own container that mounts only a workspaces folder, never the factory database, GitHub token or backups. Each ticket gets a fresh clone. A new container per ticket was rejected for version one: tickets run sequentially, so the extra isolation costs startup time and complexity for little gain.
