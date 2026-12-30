# CI workflow (not yet installed)

`ci.yml` here runs backend tests, frontend checks, and builds and starts the compose stack on both
x86 (`ubuntu-24.04`) and ARM64 (`ubuntu-24.04-arm`) GitHub runners. This is the proof for the
"starts on ARM64 and x86" Done criterion, because the build sandbox cannot run Docker.

It is not under `.github/workflows/` because the GitHub login used by the builder lacks the `workflow`
permission. To install: `mkdir -p .github/workflows && git mv docs/ci/ci.yml .github/workflows/ci.yml`
and commit with an account that has that permission, or run `gh auth refresh -h github.com -s workflow`
once and ask the builder to move it.
