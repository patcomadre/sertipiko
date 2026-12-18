# Sertipiko: Seminar Certificate Generator and Mail-Merge Automation

Import an attendance sheet, and Sertipiko issues verifiable PDF certificates to everyone who stayed long enough, then emails them with a delivery log and a resend list.

**Live URL:** https://sertipiko.onrender.com
· ELEC4 Python Case Study **CS-20** · Pangasinan State University · BSIT IV · SY 2026-2027

---

## 1. Project title and live URL

| | |
|---|---|
| System | Sertipiko (Filipino for "certificate") |
| Case study | CS-20 Seminar Certificate Generator and Mail-Merge Automation |
| Live URL | https://sertipiko.onrender.com |
| Architecture page | `/architecture` on the live site · [`docs/architecture.html`](docs/architecture.html) |
| Pipeline page | `/pipeline` on the live site · [`docs/pipeline.md`](docs/pipeline.md) |

## 2. Problem statement, objectives and intended users

**Problem.** Organizers of seminars and webinars type and email hundreds of certificates one by one. Names get misspelled, people who left early still receive certificates, emails bounce without anyone noticing, and nobody can check whether a certificate someone shows is real.

**Objectives.**
1. Import a participant/attendance list from CSV and reject bad rows with a clear reason.
2. Apply a fair, visible rule (for example "stayed at least 80% of the seminar") to decide who gets a certificate.
3. Fill a certificate template with placeholders (`{name}`, `{seminar}`, `{date}`, …) and generate all PDFs in one batch.
4. Give every certificate a unique code and QR code that anyone can verify on a public page.
5. Email certificates, log every attempt, and keep a resend list for failures.
6. Collect seminar fees online (HitPay sandbox) and issue certificates only after payment.

**Intended users.**

| Role | What they do |
|---|---|
| Organizer (seminar organizers, student organizations) | Create seminars, import attendance, edit the template, send and resend certificates, download a ZIP |
| Participant | Register for seminars, pay fees, view and download their own certificates |
| Verifier (public, no account) | Scan the QR code or type a code to confirm a certificate is real |

## 3. Features

| Feature | Where |
|---|---|
| CSV import through a 6-stage pipeline with rejected-row reasons | Seminar page → *Import attendance*; `/pipeline` |
| Attendance rule (duration × minimum %) and automatic issue/withdraw of certificates | `models/seminar.py`, `services/repository.py::sync_certificate` |
| Certificate template editor with placeholders and live PDF preview | Seminar page → *Certificate template* |
| Batch PDF generation (fpdf2), ZIP download of all certificates | *Download all (ZIP)* |
| Unique checksummed codes + goQR verification QR on every PDF | `/verify`, `/verify/<code>` |
| Email delivery (Brevo, or simulated outbox), delivery log, resend list | Seminar page → *Send certificates* |
| Participant self-registration and HitPay sandbox fee payment | `/seminars/<id>`, participant dashboard |
| REST API used by tests and REST clients | `/api/*` (section 8) |
| Attendance distribution chart (who earned a certificate per attendance band) | Seminar page; `models/seminar.py::attendance_distribution` |
| Attendee list export to CSV (attendance %, payment, certificate code, delivery), safe to open in Excel | Seminar page → *Download attendee list (CSV)*; `services/attendee_export.py` |
| Color-coded import results: attendee rows are green (certificate), yellow (waiting for fee) or red (below the minimum), and rejected CSV rows are red (Validate) or yellow (duplicate removed by Clean), each with a legend | Seminar page → *Attendees*; Pipeline page → *Rejected rows* |
| Signature image (Sgd.) on the certificate: the organizer uploads a scan or photo, the white paper is made transparent, and the signature sits above the signatory line | Template editor → *Signature image (Sgd.)*; `services/signature_image.py` |
| Light and dark mode, phone layout | all pages |

**Screenshots**

| Organizer seminar page | Pipeline page (last run) |
|---|---|
| ![Seminar page](docs/screenshots/seminar.png) | ![Pipeline page](docs/screenshots/pipeline.png) |
| **Certificate PDF (with goQR code)** | **Public verification** |
| ![Certificate](docs/screenshots/certificate.png) | ![Verify page](docs/screenshots/verify.png) |
| **Participant dashboard** | **Architecture page** |
| ![Participant dashboard](docs/screenshots/participant.png) | ![Architecture](docs/screenshots/architecture.png) |

## 4. Tech stack

| Layer | Choice |
|---|---|
| Language / runtime | Python 3.12+ (developed on 3.14, deployed on 3.12.8) |
| Web framework | Flask 3.1 (Jinja2 templates, blueprints) |
| Database | PostgreSQL on Render (live, via `psycopg`); SQLite locally and in tests. Same `?`-placeholder SQL for both (`services/database.py`) |
| PDF | fpdf2 2.9 |
| HTTP client | requests 2.34 (goQR, Brevo, HitPay) |
| Config | python-dotenv |
| Frontend | Server-rendered HTML, one CSS file, small vanilla JS, Mermaid (CDN) for diagrams |
| Testing | `unittest` + `unittest.mock` (also runs under pytest) |
| Production server | gunicorn |
| Hosting | Render free web service (`render.yaml`) |

**Installed Python modules** (`pip freeze`, identical to `requirements.txt`):

```
blinker==1.9.0            Flask dependency (signals)
certifi==2026.11.20       requests dependency (TLS certificates)
charset-normalizer==3.5.3 requests dependency
click==8.5.1              Flask CLI
Flask==3.1.3              web framework
fonttools==4.69.1         fpdf2 dependency
fpdf2==2.9.0              PDF generation
gunicorn==27.0.1          production WSGI server (Render)
idna==3.20                requests dependency
itsdangerous==2.2.0       Flask signed session cookies
Jinja2==3.1.6             templates
MarkupSafe==3.0.4         Jinja2 escaping
pillow==13.0.0            fpdf2 dependency (images, QR PNG)
psycopg==3.3.9            PostgreSQL driver (live database)
psycopg-binary==3.3.9     compiled part of psycopg
python-dotenv==1.2.4      loads .env
requests==2.34.2          external API calls
segno==1.6.6              offline QR fallback when goQR is down
urllib3==2.8.0            requests dependency
Werkzeug==3.1.9           Flask dependency, password hashing
```

## 5. System architecture

Full page: **`/architecture`** on the live site, or open [`docs/architecture.html`](docs/architecture.html) in a browser (light/dark, phone layout).

```mermaid
flowchart TB
  U["Users: Organizer · Participant · Public verifier"] -->|HTTPS| H["Render free web service · gunicorn"]
  H --> FE["Frontend: Jinja2 pages · style.css · app.js"]
  FE --> BE["Backend: Flask app · web/ blueprints · pipeline/ · services/ · models/"]
  BE -->|SQL with ? placeholders| DB[("PostgreSQL (live) / SQLite (local): 9 tables")]
  BE -->|HTTPS GET| QR["goQR API"]
  BE -->|HTTPS POST| EM["Brevo email API"]
  BE -->|HTTPS + webhook| PAY["HitPay (sandbox)"]
```

## 6. Pipeline

```mermaid
flowchart LR
  A["1 Acquire: CSV upload / file"] --> B["2 Validate"]
  B -->|invalid| X["Rejected rows with reason"]
  B -->|valid| C["3 Clean: trim, title-case, dedupe"]
  C -->|duplicate email| X
  C --> D["4 Process: attendance %, eligible?"]
  D --> E[("5 Store: database + certificate codes")]
  E --> F["6 Generate: PDF + goQR"]
  F --> G["Serve: /api, dashboard, /verify"]
  G --> H["Deliver: Brevo email + delivery log"]
```

| Stage | Input → Output |
|---|---|
| 1 Acquire (`pipeline/acquire.py`) | CSV text/file → list of row dicts (headers normalized, aliases like `Name`, `E-mail`, `Minutes` accepted, CSV line number kept) |
| 2 Validate (`pipeline/validate.py`) | rows → valid rows; each invalid row saved with the reason (blank fields, bad email, minutes not 0..duration) |
| 3 Clean (`pipeline/clean.py`) | valid rows → tidy rows (names title-cased but "dela"/"de" kept, emails lower-case, ints), duplicates removed with a set |
| 4 Process (`pipeline/process.py`) | clean rows → rows with `attendance_pct` and `eligible`; stats |
| 5 Store (`pipeline/store.py`) | processed rows → attendees upserted; certificate codes issued/withdrawn in one transaction |
| 6 Generate (`pipeline/generate.py`) | issued codes → one PDF each (optional; otherwise rendered on first download) |

Serve and visualize: results are exposed through `/api/*`, the `/pipeline` page (last run per stage) and the attendance distribution chart on each seminar page.

Run it: `python -m pipeline.run` (sample CSV into seminar 1). Details and a worked example: [`docs/pipeline.md`](docs/pipeline.md). Every run is shown on `/pipeline`.

## 7. Course topics map

| Syllabus topic | File · function / class | How it is used |
|---|---|---|
| Variables, data types, comments | `models/seminar.py` · `Seminar`, `Attendee` | typed fields (int, float, str, bool); comments explain each rule |
| `input()` | `scripts/seed.py` · `main()` | asks the user to type `YES` before wiping the database with `--reset` |
| Arithmetic `+ - * / // % **` | `models/seminar.py` · `Seminar.required_minutes()` (`*`, `+`, `//`), `Attendee.attendance_pct()` (`/`, `*`), `format_hours()` (`//`, `%`); `services/certificate_codes.py` · `checksum()` (`*`, `+`, `%`), `CODE_SPACE` (`**`); `web/pages.py` · `dashboard()` (`-` / sums) | certificate rule, attendance %, "2 hours and 30 minutes", check digits |
| Strings and string methods | `pipeline/clean.py` · `smart_title()` (`split`, `lower`, `upper`, `join`); `services/certificate_codes.py` · `normalize_code()` (`strip`, `upper`, `replace`); `services/template_renderer.py` · `render()` | name cleaning, code normalization, mail-merge |
| String formatting | `services/certificate_codes.py` · `make_code()` (`f"{seminar_id:04d}"`); `pipeline/run.py` · `print_summary()` (aligned f-strings) | code format, CLI table |
| Selection `if / if-else / if-elif-else` | `pipeline/validate.py` · `IntegerRangeValidator.check()`; `services/repository.py` · `sync_certificate()`; `services/email_service.py` · `BrevoEmailSender.send()` | validation rules, issue vs. withdraw, error messages |
| `for`, `while`, `break`, `continue` | `while`: `certificate_codes.generate_unique_code()`; `break`: `acquire.read_participant_csv()` (row limit), `pipeline/run.run_pipeline()` (stop after failed stage); `continue`: `acquire.read_participant_csv()` (blank lines), `validate.ValidateStage.run()`, `clean.clean_rows()` | loops over rows, retries |
| Lists, tuples, dictionaries | lists of row dicts in every stage; tuples `REQUIRED_HEADERS`, `STAGE_NAMES`, `ROLES`; dicts `HEADER_ALIASES`, `PLACEHOLDERS`, `User.from_row()` role → class lookup | records, lookup tables, config, API JSON |
| Sets | `pipeline/clean.py` · `clean_rows()` (`seen_emails`); `services/repository.py` · `existing_codes()` + `certificate_codes.generate_unique_code()`; `services/database.py` · `count_rows()` (allowed tables) | duplicate detection, membership checks |
| Functions and modules (packages) | `pipeline/`, `services/`, `models/`, `web/`, `scripts/` | one module per pipeline stage, services split by job |
| Exceptions: custom classes, `try/except/else/finally` | `errors.py` (13 classes); `pipeline/base.py` · `PipelineStage.execute()` (all four clauses); `services/qr_service.py` · `get_qr_png()` (`else`); `pipeline/run.py` · `main()` (`finally`) | stage failures logged, friendly messages, API error JSON |
| File input/output | read: `pipeline/acquire.py` · `AcquireStage.run()` (CSV), `services/database.py` · `init_db()` (schema.sql); write: `pipeline/run.py` · `write_reports()` (JSONL + CSV), `pipeline/generate.py` (PDFs), `services/email_service.py` · `SimulatedEmailSender.send()` (outbox), `services/qr_service.py` (QR cache), `services/attendee_export.py` · `build_attendees_csv()` (CSV download) | input CSVs, logs, reports, certificates |
| Recursion | `services/pdf_renderer.py` · `fit_font_size()` | shrinks a long attendee name 2 pt at a time until it fits the certificate; base cases: it fits, or the minimum size is reached |
| Classes, objects, constructors, instance variables, methods | `models/user.py` · `User.__init__`; `models/seminar.py`; `services/payment_service.py` · `HitPayGateway`; `pipeline/acquire.py` · `AcquireStage.__init__` | domain models and service classes |
| Access modifiers | `User.__password_hash` (private, name-mangled); `HitPayGateway._api_key`, `HitPayGateway._webhook_salt`, `BrevoEmailSender._api_key`, `AcquireStage._path` (protected) | secrets never leave their object |
| Inheritance and polymorphism | `pipeline/base.py` · `PipelineStage` → 6 stage subclasses override `run()`; `pipeline/validate.py` · `RowValidator` → 4 validators override `check()`; `services/email_service.py` · `EmailSender` → `BrevoEmailSender`, `SimulatedEmailSender` override `send()`; `models/user.py` · `User` → `Organizer`, `Participant` override `can_manage()`, `home_endpoint()` | the runner, validators, delivery and permissions call one method name on different classes |
| Git and GitHub | this repository (section 17) | feature branches, pull requests, every member commits |

## 8. RESTful API

Base path `/api`. JSON in, JSON out. Errors always look like `{"error": "message"}` (plus `"field"` for validation errors). Sign in with `POST /api/auth/login`; the session cookie is then sent automatically (Postman/Thunder Client keep it). State-changing calls must send `Content-Type: application/json`.

| Method | Path | Description | Request body | Sample response | Role |
|---|---|---|---|---|---|
| POST | `/api/auth/login` | Sign in | `{"email","password"}` | `200 {"user":{"id":1,"role":"organizer",...}}` · `401` | public |
| POST | `/api/auth/logout` | Sign out | – | `204` | any |
| POST | `/api/users` | Create an account | `{"full_name","email","password","role","organization"}` | `201 {"user":{...}}` · `400` · `409` | public |
| GET | `/api/me` | Current user | – | `200 {"user":{...}}` · `401` | signed in |
| GET | `/api/seminars` | List seminars (`?mine=1` for your own) | – | `200 {"seminars":[...],"count":25}` | public |
| POST | `/api/seminars` | Create a seminar | `{"title","event_date","duration_minutes","min_attendance_pct","fee","speaker","venue"}` | `201 {"seminar":{...}}` · `400` | organizer |
| GET | `/api/seminars/<id>` | One seminar | – | `200 {"seminar":{...}}` · `404` | public |
| PUT | `/api/seminars/<id>` | Update (re-checks every certificate) | same as POST | `200` · `400` · `403` · `404` | owner |
| DELETE | `/api/seminars/<id>` | Delete with its attendees | – | `204` · `403` | owner |
| GET / PUT | `/api/seminars/<id>/template` | Read / update the certificate template | `{"heading","body","signatory_name","signatory_title","accent_color"}` | `200 {"template":{...}}` · `400 {"error":"Unknown placeholder {nmae}..."}` | owner |
| GET | `/api/seminars/<id>/attendees` | Attendees with code and delivery status | – | `200 {"attendees":[...],"count":21}` | owner |
| POST | `/api/seminars/<id>/attendees` | Add one attendee | `{"full_name","email","attended_minutes","affiliation"}` | `201 {"attendee":{...,"code":"CERT-0001-..."}}` · `400` · `409` | owner |
| GET / PUT / DELETE | `/api/attendees/<id>` | Read / update / remove | PUT: same as POST | `200` · `204` · `400` · `404` | owner |
| GET | `/api/certificates?seminar_id=` | Your certificates (organizer: your seminars; participant: your email) | – | `200 {"certificates":[...],"count":17}` | signed in |
| GET | `/api/certificates/<code>` | Public verification (no email shown) | – | `200 {"valid":true,"certificate":{...}}` · `400` bad format/checksum · `404` | public |
| POST | `/api/seminars/<id>/deliveries` | Email unsent (`all`) or retry failed (`failed`) | `{"mode":"all"}` | `200 {"attempted":3,"sent":0,"simulated":2,"failed":1,"errors":[...]}` | owner |
| GET | `/api/seminars/<id>/resend-list` | Certificates whose last email failed (fix the address, then resend) | – | `200 {"seminar_id":1,"resend_list":[{"attendee_id":7,"full_name":"...","email":"x@bad.invalid","code":"CERT-0001-..."}],"count":1}` · `403` · `404` | owner |
| GET | `/api/deliveries?seminar_id=&status=failed` | Delivery log | – | `200 {"deliveries":[...],"count":1}` | organizer |
| GET | `/api/pipeline/runs` | Your pipeline runs | – | `200 {"runs":[...]}` | organizer |
| GET | `/api/pipeline/runs/<id>` | One run with rejected rows | – | `200 {"run":{"stages":[...],"rejected_rows":[...]}}` | owner |
| POST | `/api/pipeline/runs` | Run the pipeline on CSV text | `{"seminar_id":1,"csv_text":"full_name,email,attended_minutes\n...","render_pdfs":false}` | `201 {"run":{...}}` · `422` if a stage failed | owner |
| GET | `/api/stats` | Users per role and records per table (sample-data check) | – | `200 {"users_per_role":{"organizer":25,"participant":40},"records_per_table":{"seminars":25,...}}` | public |
| GET | `/api/payments/status` | Is online payment on? | – | `200 {"provider":"hitpay","enabled":true,"mode":"sandbox","message":"Sandbox: no real money moves."}` | public |
| GET | `/api/payments` | Your payments | – | `200 {"payments":[...]}` | signed in |
| POST | `/api/payments/hitpay/webhook` | HitPay event webhook (`payment_request.completed`) | HitPay's JSON + `Hitpay-Signature` header | `200 {"status":"paid"}` · `401` bad signature | HitPay |

Sample: `GET /api/certificates/CERT-0001-JCNVYK-79`

```json
{
  "valid": true,
  "certificate": {
    "code": "CERT-0001-JCNVYK-79",
    "full_name": "John Paul de Guzman",
    "seminar": "Python for Data Cleaning",
    "event_date": "2026-09-04",
    "organizer": "PSU Junior Philippine Computer Society",
    "attendance_pct": 100.0,
    "issued_at": "2026-12-02 15:03:11"
  }
}
```

*(Codes are random, so yours will differ after seeding.)*

## 9. External APIs and payments

| API | Link | Used for | Key? | Failure handling |
|---|---|---|---|---|
| goQR (QR code generator) | https://goqr.me/api/ | QR image of each certificate's verify URL, printed on the PDF | No | 5 s timeout; cached on disk + memory; if goQR fails or blocks the server, the same QR is drawn offline with `segno` (`services/qr_service.py::local_qr_png`) |
| Brevo transactional email | https://developers.brevo.com/ | Emails the certificate PDF as an attachment | Yes (`EMAIL_API_KEY`, free tier 300/day) | 10 s timeout; HTTP errors, 429 limit and timeouts become a `failed` delivery on the resend list; without a key the **simulated** sender writes to `data/processed/outbox/` |
| HitPay Payment Requests (payment) | https://docs.hitpayapp.com/ | Seminar fees via HitPay's hosted checkout | Yes (`HITPAY_API_KEY`, **sandbox only**) | 10 s timeout; friendly message; the client only calls `api.sandbox.hit-pay.com`, so a live key cannot move real money |
| Mermaid (CDN) | https://mermaid.js.org/ | Draws the pipeline diagram in the browser | No | `<noscript>` text fallback |

**Payment notes (sandbox only).** We first tried Xendit, but its Philippine onboarding only accepts SEC-registered corporations, OPCs and partnerships, so as students we use HitPay's sandbox (also allowed for CS-20). The fee comes from the database, never the browser. Users pay on HitPay's hosted page, so card and e-wallet details never reach our server. A fee is marked paid only after HitPay confirms it: the webhook's `Hitpay-Signature` must equal HMAC-SHA256 of the raw body with our webhook salt (checked with `hmac.compare_digest`), and the server then asks HitPay for the payment request status itself (`web/api.py::api_hitpay_webhook`, `web/pages.py::payment_return`). Pages show a "Test mode, no real money moves" notice. The webhook URL registered in HitPay's sandbox dashboard is `https://sertipiko.onrender.com/api/payments/hitpay/webhook`.

**Proof: sandbox payment on the live site (December 8, 2026, 11:38 AM PH time).** A participant (`participant12@sertipiko.test`) registered for *Mental Health First Response* (fee ₱300 from the database) and pressed **Pay ₱300.00 online**. Sertipiko created a HitPay payment request, and the participant paid on HitPay's sandbox checkout with QR Ph (netbank). HitPay then sent the participant back to Sertipiko, which asked HitPay for the status before showing *"Payment confirmed by HitPay (sandbox). Reference a368b506-e220-4dff-b49e-0611767240a2."* No real money moved.

| Step | Screenshot |
|---|---|
| 1. Registered; the fee button and the "Test mode" notice | ![Seminar page with Pay button](docs/screenshots/payment-1-seminar.png) |
| 2. HitPay sandbox checkout (PHP 300.00, "Sandbox Mode") | ![HitPay sandbox checkout](docs/screenshots/payment-2-checkout.png) |
| 3. Back on Sertipiko: payment confirmed with HitPay's reference | ![Payment confirmed](docs/screenshots/payment-3-confirmed.png) |
| 4. Our API on the live site lists the payment as paid | ![GET /api/payments](docs/screenshots/payment-4-api.png) |

Our own API on the live site (`GET /api/payments/status` and `GET /api/payments`, signed in as the participant; times are UTC):

```json
{
  "status": {"enabled": true, "message": "Sandbox: no real money moves.", "mode": "sandbox", "provider": "hitpay"},
  "payment": {
    "id": 75, "title": "Mental Health First Response", "amount": 300.0, "provider": "hitpay",
    "status": "paid", "method": "QRPH_NETBANK",
    "invoice_id": "a368b503-3c8e-4805-a531-9f764cd3e641",
    "reference": "a368b506-e220-4dff-b49e-0611767240a2",
    "external_id": "SRT-350-5a15c591",
    "created_at": "2026-12-08 03:38:07", "paid_at": "2026-12-08 03:39:34"
  }
}
```

This record is stored in the live PostgreSQL database, so it stays after restarts and redeploys.

## 10. Installation and run

```powershell
git clone https://github.com/<owner>/<repo>.git
cd <repo>
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
pip list                          # show installed modules
copy .env.example .env            # macOS/Linux: cp .env.example .env
python -m unittest discover -s tests -v
python -m scripts.seed            # sample data (the app also seeds an empty DB itself)
python -m pipeline.run            # run the pipeline once from the command line
python app.py                     # or: flask --app app run --debug
```

Open http://127.0.0.1:5000. If Windows says the port is not allowed, run `$env:PORT="5050"; python app.py` and open http://127.0.0.1:5050.

`python -m http.server` only serves static files, so it cannot run Sertipiko (it has Python logic, a database and a REST API). You can still use it to open the architecture page alone: `cd docs` then `python -m http.server`, and open http://localhost:8000/architecture.html.

## 11. Environment variables

| Variable | Example | Required | Purpose |
|---|---|---|---|
| `SECRET_KEY` | long random string | yes (prod) | signs session cookies |
| `APP_BASE_URL` | `https://sertipiko.onrender.com` | yes (prod) | address put in QR codes and emails |
| `DATABASE_URL` | `postgresql://…` | live only | hosted PostgreSQL; Render fills it in from `render.yaml`. Blank = use SQLite |
| `DATABASE_PATH` | `instance/sertipiko.db` | no | SQLite file used when `DATABASE_URL` is blank |
| `CERT_OUTPUT_DIR` | `data/processed/certificates` | no | where PDFs are saved |
| `AUTO_SEED` | `1` | no | seed sample data when the database is empty |
| `EMAIL_API_KEY` | `xkeysib-...` | no | Brevo API key; blank = simulated email |
| `EMAIL_SENDER` | `yourname@gmail.com` | with key | verified Brevo sender address |
| `EMAIL_SENDER_NAME` | `Sertipiko Certificates` | no | sender display name |
| `HITPAY_API_KEY` | from HitPay **sandbox** dashboard | no | HitPay sandbox API key; blank = payments off |
| `HITPAY_WEBHOOK_SALT` | from the webhook endpoint in HitPay | with key | verifies `Hitpay-Signature` on webhooks |
| `HITPAY_CURRENCY` | `PHP` | no | currency of seminar fees |

## 12. Database setup and sample data

Schema: [`services/schema.sql`](services/schema.sql) (created automatically on start).

```mermaid
erDiagram
  users ||--o{ seminars : organizes
  seminars ||--|| certificate_templates : has
  seminars ||--o{ attendees : lists
  attendees ||--o| certificates : earns
  certificates ||--o{ deliveries : "emailed in"
  attendees ||--o{ payments : pays
  seminars ||--o{ pipeline_runs : imports
  pipeline_runs ||--o{ rejected_rows : rejects
```

Seed: `python -m scripts.seed` (or `python -m scripts.seed --reset` to start over). All names are made up and every email uses a reserved test domain (`.test`, `example.com`, `.invalid`); passwords are hashed with scrypt.

| User role | Sample accounts |
|---|---|
| organizer | 25 (`organizer01` … `organizer25@sertipiko.test`) |
| participant | 40 (`participant01` … `participant40@sertipiko.test`) |

| Table | Records after seeding |
|---|---|
| users | 65 |
| seminars | 25 (20 past, 5 upcoming; 6 paid) |
| certificate_templates | 25 |
| attendees | 348 |
| certificates | 243 |
| deliveries | 243 (including failed ones on resend lists) |
| payments | 74 |
| pipeline_runs | 20 |
| rejected_rows | 51 |

Sample CSV files: [`data/raw/participants_sample.csv`](data/raw/participants_sample.csv) (28 rows with deliberate mistakes); the seed builds one attendance sheet per seminar.

**Test logins (sample data only):**

| Role | Email | Password |
|---|---|---|
| organizer | `organizer01@sertipiko.test` | `Organizer#2026` |
| organizer | `organizer03@sertipiko.test` (paid seminar) | `Organizer#2026` |
| participant | `participant01@sertipiko.test` | `Participant#2026` |
| participant | `participant02@sertipiko.test` | `Participant#2026` |

## 13. Testing

```
python -m unittest discover -s tests -v
python -m unittest discover -s tests -v 2> docs/test-results.txt
```

155 tests, all passing on SQLite (`set TEST_DATABASE_URL=postgresql://…` runs the same suite on Postgres) ([`docs/test-results.txt`](docs/test-results.txt)). External APIs are always replaced with `unittest.mock.patch`, so tests never need the internet.

| File | Covers |
|---|---|
| `tests/test_pipeline_stages.py` | every stage: positive, negative and boundary cases (for example exactly 80% passes, 79% fails; 0 and full duration pass, +1 fails); base class `execute()` |
| `tests/test_pipeline_run.py` | whole run, run log, JSONL/CSV reports, failed stage stops the run |
| `tests/test_models.py` | constructors, inherited and overridden methods, private password hash, attendance chart bands |
| `tests/test_services.py` | codes and checksums, template placeholders, PDF render and recursion, goQR / Brevo / HitPay with mocks (success, timeout, HTTP error, 429) |
| `tests/test_repository.py` | validation, duplicates (409), SQL injection stays text, certificate issue/withdraw, payments, delivery log and resend list, ZIP |
| `tests/test_api.py` | every endpoint with the Flask test client: status codes, JSON, permissions, webhook token, `/api/stats`, resend list (401/403/404) |
| `tests/test_attendee_export.py` | attendee CSV export: header and rows, blank cells, commas and quotes, Excel formula cells neutralized, `TypeError` on bad input, file name; download route (owner 200, other organizer and participant 403, signed out → login, unknown seminar 404) |
| `tests/test_color_and_signature.py` | signature image: paper made transparent and trimmed, JPG accepted, empty/too large/non-image/GIF/blank paper rejected; old database gets the new column; signature reaches the PDF; upload, preview and remove in the template editor, a bad file saves nothing, other organizer 403; attendee and rejected rows colored by status |
| `tests/test_pages.py` | sign-up/sign-in, CSRF, open redirect, organizer workflow end to end, participant pay flow, `/healthz` with the database up and down (mocked) |

Every custom exception is checked with `assertRaises`.

![Test run](docs/screenshots/tests.png)

## 14. Deployment

Platform: **Render** free web service.

1. Push the repository to GitHub.
2. Render → **New → Blueprint** → choose the repository (it reads [`render.yaml`](render.yaml)).
   Build: `pip install -r requirements.txt` · Start: `gunicorn "app:create_app()" --workers 1 --timeout 120`.
3. In the service's **Environment**, set `APP_BASE_URL` to the live URL, and optionally `EMAIL_API_KEY`/`EMAIL_SENDER` and `HITPAY_API_KEY`/`HITPAY_WEBHOOK_SALT`.
4. Deploy, then open the URL and test: sign in, import `participants_sample.csv`, send, verify a code, and (if HitPay is on) a sandbox payment.
5. Health check: Render calls `/healthz` (`healthCheckPath` in `render.yaml`). It runs `SELECT 1` on the database and answers `200 {"status":"ok","database":"ok"}`, or `503` when the database is unreachable, so a broken deploy never replaces the live one.
6. Auto-deploy: the **Render GitHub App** must have access to the repository (GitHub → Settings → Applications → Render). Without it, Render cannot see new commits and only manual deploys work; we hit this on December 8 and fixed it by installing the app for `sertipiko` only.

Free-tier limits we ran into: the service sleeps after 15 minutes (first request takes about a minute, so open it before presenting). The web service has no permanent disk, so at first the SQLite file was wiped on every restart and accounts made during a demo disappeared. We moved the live data to Render's free PostgreSQL (`render.yaml` creates it and sets `DATABASE_URL`), which keeps data across restarts; PDFs are still re-rendered on demand. Render's free database expires 30 days after creation. The app seeds an empty database on its first start (about 20 seconds, hence `--timeout 120`).

## 15. AI slop vs. engineered comparison

See `/compare` on the live site and [`ai-slop/README.md`](ai-slop/README.md). Unreviewed AI output is kept in `ai-slop/` and never deployed.

| Row | AI slop | Engineered |
|---|---|---|
| Code structure | one function reads, validates, cleans and saves | one class per stage, shared `PipelineStage` base |
| Readability | nested ifs, no docstrings | small named functions, docstrings, constants |
| Validation | only checks for "@" | validator classes: required, name, email pattern, minutes range |
| Error handling | `except: pass` hides problems | custom exceptions; each rejected row keeps its reason |
| Security | f-string SQL, hard-coded `sk_live_` key | `?` placeholders, `.env`, CSRF, hashed passwords |
| Accessibility | grey on purple, unlabeled inputs | labels, focus rings, linked error messages, skip link |
| Responsiveness | fixed 1200 px widths | fluid; tables become cards on phones |
| Performance | list duplicate check, connection per row | set lookups, one transaction per import |
| Tests | 0 of 9 checks pass (`python ai-slop/run_slop_tests.py`) | 9 of 9, plus 155 unit tests |
| Documentation | none | README, pipeline.md, architecture page |

| Before (AI slop) | After (engineered) |
|---|---|
| ![Slop desktop](static/compare/slop-desktop.png) | ![Engineered desktop](static/compare/engineered-desktop.png) |
| ![Slop phone](static/compare/slop-phone.png) | ![Engineered phone](static/compare/engineered-phone.png) |

## 16. AI usage disclosure

| Tool | Used for |
|---|---|
| Claude Code (Anthropic) | scaffolding the project structure, first drafts of modules, tests and documentation, screenshots, and the GitHub/Render setup; the group reviewed, ran and edited the result |

Every member reviewed the code they present and can explain it without AI help.

## 17. Contributors

| Name | GitHub username | Role |
|---|---|---|
| John Patrick Mararac Comadre | [`patcomadre`](https://github.com/patcomadre) | Project lead: pipeline, deployment (Render, PostgreSQL), tests |
| Rizalyn Cantong | [`rizalyncantong5-cloud`](https://github.com/rizalyncantong5-cloud) | Backend: REST API, database, email (Brevo), payments (HitPay) |
| Maricar Vinluan | [`maricarvinluan`](https://github.com/maricarvinluan) | Frontend: pages and design, certificate PDF, architecture page, AI slop comparison |
| Jasmine Joy Prado | [`jasminejoyprado`](https://github.com/jasminejoyprado) | Reports and file output: attendee CSV export, its tests |

How we work in GitHub (branches, pull requests, commit messages): [`docs/CONTRIBUTING.md`](docs/CONTRIBUTING.md).
