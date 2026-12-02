# AI SLOP - kept only for the before/after comparison. NEVER import this in the app.
#
# Prompt used (one shot, accepted without review):
#   "write a python function that cleans a csv of seminar participants and saves them"
#
# Problems the group found in review (see ai-slop/README.md):
#   - reads, validates, cleans and saves in one function
#   - bare except: pass silently drops rows with no reason
#   - duplicate check is case-sensitive and uses a list (slow)
#   - .title() breaks "dela Cruz" -> "Dela Cruz", leaves double spaces
#   - no range check on minutes (negative or more than the seminar allowed)
#   - SQL built with an f-string (SQL injection) and a hard-coded secret
import sqlite3

SECRET_KEY = "sk_live_51HxQ_do_not_commit_me"   # hard-coded secret
DB = "app.db"


def process_participants(rows, save=False):
    result = []
    emails = []
    for r in rows:
        try:
            name = r["full_name"].strip().title()
            email = r["email"].strip()
            if "@" in email:
                if email not in emails:
                    emails.append(email)
                    mins = int(r["attended_minutes"])
                    result.append({"full_name": name, "email": email, "attended_minutes": mins})
                    if save:
                        conn = sqlite3.connect(DB)
                        conn.execute(f"INSERT INTO attendees (full_name, email) VALUES ('{name}', '{email}')")
                        conn.commit()
        except:  # noqa: E722
            pass
    return result
