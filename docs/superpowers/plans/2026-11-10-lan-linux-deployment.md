# MMOS main Linux LAN deployment plan

**Goal:** Deploy the verified local main revision to mc@192.168.109.52, migrate the current enterprise_erp database and attachment access, then transfer formal background processing from Windows while preserving the 4185 development environment.

**Architecture:** Dedicated Docker Compose project, PostgreSQL 18 and Redis instances, Gunicorn backend and Nginx frontend on 192.168.109.52:4175. Existing unrelated server workloads stay untouched. Preserve current per-worker settings and feature switches; never run two formal schedulers/listeners against independent writable copies.

**Authorization:** User confirmed existing-data migration, formal background cutover, and the LAN URL. SSH private key remains on Windows. Config secrets, database backups and deployment receipts are outside Git under private directories.

- [x] Freeze clean main SHA and inspect server capacity, ports, existing services and live source configuration.
- [x] Build backend/frontend artifacts for that SHA; create a private server release with isolated storage/network and translated runtime settings.
- [x] Restore a preliminary database snapshot; verify row fingerprints, migrations, API health, frontend revision and login callback configuration with background tasks stopped.
- [x] Freeze Windows formal writers, capture final PostgreSQL and Redis state plus attachment files, restore and verify the final server database.
- [x] Start server-only listeners, workers and schedulers; verify readiness, queues and feature-switch parity. Keep Windows formal services stopped and preserve 4185.
- [x] Verify LAN HTTP/API/login behavior, record deployment and rollback instructions. After server writes begin, rollback requires migrating latest server state back, not restoring a stale Windows snapshot.

Deployment checks are limited to artifact build/type checks, Django system/migration checks, data consistency, health, login and background liveness. No unrelated full regression or live business-message test is required.

