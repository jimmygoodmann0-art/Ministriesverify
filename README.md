# Puntland Verify (Phase 1)

Central QR verification platform for ministry IDs and official papers.

## Run
    python -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env   # then export the variables (or use direnv / python-dotenv)
    python manage.py makemigrations ministries documents verify
    python manage.py migrate
    python manage.py createsuperuser
    python manage.py runserver

## Flow (staff use the portal at /portal/, not the admin)
1. Admin: create a Ministry, a DocumentType, and Memberships (issuer / approver / admin).
2. Issuer creates a Document (draft).
3. A different approver runs "Approve and issue" -> status ACTIVE, expiry set.
4. Approving generates the PDF automatically (ID card front/back, or A4 letter) with the signed QR and stores its SHA-256. Use the admin action "Download issued PDF(s)" (several at once gives a zip).
5. Anyone scanning /v/<token> sees VALID / EXPIRED / REVOKED.

## Phase 2 additions
- DocumentType.layout: `card` (CR80, 2 sides) or `letter` (A4). Letter text comes from `body_template`, e.g. `Granted to {holder_name}, plot {plot_no}.`
- Ministry.primary_color / logo / signatory_title brand the output.
- `/check-file`: anyone can upload a PDF to confirm it is exactly the issued file.
- Re-run `python manage.py makemigrations ministries documents verify` then `migrate` (new fields).
- PDFs are stored in MEDIA_ROOT/issued/. Back this folder up and keep it private in production if the papers are sensitive.

## Phase 3: staff portal (/portal/)
- Login (rate limited), dashboard, searchable document list, create / edit draft, approve, revoke, delete draft, PDF download.
- Roles per ministry: issuer (create/edit drafts), approver (approve drafts created by someone else), admin (everything, plus revoke). Superusers see all ministries.
- `DocumentType.fields_schema` drives the form, e.g. `{"plot_no": "text", "dob": "date", "area": "number", "notes": "textarea"}`
  or `{"plot_no": {"type": "text", "label": "Plot number", "required": false}}`.
- Every create / edit / approve / revoke / download / delete is written to `AuditLog` (visible per document and in the admin; read-only).
- Run `python manage.py makemigrations portal` plus the earlier apps, then `migrate`. Keep Django admin for superusers only.
- In production serve /media/ from the web server (nginx), not Django, and run behind HTTPS.

## Phase 4: API and bulk tools
- JSON API under /api/v1/ (see API.md). Create keys in Django admin > API keys (superuser). Keys are stored hashed and shown once.
- `auto_approve` on a key skips the two-person rule for that trusted system; leave it off unless the ministry's own system already has its own approval step.
- CSV bulk import: portal > New > "Bulk import (CSV)". All-or-nothing: one bad row stops the whole file and lists every problem.
- Document list now has checkboxes: "Approve selected" and "Download selected (zip)".
- New model fields (Document.external_ref) and the ApiKey model: run `python manage.py makemigrations api documents portal` then `migrate`.

## Deploying on Render FREE tier (Docker)
Free-tier facts that shape this setup: no persistent disk, the web service sleeps after ~15 minutes idle, and Render's free Postgres is deleted after 30 days.
So: database = external free Postgres (Neon), files stored in that database (`FILE_STORAGE=database`).

1. **Generate migrations once** and commit them (needs Docker locally):

       docker compose run --rm --entrypoint "" web python manage.py makemigrations ministries documents verify portal api

2. **Create a free Postgres at neon.tech.** Copy its connection string (it ends with `?sslmode=require`).
3. Push this folder as the root of a Git repo. In Render: New > Blueprint > pick the repo (`render.yaml`, free plan).
4. Set when asked: `DATABASE_URL` (the Neon string), `VERIFY_SIGNING_KEY` (40+ random chars, keep an offline copy),
   `VERIFY_BASE_URL` (your `https://<name>.onrender.com` URL), `DJANGO_SUPERUSER_USERNAME` and `DJANGO_SUPERUSER_PASSWORD`.
5. Open `/healthz` (ok), then `/portal/login/`. Delete `DJANGO_SUPERUSER_PASSWORD` from the dashboard afterwards.
6. **Keep it awake:** free services sleep, so a QR scan after idle waits up to a minute. Add a free UptimeRobot monitor
   on `https://<name>.onrender.com/healthz` every 5 minutes. (`/healthz/db` also checks the database but keeps it awake too; use `/healthz` for pings.)

Limits of the free setup (fine for a pilot, not for production):
- Cold starts, 512 MB RAM, and Render may change free-tier rules. Free Neon storage is small (photos are auto-resized to ~80 KB, PDFs are a few KB).
- Back up the database yourself (Neon branches/exports, or `pg_dump` on a schedule). Everything, including issued PDFs, lives there.
- For real government use, move to the paid blueprint `render.paid.yaml` (managed Postgres + disk) or your own server.
- Never change `VERIFY_SIGNING_KEY` once documents are printed.
- Only photos and logos are public; issued PDFs are reachable only via the login-protected portal and API.

## Demo features
- **Demo data:** set `SEED_DEMO=1` and `DEMO_PASSWORD`. On start it creates 3 demo ministries, staff in each role (e.g. `interior_issuer`, `interior_approver`, `interior_admin`) and documents that are valid, expired, revoked and draft. Credentials and verification links are printed in the deploy log. Remove `SEED_DEMO` before real use.
- **Home page** `/`: explains the service and lets people type a code or paste a link if a QR will not scan.
- **Somali / English:** language switch on all public pages (choice is remembered). Have a native Somali speaker review `verify/i18n.py` before official use.
- **Scan analytics** `/portal/analytics/`: scans per day, results, per ministry, most scanned, and a warning for documents scanned from 10+ devices in 24 hours (possible copied QR).
- **Public reports:** "Report this document as suspicious" on the verify page (limited to 5 per hour per IP). Reviewed in `/portal/reports/`; ministry admins close them.
- New model `verify.Report`: re-run `makemigrations` (include `verify`) before deploying.

## Super admin
The account created from `DJANGO_SUPERUSER_USERNAME` / `DJANGO_SUPERUSER_PASSWORD` is a super admin (Django superuser). It can:
- see and manage every ministry in the portal, analytics and reports; create ministries, document types, staff and API keys in `/admin/`;
- issue documents **without a second approver**: tick "Issue immediately" when creating one, or approve its own drafts later (also in bulk and after CSV import);
- revoke any document and close any public report.
Every such action is recorded in the audit log with the user name. Create more super admins with `python manage.py createsuperuser`, or in `/admin/` (tick "Superuser status"). Keep their number tiny and protect them with strong, unique passwords.

## Phase 5: security and printing
- **Two-factor login (authenticator app):** `REQUIRE_2FA=off|superuser|all` (default `superuser`). Anyone who enrols must always use it. Super admins are sent to the setup page on first sign-in. Lost phone: delete the person's row under Admin > Totp devices, or run `python manage.py reset_2fa <username>`. Codes work only once (no replay).
- **Reissue / renew:** on an issued document press "Reissue / renew". A replacement draft is created (edit, then approve). When the new one is approved the old one becomes "Replaced by a newer version" and its QR now warns people. Works for lost cards, corrections and renewals.
- **Print-side security:** a 12-character short code under the QR (type it on the home page when a QR will not scan), a 6-character security code printed on the card and shown on the verify page (it changes if the name, type or expiry on a forged card differs), faint wave pattern and microprint. These are supplements, not a replacement for good card stock, hologram or lamination.
- **Card sheets:** tick cards in the document list, "Print card sheet (A4)". 10 cards per sheet, fronts then mirrored backs for double-sided printing (flip on long edge). Print at 100%.
- **Reports and exports** (ministry admins): CSV of documents, scans and staff activity, plus a PDF summary, with date and ministry filters.
- **Design editor** (ministry admins): Portal > Design. Colour, heading, which fields appear, card style, QR side, footer and more, with a SAMPLE preview. Changes affect only documents issued afterwards.
- New models and fields: `makemigrations` is needed again. If an earlier version already created tables in your database, reset the database (the demo seed recreates its data) because auto-generated migrations restart from 0001 on every deploy.

## Phase 6
- **Register old paper documents:** Portal > Register old paper (or CSV import with "existing paper documents"). Keeps the original issue/expiry dates, optional private scan, produces a QR sticker (single, or A4 sheets of 21 via "Print QR stickers"). The verify page tells people it is a registered paper document.
- **Phone scanner:** `/scan/` is an installable web app (Add to home screen). Built-in camera scanner, large VALID/EXPIRED/REVOKED screens, short-code entry, history kept on that device only. Needs HTTPS and internet.
- **2FA recovery codes:** 8 one-time codes shown once at enrolment; "Make new recovery codes" on the 2FA page.
- **Digitally signed PDFs (pyHanko):** every issued PDF is signed. With a real government certificate set `PDF_SIGN_P12_BASE64` / `PDF_SIGN_P12_PASSWORD` for a trusted signature. Otherwise a self-signed certificate is created (private key stored encrypted in the database); tampering is still detected but readers show the signer as unverified until the certificate from `/signing-cert.pem` is trusted. If signing fails the unsigned PDF is issued and the error logged. Uploaded-file checks (`/check-file`) compare the signed file's hash.
- **Webhooks:** Django admin > Webhooks (see API.md). HMAC-signed, retried, delivery log, "send test event".
- **Health and backups (super admin):** Portal > Health: security checklist, status, "Download backup now". Scheduled: set `BACKUP_TOKEN` on Render, add `BACKUP_URL` and `BACKUP_TOKEN` as GitHub secrets, keep the repo PRIVATE; `.github/workflows/backup.yml` stores a daily backup for 30 days. Restore: `python manage.py loaddata backup.json.gz` into an empty migrated database.
- **Ministry branding on the public page:** the verify page uses the ministry's colour, name and contact line (Ministry > "Contact info" in admin).
- New models and fields again: reset the database if an earlier version created tables (migrations regenerate from 0001 on each deploy).

## Hosting on a paid server
See **DEPLOY.md** (Hostinger VPS and similar): `docker-compose.prod.yml` (PostgreSQL + app + automatic HTTPS), `scripts/deploy.sh`, `scripts/backup.sh`, `scripts/restore.sh`, `env_production.txt`.

## Garowe Local Government (birth certificates)
- Set `SEED_GAROWE=1` (and optionally `SEED_GAROWE_STAFF=1` for demo accounts `garowe_issuer`, `garowe_approver`, `garowe_admin`; password = `DEMO_PASSWORD`) or run `python manage.py seed_garowe`. It creates the tenant with the Garowe logo and a **Birth Certificate** template: framed A4 landscape certificate in Somali/English following the supplied mockup, automatic registration numbers `GRW-BD-<year>-<000001>`, QR + short code + security code, round stamp, never expires.
- Fields: birth date, place of birth, sex (Lab/Dheddig), father's name, mother's name. The holder name is "Magaca Buuxa". Portal > Design lets the municipality change every text, the signatory title, the stamp text and the field order, with a SAMPLE preview.
- **Confirm who signs** (the template defaults to "Duqa Degmada Garowe / Mayor of Garowe") and change it in Design if the civil registrar or another officer signs.
- Optional in Django admin > Ministries > Garowe: upload a **signature image** (transparent PNG) and/or a **stamp image**; they are printed on every certificate. Without them a generated stamp is used and the signature line stays blank for a wet signature.
- Public verify page for certificates shows only: ministry, document, holder name, registration number, issue date and security code. Parents' names and birth details are never shown publicly.
- Registration numbers are assigned at approval (yearly counter per document type). Legacy registered certificates use the year of their original issue date.
- New fields again: reset the database if an earlier version created tables.
