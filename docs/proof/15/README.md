# Ticket 15 proof

| Criterion | Result |
|---|---|
| Backup to a local SSH test target succeeds and restore recreates an equal database | Real `sshd` on localhost, real rsync over SSH: `real-backup-restore.txt` (backup recorded, snapshot + manifest + 28 proof files on the "other machine", restore with the command-line tool onto different folders, every table equal, proof paths re-pointed, then a second factory started on only the restored data serves the feature and a restored screenshot). Tests: `pytest-backup.txt` (the same over SSH, a failed target, corrupt and half-sent snapshots, older snapshot, refusing to overwrite) |
| Backup runs nightly and after a completed Feature | `test_nightly_and_after_each_finished_feature` (the nightly slot, once per night; a completed or abandoned feature immediately; nothing repeated); in the real run the factory backed itself up within seconds of starting because the dev data held a finished feature |
| Log bodies older than 90 days are removed while their metadata remains (test with aged data) | `test_raw_logs_older_than_the_retention_period_are_removed_but_the_records_stay`: agent event streams, gate output, failure details, preview and test log files are removed; every record, event, run, cost and screenshot stays; recent logs stay; it does nothing twice; `test_a_purged_log_file_says_it_was_removed` (HTTP 410 with an explanation); `test_a_backup_taken_after_the_purge_holds_no_raw_logs` |
| Secrets are redacted in backups of logs | `test_secrets_in_text_proof_are_removed_from_the_backup...`: a token in a proof report is removed from the backed-up copy, images are untouched, the snapshot's stored events hold no secret |
| Restore command documented in the README | README "Backups, restore and log retention" (`docker compose run --rm --no-deps backend python -m factory.backup restore ...`) |

Failure handling: a failed backup is recorded, retried after 15 minutes (never every pass), and shown on the board with a "Back up now" button (`banner-backup-failed.png`, a real unreachable target).
The events table stays append-only; one deliberate exception (tested both ways): only the raw-text fields of five event kinds may be replaced by retention, and nothing else in an event can change.

Also fixed along the way: the backend container image had no `git`, which the factory needs constantly; it now installs `git`, `rsync` and `openssh-client`. CI's health-only smoke test would never have shown it.

Not verified here: the Docker image build with these packages and the key mount in compose (no Docker daemon in this sandbox; CI checks the build); a real second machine (the "other machine" was a local sshd on another port).
