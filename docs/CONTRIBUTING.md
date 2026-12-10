# Paano mag-commit sa Sertipiko (gabay ng grupo)

Ayon sa rubric, **15 points bawat member** ang GitHub contribution: kailangang may commits mula sa **sariling** GitHub account, sa **sariling feature branch**, na pinagsasama sa `main` sa pamamagitan ng **pull request** na nire-review ng ibang member. Kapag ginawa ito ng ibang tao para sa iyo, sa kanya mapupunta ang credit, hindi sa iyo.

| Member | GitHub | Bahagi sa system |
|---|---|---|
| John Patrick Comadre | `patcomadre` | Project lead: pipeline, deployment (Render, PostgreSQL), tests |
| Rizalyn Cantong | `rizalyncantong5-cloud` | Backend: REST API, database, email (Brevo), payments (HitPay) |
| Maricar Vinluan | `maricarvinluan` | Frontend: pages at design, certificate PDF, architecture page, AI slop comparison |
| Jasmine Joy Prado | `jasminejoyprado` | Reports at file output: attendee CSV export, tests nito |

---

## Isang beses lang (setup)

1. **Tanggapin ang invite.** Buksan ang email galing sa GitHub (o ang https://github.com/patcomadre/sertipiko/invitations) at i-click ang **Accept invitation**.
2. **I-install ang Git at Python 3.12+**, kung wala pa.
3. **Sabihin sa Git kung sino ka.** Dapat ito ang email na naka-verify sa GitHub account mo, kung hindi ay hindi mabibilang ang commits mo:
   ```powershell
   git config --global user.name "Pangalan Mo"
   git config --global user.email "email-mo-sa-github@example.com"
   ```
4. **I-clone ang repo at patakbuhin:**
   ```powershell
   git clone https://github.com/patcomadre/sertipiko.git
   cd sertipiko
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   python -m unittest discover -s tests -v
   python app.py
   ```
   Buksan ang http://127.0.0.1:5000. Kung ayaw ng port 5000: `$env:PORT="5050"; python app.py`

---

## Bawat pagbabago (ulitin ito)

1. **Kunin ang pinakabagong code:**
   ```powershell
   git checkout main
   git pull
   ```
2. **Gumawa ng sariling branch.** Isang branch bawat gawain, halimbawa:
   ```powershell
   git checkout -b feat/seminar-stats-endpoint
   ```
3. **Gawin ang pagbabago**, tapos patakbuhin ang tests. Dapat pumasa lahat:
   ```powershell
   python -m unittest discover -s tests -v
   ```
4. **I-commit** na may malinaw na mensahe (`feat:`, `fix:`, `test:`, `docs:`, `style:`):
   ```powershell
   git add .
   git commit -m "feat: add attendance stats endpoint for a seminar"
   ```
5. **I-push ang branch:**
   ```powershell
   git push -u origin feat/seminar-stats-endpoint
   ```
6. **Gumawa ng pull request** sa GitHub: lalabas ang dilaw na **Compare & pull request** button. Isulat kung ano ang binago, at piliin ang isang groupmate bilang **Reviewer**.
7. **Ang reviewer** ang magbabasa at magki-click ng **Approve**, tapos **Merge pull request**.

Mas mabuti ang maraming maliliit na commit sa iba't ibang araw kaysa isang malaking commit sa huling araw. Tinitingnan ng panel ang Insights → Contributors.

---

## Mungkahing gawain bawat member

Totoong pagbabago ang bawat isa: nagdadagdag o nagpapaganda ng system, at kayang ipaliwanag ng gumawa sa Q&A.

**Rizalyn (backend)**
- `feat:` bagong endpoint na `GET /api/seminars/<id>/stats`: bilang ng attendees, certificates, average attendance %, at bilang ng bayad. Idagdag sa `web/api.py` at sa endpoint table ng README.
- `test:` tests para sa endpoint na iyan sa `tests/test_api.py` (status codes, JSON, 403 para sa hindi may-ari).
- `feat:` sa delivery log, ipakita kung ilang beses na sinubukang ipadala ang bawat certificate.

**Maricar (frontend)**
- `feat:` search box sa **Seminars** page (filter ayon sa title o organizer).
- `style:` empty states at loading text sa participant dashboard.
- `docs:` idagdag sa README ang screenshots ng sandbox payment (Pay button, HitPay checkout, paid record).

**Jasmine (reports at file output)**
- `feat:` CSV export ng attendee list ng isang seminar (`/seminars/<id>/attendees.csv`, `services/attendee_export.py`).
- `test:` tests nito sa `tests/test_attendee_export.py`.

**John Patrick (lead)**
- `docs:` slides at ang hatian ng presentation.
- Review at merge ng pull requests ng iba.
