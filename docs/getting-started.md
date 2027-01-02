# Getting started: try the factory on a new product

This guide runs the factory **on one machine, with no Docker and no Tailscale**, against a **local git repository first** (no GitHub, no pull request). Once that works, section 6 switches it to a real GitHub repository. Everything you do happens in the web app; the terminal is only for setup.

## 0. What it is, in one minute

You describe a feature in a chat. The factory's **Orchestrator** (Claude Code) interviews you, writes a **Spec** and a list of **Tickets**, and you approve them. Then, on the server, each ticket is built by a **Developer** (omp with Qwen4, or Claude Code), checked by the factory itself (build and tests), reviewed by a separate **Reviewer**, and tried out by a separate **Verifier** that really runs the app. After the last ticket the whole feature is checked again, and you review the result and **approve** or **send it back**. The factory never merges or deploys anything.

It sits on top of OpenHands: every agent runs through your OpenHands **agent server**. The factory keeps its own data (SQLite) and workflow.

## 1. What you need

| | |
|---|---|
| A computer | Linux or macOS (ARM64 or x86). The DGX Spark is fine. |
| Tools | `git`, `uv` (Python 3.12+), `node` 20+ with `npm`, and `curl`. The product's own tools too (for the trial product: `python3`). |
| An OpenHands agent server | Running and reachable, with three agent profiles named **`default`**, **`Claude-code`** and **`Oh-My-Pi`** (default agent on Qwen4, Claude Code, and omp). If you use Agent Canvas, it is the agent server on the port it printed (in the development stack that was `http://127.0.0.1:18000`). The agent server and the factory must run on **the same machine**, or share the folder given as `FACTORY_WORKSPACES_DIR`, because agents work in clones the factory makes there. |
| A browser on the agent machine | Chromium (`chromium` on the path). The Verifier takes real screenshots with it. |
| A Claude Code token | The OAuth token Claude Code uses (starts `sk-ant-oat`). `claude setup-token` creates one. The factory hands it to the Claude Code agents. |

Check the agent server:

```bash
curl http://127.0.0.1:18000/alive
curl http://127.0.0.1:18000/api/agent-profiles      # must list default, Claude-code, Oh-My-Pi
```

## 2. Get the code and a trial product

```bash
git clone https://github.com/jaeyow/openhands-ui.git
cd openhands-ui

# a tiny local "product" (a bare git repository with a small Python web app and a test) to practise on
./scripts/make-trial-product.sh ~/factory-trial          # creates ~/factory-trial/product.git
```

## 3. Configure it

```bash
cp local.env.example local.env       # local.env is git-ignored; it holds your token
```

Edit `local.env`. For the trial you only change four things: `FACTORY_AGENT_SERVER_URL`, `FACTORY_CLAUDE_CODE_OAUTH_TOKEN`, the two `/home/you/...` folders, and the two product URLs (point them at `~/factory-trial/product.git` as an absolute path). The defaults already fit the trial product:

| Setting | Meaning |
|---|---|
| `FACTORY_PRODUCT_CLONE_URL` / `FACTORY_PRODUCT_PUSH_URL` | where the product lives; here the local bare repository |
| `FACTORY_PRODUCT_BRANCH` | the branch features are built from (`main`) |
| `FACTORY_PULL_REQUESTS=none` | local trial: finished work is pushed to a branch, no pull request |
| `FACTORY_INSTALL_COMMAND` | installs dependencies in each workspace (empty for Python; `npm install --no-audit --no-fund` for Node) |
| `FACTORY_BUILD_COMMAND`, `FACTORY_TEST_COMMAND` | run by the factory itself after every Developer; both must succeed |
| `FACTORY_RUN_COMMAND` | starts the app for the Verifier and for your preview; it must listen on the `PORT` environment variable |
| `FACTORY_DATABASE_PATH`, `FACTORY_WORKSPACES_DIR` | the factory's data; the agent server must be able to write the workspaces folder |

## 4. Start it

```bash
./scripts/dev-start.sh local.env
```

It checks the agent server and its profiles, installs and builds, and starts the backend (port 8000) and the web app (port 3000). The first start takes a minute. Open **http://localhost:3000**. Stop with Ctrl-C. (If port 8000 or 3000 is taken, change `BACKEND_PORT` and `WEB_PORT` in `local.env`.)

## 5. Build your first feature

Keep the first one small, for example:

> Add a `/health` page to the trial app that returns the text `ok` with status 200. Add a unit test for the function that produces it. It is one small ticket. Please write the Spec now.

1. **Chat.** Type it in the chat at the bottom and Send. The Orchestrator may ask questions, one at a time. Answer them (each has a recommended answer). When it has enough it writes the Spec. **Needs you** (top right, amber) appears whenever it is waiting for you.
2. **Approve the Spec.** Tap Needs you → read it → **Approve Spec**, or **Send back…** with a reason and it revises.
3. **Approve the Tickets.** The Orchestrator proposes small tickets with their order, which agent will do each, and acceptance criteria. **Approve tickets** (or send back). Nothing is built before this.
4. **Watch.** The board moves each ticket **To do → In progress → Reviewing → Verifying → Completed**. You can close the browser; the server keeps working. Tap a card for its tabs: *Activity* (what the agents did), *Changes* (the diff), *Proof* (screenshots, test output), *Stats* (agents, tokens, cost), *Logs*. **Pause**, **Cancel ticket** and **Abandon** are on the board.
5. **Review the finished feature.** After the last ticket the factory checks the whole feature, then **Needs you · finished feature**: the screen shows the verification result, a **live preview link** to try the app, the tickets, and the changes. **Approve** to accept, or **Send back…** with a reason: your reason becomes new tickets on the same branch.
6. **Look at the result with git:**

```bash
git clone ~/factory-trial/product.git /tmp/result && cd /tmp/result
git branch -a                      # factory/feature-1 is the finished feature
git log --oneline main..origin/factory/feature-1
git checkout factory/feature-1 && python -m unittest
```

Merge it yourself when you are happy (`git checkout main && git merge factory/feature-1 && git push`). The factory never does.

### What stops it and asks you

Everything that needs a decision shows as **Needs you** with options: a **Cap** was reached (time, tokens or money; raise it, retry or abandon), a ticket failed twice (the factory first escalates omp to Claude Code), a check failed, or publishing failed. If Claude's usage limit is hit you will not be asked: a banner says it is waiting and it continues after the reset.

## 6. Switch to a real GitHub repository

1. Create a repository on GitHub and give it **one commit** (a README is enough; the factory cannot start from an empty repository).
2. Create a **fine-grained token** limited to that one repository with *Contents: read and write* and *Pull requests: read and write*. Put it in `local.env` as `FACTORY_GITHUB_TOKEN`.
3. In `local.env` set `FACTORY_PRODUCT_REPO=owner/name`, remove (or blank) `FACTORY_PRODUCT_CLONE_URL` and `FACTORY_PRODUCT_PUSH_URL` (they default to the GitHub URL), and set `FACTORY_PULL_REQUESTS=github`. Set the commands for your product (for a Node product: `FACTORY_INSTALL_COMMAND=npm install --no-audit --no-fund`, build `npm run build`, test `npm test`, run `npm run dev`).
4. Restart `./scripts/dev-start.sh local.env`. When a feature is finished the factory pushes `factory/feature-N` and opens **one draft pull request**; **Approve** marks it ready for review; you merge on GitHub.

Only the factory holds the GitHub token. Agents never see it.

**A brand-new product:** your first feature should include creating the project skeleton and its tests (say so in your first message), because the factory runs the build and test commands after every ticket and a product with no tests cannot pass them.

## 6b. Use it from your iPad over the tailnet (no Docker)

If the machine is already on your tailnet with Tailscale installed, `tailscale serve` can put the app on HTTPS, reachable only from your tailnet devices:

1. In `local.env` set `FACTORY_REQUIRE_TAILNET=true` (the app then refuses any request that does not come through Tailscale), `FACTORY_PREVIEW_PORT_COUNT=10`, and `FACTORY_PREVIEW_PUBLIC_URL_TEMPLATE=https://<machine>.<tailnet>.ts.net:{port}` (your machine's tailnet name; `tailscale status` shows it). Start with `./scripts/dev-start.sh local.env`; the web app listens on this machine only (127.0.0.1), so Tailscale is the only way in.
2. Publish the app and the preview ports (add `--socket=...` and `sudo` if your Tailscale needs them):

   ```bash
   tailscale serve --bg --https=8000 http://127.0.0.1:3000          # the factory: https://<machine>.<tailnet>.ts.net:8000
   for p in 3800 3801 3802 3803 3804 3805 3806 3807 3808 3809; do tailscale serve --bg --https=$p http://127.0.0.1:$p; done   # previews
   tailscale serve status
   ```

3. On the iPad (Tailscale on) open `https://<machine>.<tailnet>.ts.net:8000` in Safari, then Share > Add to Home Screen.

Needs: MagicDNS and HTTPS certificates enabled for your tailnet. Another app may already own the standard HTTPS port (443); pick a free port, as above. Stop publishing with `tailscale serve --https=8000 off`.

## 7. Running it for real on a server (Docker and Tailscale)

`docker-compose.yml` runs the factory, an agent server and a Tailscale container that puts the app on your tailnet over HTTPS (`README.md`, "Reaching it from your iPad"). That setup has **not been run end to end yet**; see `docs/final-report.md` for exactly what is and is not proven. Try this guide first.

## 8. When something is wrong

| You see | Do this |
|---|---|
| `dev-start.sh` says the agent server does not answer | Start OpenHands; check `FACTORY_AGENT_SERVER_URL` with `curl .../alive`. |
| "no agent profile called …" | Create the profile in OpenHands with exactly that name. |
| Claude Code agents fail with "Authentication required" | `FACTORY_CLAUDE_CODE_OAUTH_TOKEN` is missing or expired. |
| A ticket stops with "finished without committing any work" | The Developer did not commit. Tap **Retry ticket from scratch**, or **Cancel**, change its agent on the ticket page (Override the agent), then retry. |
| "installing the product's dependencies failed" | Fix `FACTORY_INSTALL_COMMAND`, or the product's `package.json`. |
| Preview "did not respond" | `FACTORY_RUN_COMMAND` must start a server on `$PORT`. |
| Clone fails | The product repository needs at least one commit on `FACTORY_PRODUCT_BRANCH`. |
| Nothing moves | Open the ticket → **Activity** and **Logs**. The backend prints to the terminal where you ran the script. |
| Start over | Stop it and delete the folder in `FACTORY_DATABASE_PATH` and `FACTORY_WORKSPACES_DIR`. |

Expected in a trial: a "No backup is configured" banner on the board (set `FACTORY_BACKUP_TARGET` when you want backups; see the README). `next start` also prints a harmless warning about `output: standalone`.

Costs: Claude Code is used for the Orchestrator, Reviewer, Verifier and hard tickets; a small feature costs roughly a dollar. omp with Qwen4 costs nothing per token. Caps (45 minutes and $5 per ticket, $25 per feature by default) stop runaway spending and ask you.
