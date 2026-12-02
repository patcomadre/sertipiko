"""Load realistic, made-up sample data. Safe to run again.

    python -m scripts.seed            (only seeds an empty database)
    python -m scripts.seed --reset    (asks before wiping, then reseeds)
    python -m scripts.seed --reset --yes

Every name and email here is invented. All emails use reserved test domains
(.test, example.com, .invalid) so nobody real can ever receive a message.
"""
import argparse
import csv
import io
import random
import sys

from config import BASE_DIR, Config
from pipeline.run import run_pipeline
from services import certificate_service, database, repository
from services.email_service import SimulatedEmailSender

ORGANIZER_PASSWORD = "Organizer#2026"
PARTICIPANT_PASSWORD = "Participant#2026"
TODAY = "2026-12-02"
SAMPLE_CSV = BASE_DIR / "data" / "raw" / "participants_sample.csv"

FIRST_NAMES = [
    "Juan", "Maria", "Jose", "Ana", "Mark", "Kristine", "John Paul", "Angelica", "Carlo", "Patricia",
    "Miguel", "Jasmine", "Rafael", "Camille", "Paolo", "Nicole", "Gabriel", "Bea", "Joshua", "Andrea",
    "Christian", "Hannah", "Daniel", "Sofia", "Adrian", "Trisha", "Kevin", "Erika", "Bryan", "Faith",
    "Ramon", "Liza", "Noel", "Grace", "Jerome", "Aileen", "Vincent", "Ma. Cristina", "Rodel", "Joy",
]
LAST_NAMES = [
    "dela Cruz", "Santos", "Reyes", "Garcia", "Mendoza", "Torres", "Ramos", "Aquino", "Navarro",
    "Bautista", "Villanueva", "Castillo", "Fernandez", "de Guzman", "Soriano", "Manalo", "Pascual",
    "Domingo", "Salazar", "Rivera", "Gonzales", "Flores", "Cabrera", "Mercado", "Tolentino", "Ocampo",
    "Estrada", "Lopez", "Agustin", "Valdez",
]
ORGS = [
    "PSU Junior Philippine Computer Society", "PSU IT Student Council", "Google Developer Group PSU",
    "Pangasinan Young Engineers", "PSU Campus Ministry", "Urdaneta Youth Leaders Forum",
    "PSU Information Systems Society", "Women in Tech Pangasinan", "Lingayen Teachers Guild",
    "PSU College of Computing Faculty", "Dagupan Startup Circle", "PSU Accountancy Society",
    "Northern Luzon Data Science Club", "PSU Red Cross Youth", "Alaminos Tourism Office",
    "PSU Research and Extension Office", "San Carlos City Library", "PSU Mathematics Club",
    "Asingan Rural Health Unit", "PSU Alumni Association", "Pangasinan Cybersecurity Meetup",
    "PSU Debate Society", "Bayambang Agriculture Office", "PSU Guidance Office", "Binalonan Lions Club",
]
TOPICS = [
    ("Python for Data Cleaning", "Engr. Paolo Navarro", 240), ("Intro to Git and GitHub", "Ms. Liza Ramos", 180),
    ("Responsive Web Design Basics", "Mr. Kevin Torres", 180), ("Cybersecurity Awareness for Students", "Dr. Ana Reyes", 120),
    ("First Aid and Basic Life Support", "Nurse Grace Manalo", 300), ("Financial Literacy for Young Adults", "Mr. Ramon Santos", 120),
    ("Research Writing Workshop", "Dr. Jose Bautista", 360), ("Flask REST API Bootcamp", "Engr. Carlo Mendoza", 480),
    ("Effective Public Speaking", "Ms. Andrea Castillo", 150), ("Data Privacy Act Orientation", "Atty. Noel Fernandez", 90),
    ("UI/UX Fundamentals", "Ms. Camille Soriano", 240), ("Mental Health First Response", "Dr. Faith Domingo", 180),
    ("Intro to Machine Learning", "Dr. Miguel Salazar", 300), ("Sustainable Farming Practices", "Engr. Rodel Pascual", 240),
    ("Excel for Office Work", "Mr. Bryan Rivera", 180), ("Disaster Preparedness Seminar", "Mr. Jerome Gonzales", 120),
    ("Leadership and Teamwork", "Ms. Hannah Flores", 120), ("Cloud Computing Basics", "Engr. Vincent Cabrera", 240),
    ("Technical Writing for IT", "Ms. Aileen Mercado", 180), ("Entrepreneurship 101", "Mr. Adrian Tolentino", 150),
    ("Digital Marketing Essentials", "Ms. Trisha Ocampo", 180), ("Database Design with SQLite", "Engr. Joshua Estrada", 240),
    ("Career Fair Prep: Resume Clinic", "Ms. Joy Lopez", 90), ("Intro to Cybersecurity CTFs", "Mr. Daniel Agustin", 300),
    ("Ethics in Artificial Intelligence", "Dr. Sofia Valdez", 120),
]
VENUES = ["PSU Urdaneta AVR", "Zoom", "Google Meet", "PSU Lingayen Function Hall", "PSU Bayambang Library",
          "Microsoft Teams", "Dagupan City Convention Center"]
COLORS = ["#1f4e79", "#7a1f1f", "#1f5e3b", "#5b3a7a", "#8a5a00", "#234b6e", "#3d3d3d"]
FEES = {3: 150.0, 6: 250.0, 9: 100.0, 12: 300.0, 15: 200.0, 18: 500.0}


def wipe(conn) -> None:
    for table in ("rejected_rows", "pipeline_runs", "payments", "deliveries", "certificates",
                  "attendees", "certificate_templates", "seminars", "users"):
        conn.execute(f"DELETE FROM {table}")
    conn.execute("DELETE FROM sqlite_sequence")
    conn.commit()


def make_users(conn, rng: random.Random) -> tuple[list[int], list[dict]]:
    organizer_ids = []
    for i in range(1, 26):
        name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
        organizer_ids.append(repository.create_user(conn, {
            "full_name": name, "email": f"organizer{i:02d}@sertipiko.test", "password": ORGANIZER_PASSWORD,
            "role": "organizer", "organization": ORGS[i - 1],
        }))
    participants = []
    for i in range(1, 41):
        name = f"{FIRST_NAMES[(i - 1) % len(FIRST_NAMES)]} {LAST_NAMES[(i * 7) % len(LAST_NAMES)]}"
        email = f"participant{i:02d}@sertipiko.test"
        org = rng.choice(["PSU Urdaneta", "PSU Lingayen", "PSU Bayambang", "PSU Alaminos", "PSU San Carlos"])
        repository.create_user(conn, {"full_name": name, "email": email, "password": PARTICIPANT_PASSWORD,
                                      "role": "participant", "organization": org})
        participants.append({"full_name": name, "email": email, "affiliation": org})
    return organizer_ids, participants


def attendance_csv(rng: random.Random, duration: int, participants: list[dict], seminar_no: int) -> str:
    """Build one seminar's attendance sheet, including a few realistic mistakes."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Full Name", "Email", "Attended Minutes", "Affiliation"])
    chosen = rng.sample(participants, 8)
    for person in chosen:
        minutes = duration if rng.random() < 0.75 else rng.randint(duration // 3, duration)
        writer.writerow([person["full_name"], person["email"], minutes, person["affiliation"]])
    for j in range(rng.randint(6, 9)):  # walk-ins without an account
        first, last = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
        handle = f"{first.split()[0].lower().rstrip('.')}.{last.replace(' ', '').lower()}{seminar_no}{j}"
        domain = "mail.invalid" if j == 0 and seminar_no % 2 == 0 else "example.com"
        minutes = duration if rng.random() < 0.7 else rng.randint(0, duration)
        writer.writerow([f"  {first} {last.upper()} ", f"{handle}@{domain}", minutes, "Walk-in"])
    # mistakes the pipeline must reject
    writer.writerow(["", f"noname{seminar_no}@example.com", duration, ""])
    writer.writerow([chosen[0]["full_name"], chosen[0]["email"].upper(), duration, "duplicate row"])
    if seminar_no % 3 == 0:
        writer.writerow(["Pedro Penduko", "pedro.penduko@example", -30, ""])
    return buffer.getvalue()


def seed(conn, base_url: str = "http://127.0.0.1:5000", verbose: bool = False) -> dict:
    rng = random.Random(2026)
    organizer_ids, participants = make_users(conn, rng)
    sender = SimulatedEmailSender(outbox_dir=None)

    for i, (title, speaker, duration) in enumerate(TOPICS, start=1):
        month, day = (9 + (i - 1) // 8, 1 + ((i * 3) % 27)) if i <= 20 else (12, 5 + i - 20)
        seminar_id = repository.create_seminar(conn, organizer_ids[i - 1], {
            "title": title, "speaker": speaker, "venue": VENUES[i % len(VENUES)],
            "event_date": f"2026-{month:02d}-{day:02d}", "duration_minutes": duration,
            "min_attendance_pct": 80 if i % 4 else 75, "fee": FEES.get(i, 0),
        })
        repository.save_template(conn, seminar_id, {
            "heading": "Certificate of Completion" if i % 2 else "Certificate of Participation",
            "body": ("This certifies that {name} attended {seminar}, held on {date} at {venue}, "
                     "and completed {hours} of the program." if i % 2 else
                     "This is awarded to {name} for actively participating in {seminar} with {speaker} "
                     "on {date}."),
            "signatory_name": repository.get_user(conn, organizer_ids[i - 1]).full_name,
            "signatory_title": "Seminar Coordinator", "accent_color": COLORS[i % len(COLORS)],
        })

        event_date = f"2026-{month:02d}-{day:02d}"
        if event_date >= TODAY:
            # Upcoming: participants registered online, attendance not yet recorded.
            for person in rng.sample(participants, 6):
                repository.add_attendee(conn, seminar_id, {**person, "attended_minutes": "0"}, "online")
            continue

        if i == 1:
            run = run_pipeline(conn, seminar_id, path=SAMPLE_CSV, source_name=SAMPLE_CSV.name,
                               triggered_by="seed", render_pdfs=False, base_url=base_url)
        else:
            run = run_pipeline(conn, seminar_id, text=attendance_csv(rng, duration, participants, i),
                               source_name=f"attendance_seminar_{i:02d}.csv", triggered_by="seed",
                               render_pdfs=False, base_url=base_url)
        if verbose:
            print(f"  seminar {seminar_id:>2}: {run['records_out']:>2} stored, {run['rejected']} rejected")

        if FEES.get(i):  # paid seminar: most attendees paid at the venue
            for attendee in repository.list_attendees(conn, seminar_id):
                if rng.random() < 0.85:
                    external_id = f"CASH-{attendee['id']:05d}"
                    repository.create_payment(conn, attendee["id"], FEES[i], "cash", external_id)
                    repository.mark_payment(conn, external_id, "paid", "CASH", f"OR-2026-{attendee['id']:05d}")

        certs = repository.undelivered(conn, seminar_id)
        certificate_service.deliver(conn, certs, sender, base_url, Config.CERT_OUTPUT_DIR, attach=False)

    return {table: database.count_rows(conn, table) for table in (
        "users", "seminars", "certificate_templates", "attendees", "certificates",
        "deliveries", "payments", "pipeline_runs", "rejected_rows")}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Seed Sertipiko with sample data.")
    parser.add_argument("--reset", action="store_true", help="delete all data first")
    parser.add_argument("--yes", action="store_true", help="do not ask before --reset")
    parser.add_argument("--db", default=Config.DATABASE)
    args = parser.parse_args(argv)

    conn = database.connect(args.db)
    database.init_db(conn)
    try:
        if database.count_rows(conn, "users") > 0:
            if not args.reset:
                print("Database already has data. Use --reset to wipe and reseed.")
                return 0
            if not args.yes:
                answer = input(f"This deletes ALL data in {args.db}. Type YES to continue: ")
                if answer.strip() != "YES":
                    print("Cancelled.")
                    return 1
            wipe(conn)
        counts = seed(conn, base_url=Config.APP_BASE_URL or "http://127.0.0.1:5000", verbose=True)
    finally:
        conn.close()
    print("\nSeeded:")
    for table, count in counts.items():
        print(f"  {table:<22}{count:>5}")
    print(f"\nTest logins: organizer01@sertipiko.test / {ORGANIZER_PASSWORD}")
    print(f"             participant01@sertipiko.test / {PARTICIPANT_PASSWORD}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
