# openhands-ui: the software factory

A web app that takes one feature at a time from idea to a draft pull request using AI agents.
See `docs/spec.md`, `GLOSSARY.md`, `docs/adr/` and `docs/tickets/`.

## Run

```bash
cp .env.example .env      # edit the product repo, commands and agent server address
docker compose up -d --build
```

Open `http://<server>:3000`. Settings come from `FACTORY_*` environment variables, or from a YAML
file named by `FACTORY_CONFIG_FILE` (environment wins). A missing required value stops startup with a message naming it.

## Develop and test

```bash
cd backend && uv sync && uv run pytest        # tests go through the HTTP API with a fake agent engine
cd frontend && npm ci && npm run lint && npx tsc --noEmit && npm run build
```

## Images for ARM64 and x86

```bash
docker buildx build --platform linux/arm64,linux/amd64 ./backend
docker buildx build --platform linux/arm64,linux/amd64 ./frontend
```
(Building a non-native architecture needs QEMU emulation: `docker run --privileged --rm tonistiigi/binfmt --install all`.)
