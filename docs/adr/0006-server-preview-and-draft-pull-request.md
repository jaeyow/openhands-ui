# Previews run on the server; pull requests open as drafts

The preview of a feature runs on the server over the tailnet, so the verifier agent can test it and nothing deploys without the owner. Vercel previews were rejected because they are public, protected from agents, and out of our control. After whole-feature verification the factory opens a draft pull request; the owner's approval marks it ready, and the owner merges on GitHub.
