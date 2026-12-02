# Sertipiko processing pipeline

```mermaid
flowchart LR
  A["1 Acquire: CSV upload / file"] --> B["2 Validate"]
  B -->|invalid| X["Rejected rows<br>(rejected_rows table + CSV report)"]
  B -->|valid| C["3 Clean: trim, title-case, dedupe"]
  C -->|duplicate email| X
  C --> D["4 Process: attendance %, eligible?"]
  D --> E[("5 Store: SQLite<br>attendees + certificate codes")]
  E --> F["6 Generate: PDF (fpdf2) + QR (goQR API)"]
  F --> G["Serve: REST API /api, dashboard, /verify"]
  G --> H["Deliver: Brevo email + delivery log + resend list"]
```

Run it from the command line:

```
python -m pipeline.run                       # data/raw/participants_sample.csv into seminar 1
python -m pipeline.run --seminar 3 --csv path/to/file.csv --no-pdf
```

or upload a CSV on a seminar page (organizer), or `POST /api/pipeline/runs`.

| # | Stage | Code | Input | Output | Rejects / errors |
|---|---|---|---|---|---|
| 1 | Acquire | `pipeline/acquire.py` · `AcquireStage`, `read_participant_csv()` | CSV text or file path | list of row dicts with normalized headers and the CSV line number | `AcquireError` for missing file, empty file, missing columns (run stops) |
| 2 | Validate | `pipeline/validate.py` · `ValidateStage` + validator classes | rows | rows that pass every validator | blank name/email/minutes, bad characters in names, invalid email, minutes not a whole number, negative, or above the seminar length |
| 3 | Clean | `pipeline/clean.py` · `CleanStage`, `clean_rows()`, `smart_title()` | valid rows | trimmed names in title case (keeps "dela", "de", "y"), lower-case emails, integer minutes | duplicate email (case-insensitive, set-based); the first row wins |
| 4 | Process | `pipeline/process.py` · `ProcessStage` | clean rows | each row gets `attendance_pct` and `eligible`; stats: eligible count, average % | none (ineligible rows are kept, just not certified) |
| 5 | Store | `pipeline/store.py` · `StoreStage` | processed rows | attendees upserted by (seminar, email); certificate codes issued or withdrawn | `PipelineError` on database error; whole import rolled back |
| 6 | Generate | `pipeline/generate.py` · `GenerateStage` | issued codes | one PDF per certificate in `data/processed/certificates/seminar_NNNN/` | skipped when `render_pdfs` is off (PDFs then render on first download) |

Every run is logged three ways:

- `pipeline_runs` table: status, records in/out, rejected count, and per stage: status, records in, records out, rejected, seconds, message.
- `rejected_rows` table: CSV line, stage, reason and the raw row.
- `data/processed/pipeline_log.jsonl` (one JSON line per run) and `data/processed/rejected_run_<id>.csv`.

The **Pipeline** page (`/pipeline`) shows the diagram and the last run: each stage with its status, records in and out, and time.

## Example: the sample file

`data/raw/participants_sample.csv` has 28 rows for seminar 1 (240 minutes, 80% rule = 192 minutes):

| What is in the file | What happens |
|---|---|
| 17 rows that meet the rule | stored and certified (including Bea, below) |
| `Mark Torres`, 191 minutes | stored, not eligible (one minute short) |
| `Patricia Ramos` 0 min, `Paolo Manalo` 120 min, `Angelica` 180 min | stored, not eligible |
| **Totals** | **28 rows in · 21 stored · 7 rejected · 17 certificates** |
| blank name | rejected at Validate: "Full name is required." |
| `hannah.cabrera@example` | rejected at Validate: not a valid email address |
| `-15` minutes | rejected at Validate: cannot be negative |
| `300` minutes in a 240-minute seminar | rejected at Validate: must be from 0 to 240 |
| `two hours` | rejected at Validate: must be a whole number |
| `Kevin L0pez` (zero instead of O) | rejected at Validate: invalid character '0' |
| `PARTICIPANT02@...` again | rejected at Clean: duplicate email |
| `bea.salazar@mail.invalid` | certified, but the email fails and lands on the resend list |
