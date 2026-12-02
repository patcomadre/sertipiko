# AI slop (do not deploy)

This folder keeps the unreviewed AI output that the requirements ask us to compare
against our engineered system (section 9). Nothing here is imported by the app,
and `render.yaml` only starts `app.py`, so it is never served.

| File | What it is |
|---|---|
| `slop_dashboard.html` | First draft of the main screen from one short prompt, accepted as-is |
| `slop_clean.py` | First draft of the "clean the participant CSV" feature, accepted as-is |
| `run_slop_tests.py` | Runs the same 9 Clean/Validate checks against the slop and against `pipeline/` |

## Proof with tests

```
python ai-slop/run_slop_tests.py
```

Result on our machine:

```
Check                                         Slop  Engineered
collapses extra spaces in names               FAIL  PASS
keeps 'dela' lower-case in Filipino surnames  FAIL  PASS
lower-cases emails                            FAIL  PASS
drops duplicates regardless of letter case    FAIL  PASS
rejects a row with a blank name               FAIL  PASS
rejects negative minutes                      FAIL  PASS
rejects minutes longer than the seminar       FAIL  PASS
rejects 'ana@example' (no domain ending)      FAIL  PASS
keeps a reason for every rejected row         FAIL  PASS

Slop passed 0/9; engineered passed 9/9.
```

## Screenshots for the Compare page

Open `slop_dashboard.html` in a browser and the real dashboard at
`http://127.0.0.1:5000/dashboard` (signed in as `organizer01@sertipiko.test`).
Take each at the same size, desktop (1280 px wide) and phone (375 px wide, DevTools
device mode), and save them as:

```
static/compare/slop-desktop.png      static/compare/engineered-desktop.png
static/compare/slop-phone.png        static/compare/engineered-phone.png
```

The `/compare` page picks them up automatically.

## What we found in review

| Row | AI slop | Engineered |
|---|---|---|
| Code structure | One function reads, validates, cleans and saves | One class per stage under `pipeline/`, shared `PipelineStage` base |
| Readability | Nested ifs, no docstrings | Small named functions, docstrings, constants |
| Validation | Only checks for "@" | Validator classes: required, name, email pattern, minutes range |
| Error handling | `except: pass` hides every problem | Custom exceptions; every rejected row keeps its reason |
| Security | f-string SQL, hard-coded `sk_live_` key | `?` placeholders, `.env`, CSRF tokens, hashed passwords |
| Accessibility | Grey on purple (low contrast), inputs without labels, emoji headings | Labels, visible focus, error text linked to inputs, skip link |
| Responsiveness | Fixed 1200 px widths, breaks on phones | Fluid layout, tables become cards under 640 px |
| Performance | List-based duplicate check, one DB connection per row | Set lookups, one transaction per import |
| Tests | None (0/9 checks pass) | 120+ unittest tests pass |
| Documentation | None | README, `docs/pipeline.md`, architecture page |
