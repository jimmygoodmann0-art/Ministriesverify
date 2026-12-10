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

## Garowe Local Government (birth certificates)

`entrypoint.sh` runs `python manage.py seed_garowe` on every start. It is idempotent: it creates **Garowe Local Government** (with its logo) and a **Birth Certificate** document type if missing, and never overwrites a design staff have edited. It creates no users.

- Super admins can issue for Garowe immediately. For municipal staff, add Memberships in `/admin/`, or run `python manage.py seed_garowe --issuer USER --approver USER --admin USER` (users must already exist).
- Fields: full name (holder), date of birth, place of birth, sex, father, mother, registration number. The public verify page for Garowe birth certificates looks like the certificate. To keep fields off that public page (for example `father_name,mother_name,dob`), set "Hide on the public verification page" on the Design page; the printed PDF is unchanged.
- The layout is a landscape A4 certificate (`layout_config.style = "certificate"`). Header lines, title, rows and stamp text can be changed in `layout_config`; accent colour and background are editable in the portal Design page.
- The header (Puntland coat of arms, Ministry of Interior lines), issue place and stamp text come from `layout_config`; the signatory title (default "Duqa Degmada Garowe / Mayor of Garowe") is set on the ministry in `/admin/`.

### Garowe features (registry tools)
- **Document types** created by `seed_garowe`: Birth and Death certificates, Business Licence, Building Permit, Market Stall Permit, Residency Letter. Marriage Certificate is issued by a separate issuer, the **Ministry of Endowments and Religious Affairs**, with its own header, staff and signer (add its staff with `seed_garowe --ministry ministry-of-endowments --issuer USER ...` or in `/admin/`). Somali wording should be checked by a native speaker.
- **Automatic numbers** (`layout_config.auto_number`): e.g. `GAR-BC-2026-000123`, assigned when a document is approved, restarting each year. A reissue keeps the old number.
- **Duplicate warning** (`layout_config.duplicate_keys`): saving or importing a person with the same name and key fields shows a warning; staff can confirm it is a different person.
- **Duplicate copy** button on an issued document: same record and number, printed as "DUPLICATE COPY No. N"; the previous copy shows REPLACED once the new one is approved.
- **Fees**: optional `receipt_no` and `fee_paid` fields (not printed). Totals appear under Registry statistics.
- **Registry statistics** (portal sidebar): issued per month by type, by staff, sex and place of birth, fees, public checks, with CSV download.
- **Notify the family**: store `contact_phone` (with country code) and use Send by WhatsApp / SMS on an issued document. It opens WhatsApp or the SMS app with the verification link ready to send; nothing is sent automatically.
- **Printing**: select certificates in Documents and choose Print certificates (A4) or (A5).
- **Old registers**: use Import (CSV) on a document type, or Register old paper for existing certificates.

### Registry tools, part 2
- **Online applications**: types with `layout_config.public_apply = true` (Birth, Business Licence, Building Permit, Market Stall, Residency Letter) can be applied for at `/apply/`. The applicant gets a tracking number (`APP-XXXXXXXX`) and follows it at `/track/`. Staff review them under **Online applications** in the portal: accept (becomes a normal draft; a different person must approve) or reject with a reason the applicant sees. Public applications are stored as draft documents owned by an inactive account called `online-applications`, can never be approved before staff accept them, and are rate limited with a hidden spam field. Marriage and Death certificates are not open to the public.
- **Expiring soon**: lists documents expiring within 15 to 180 days (and ones that expired in the last 30), with WhatsApp/SMS reminders and a bulk "Create renewals" button.
- **Linked records**: a Death Certificate with `birth_certificate_no` marks that birth record "deceased" (shown on the public verify page); revoking the death certificate removes the mark. Marriage Certificates can carry the spouses' birth numbers. The portal shows linked records on each document.
- **Security** (admins): sign-ins from a new browser, failed sign-ins by address (super admin), audit log CSV download, and the paper-serial list. Record the number printed on the security paper on each document's page; a serial cannot be used twice.
- **Somali portal**: English | Soomaali switch at the bottom right of every portal page. Unlisted text stays English; add more in `portal/lang.py`. Please have a Somali speaker review it.
- No database tables were added. Everything is stored in existing records, so no migration is needed.

## Registry tools, part 3

- New Garowe types: **Certificate of No Objection** (GAR-NO, 90 days) and **Resident ID Card** (GAR-ID, card layout, 5 years, needs a photo, not offered for online application).
- New Ministry of Endowments type: **Divorce Certificate** (AWQ-DV). Seeded by `seed_garowe` on every start; existing types are not overwritten.
- **Help guide** (sidebar, `/portal/guide/`): Somali and English staff guide covering roles, issuing, lost certificates, corrections, revoking, online applications, renewals, security and a suspected-fake checklist. `?pdf=1&lang=so|en` downloads a PDF. Text lives in `portal/guide.py`.

## Registry tools, part 4

- **Photo on certificates**: Design > the document type > "Print the holder photo on the certificate" (certificate style only; off by default). The photo uploaded with the document is printed in the details panel and shown on the public verify page. The Resident ID Card already prints its photo.
- **Public statistics** (`/stats/`, linked from the verify home page): anonymous totals of documents issued and checks made, last 6 months, by document type. No personal data. Cached for 10 minutes.

## Registry tools, part 5

- **Backups**: existing backup (Health page, GitHub workflow) kept. New: `python manage.py check_backup backup.json.gz` confirms a backup file is readable and holds data (run it on a downloaded file now and then; a backup you never tested is a guess). The Alerts page warns when no backup was taken for 2 days.
- **Alerts** (sidebar, admins): open public reports, repeated failed sign-ins, many unknown codes from one address, a document checked unusually often, missing backup, database nearly full (`DB_LIMIT_MB`, default 500), applications waiting over 3 days, old drafts, documents expiring in 14 days. A count shows in the sidebar. Optional daily e-mail: set `ALERT_EMAIL` (comma separated) and `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`; the GitHub workflow calls `/portal/alerts/cron/` with the backup token.
- **Mobile money**: every type now has "Payment method" (EVC Plus, Zaad, eDahab, Cash) and "Transaction ID" fields (staff only). The same transaction ID cannot be saved on two documents. "Receipt (PDF)" button on a document with a fee. Registry statistics show fees by method. Payments are recorded by staff; the system does not connect to the mobile money companies.
- **Somali review** (super admin, sidebar): edit portal Somali texts in the browser, download all texts as CSV for a reviewer and upload the corrected CSV. Edits are stored in the audit log, so they are backed up with the database.
- **Offline scanner** (`/scan/`): "Download list for offline use" stores hashed document IDs, state, expiry and security code on the phone (no names). Without internet the scanner uses that list and shows VALID / EXPIRED / REVOKED with the security code to compare. It cannot check the signature offline, and it cannot know about changes made after the last download.
- **Tests**: `VERIFY_SIGNING_KEY=<32+ random characters> DEBUG=1 python manage.py test` (documents, verify, portal). They were written without being able to run Django, so fix any failing assumptions on first run.
- **Migrations**: not committed yet (this needs a working Django). One time, on your computer or Render shell: `python manage.py makemigrations ministries documents verify portal api`, commit the `migrations/` folders, then set `ALLOW_AUTO_MIGRATIONS=0`.

- **Alert e-mail through Google Apps Script** (no SMTP password needed): paste `docs/apps_script_mailer.gs` into a new Apps Script project, add the script property `TOKEN`, deploy it as a web app, then set `APPS_SCRIPT_URL`, `APPS_SCRIPT_TOKEN` and `ALERT_EMAIL` on Render. If those are set they are used; otherwise the `EMAIL_HOST` settings are used.

## Local Government and Ministries (presentation split)

- Organisations listed in `LOCAL_GOVERNMENT_SLUGS` (comma separated, default `garowe-local-government`) are **Local Government**; all others are **Ministries**. To add a municipality, add its slug on Render. No database change.
- Staff who can access both groups see tabs at the top of the portal (Everything / Local Government / Ministries). The choice is remembered and narrows everything: documents, issuing forms and document types, applications, design, statistics, alerts and exports. In one section you see nothing from the other. Staff of only one group see no tabs and only their own work, as before.
- The public "apply online" page and the public statistics page list the two groups separately.
- **Look per group**: Local Government staff get a green portal with the Garowe logo; ministry staff get a blue portal with the Puntland arms. Staff in only one group always get their group's look; staff in both get the look of the selected tab. Edit colours and titles in `portal/branding.py`.
- **Staff page** (sidebar, admins): create staff, give or remove roles, make a new password (shown once), switch accounts off. Organisation admins manage only their own organisation and cannot create admins; super admins manage all. Staff change their own password under **Change password**. The raw Django admin link is no longer in the sidebar. To keep the admin screen (needed to create new organisations) out of sight, set `ADMIN_URL` on Render to a secret path such as `office-7k2x/`; it is then at `/office-7k2x/`.
- **Session limits**: staff are signed out after 30 minutes of inactivity (`SESSION_IDLE_MINUTES`) and after 12 hours in total (`SESSION_MAX_HOURS`), and when the browser closes. A warning with a "Stay signed in" button appears one minute before an idle sign-out.
- **Two-factor login (MFA)** already includes the QR code, the typed setup key (shown in groups of four) and 10 one-time recovery codes. Make it compulsory for every staff account by setting `REQUIRE_2FA=all` on Render (default: super admins only). Admins can see who has it on and press **Reset 2FA** on the Staff page for someone who lost their phone.

## Registry tools, part 6

- **Printing queue** (sidebar): approved certificates not yet printed. Enter the pre-printed paper serial, tick, "Mark printed". Stores `printed_at`, `printed_by`, `paper_serial`; a serial cannot be used twice.
- **Lost paper register** (admins; each entry belongs to one organisation, super admins can also choose "All organisations"): record lost or stolen serials (single or range such as A0001000 to A0001100). Staff cannot record a listed serial, certificates already printed on listed sheets are flagged in the register, in Alerts, and on their public verification page. "Paper found" removes the flag.
- **Organisations** (super admin): create and edit organisations (name, Ministry or Local Government, signatory, contact, colour, logo, active) without the Django admin. Local Government ones get a slug starting `lg-` and join the Local Government section automatically.
- **Report a fake follow-up**: the reporter gets a reference (RPT-00012-AB12) and can check `/report-status/`. Admins close a report on the Reports page with an outcome (confirmed fake, genuine, need more information, no action) and an optional short note shown to the reporter. No personal data of the holder is shown.
- **Paper serial prefix per organisation**: on the Organisations page give each organisation its own prefix (e.g. `GAR-`, `MOH-`). Prefixes cannot overlap. Once set, staff of that organisation can only record sheets starting with it, so one organisation's paper cannot be used (or hidden) in another's stock. Leave it empty to turn the rule off for an organisation.

## Registry tools, part 6

- **Printing queue** (sidebar): approved certificates not yet printed. Print, enter the serial number of the security-paper sheet, press *Mark as printed*. Stores `printed_at`, `printed_by`, `paper_serial` on the document. A serial that is already used or on the lost register is refused.
- **Lost paper register** (admins): add a serial or range (e.g. `A0001000` to `A0001100`) when sheets go missing. Certificates already printed on those sheets are listed, appear in Alerts, and show a warning on their public verification page. *Sheets found* clears an entry. Entries are audit-log rows.
- **Organisations** (super admin): create or edit an organisation (name, Ministry or Local Government, signatory, contact, colour, logo) without the Django admin. Local Government organisations get a slug starting `lg-`, which is how the Local Government / Ministries split recognises them.
- **Report a fake follow-up**: after reporting, the public gets a reference such as `RPT-00012-AB12` and can check `/report-status/` (also linked from the home page). Admins close a report from the Reports page by choosing an outcome (confirmed fake, genuine, need more information, no action) and an optional short note.

## Registry tools, part 7

- **Security paper** (admins; replaces the lost paper page): record each batch of blank sheets an office receives (`A0001000` to `A0001999`). Once an office has a batch, only serials inside its batches are accepted at printing. The page shows per batch: sheets, printed, lost-unused and left; Alerts warns when fewer than `PAPER_LOW_STOCK` (default 50) sheets are left. Lost-sheet reports can be for one organisation or all.
- **Public posters** (sidebar): A4 "Hubi shahaadadaada / Verify your certificate" sign per organisation with a QR code to the public site.
- **Statistics access** (admins): create read-only keys for other agencies. They can read only `GET /api/v1/statistics/?from=&to=` (anonymous totals for the organisation: issued, revoked, checks, by type and month); every other endpoint answers 403. Full integration keys are still made by a super admin in the Django admin.
