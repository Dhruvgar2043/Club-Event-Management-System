# Running the club

## Configuration

The app reads process environment variables. [.env.example](../.env.example) lists their names. Copying that file alone does not load it.

- `CLUB_URL` is the exact public origin without a trailing slash. The default is `http://127.0.0.1:8000`. Use an HTTPS origin behind a TLS reverse proxy for any network deployment.
- `CLUB_DATA` is the database and preview directory. Keep it private, writable by the service account and outside the static directory.
- With `SMTP_HOST` unset, outgoing messages become text files in the outbox. To send real email, set `SMTP_HOST`, `SMTP_PORT` (default 465), `SMTP_USER`, `SMTP_PASSWORD` and `SMTP_FROM`. Use an SMTP server supporting implicit TLS. Keep credentials out of Git.

## Membership

Invitations and password resets expire after 30 minutes. Saving a password invalidates outstanding links and existing sessions for that address. Sessions last eight hours. The sign-in and link forms share a limit of 20 attempts per client address per ten minutes.

Only a server operator can grant officer access. Use `python -m club.admin EMAIL` or add `--revoke` to remove it. Either change signs that person out. Pausing an ordinary membership signs the member out and releases upcoming reservations. Reactivating it does not restore those seats.

## Events and money

Times use America/Toronto. The scheduler rejects ambiguous or nonexistent times during daylight saving changes. Registration closes at the start. An officer can email opted-in members once per event. Changes and cancellations notify registered members. Confirm the mailing list before announcing.

Use positive dollar amounts and choose income or expense. Amounts are stored as integer cents. To correct a mistake, record the opposite entry with a note explaining why. The original entry stays visible. Ledger timestamps use UTC.

## Backups and delivery

Stop the server before copying the entire data directory to protected backup storage. Restore into a separate directory and point `CLUB_DATA` at it before restarting. Keep one server worker. Failed SMTP deliveries stay queued. With the server stopped, run `python -m club.mail` to retry after checking credentials. Delivery can repeat if the process stops after sending but before marking a message complete.

Treat the database, queued email and previews as sensitive. Delete stale previews regularly. Before public use, configure TLS, encrypted storage, backups, email delivery, trusted proxy settings and monitoring. Test restoration, browser behavior and expected traffic. The app does not ship encryption for the SQLite file or an automated retention policy.
