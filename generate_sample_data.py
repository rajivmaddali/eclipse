"""
Populate the `app` database with a bigger, more realistic PHI dataset:
- person       (200 rows)
- address      (200 rows, 1:1 with person)
- insurance_claims (300 rows) -- subscriber_ssn deliberately duplicates person.ssn,
                                  to prove masking is consistent across tables
- prescriptions (400 rows)

Run: python3 generate_sample_data.py
"""
import random

import mysql.connector
from faker import Faker

from config import load_config

fake = Faker()
Faker.seed(42)
random.seed(42)

N_PEOPLE = 200
N_CLAIMS = 300
N_PRESCRIPTIONS = 400

DIAGNOSIS_CODES = ["Z00.00", "E11.9", "I10", "J45.909", "M54.5", "F32.9", "K21.9", "R69"]
MEDICATIONS = [
    "Lisinopril", "Metformin", "Atorvastatin", "Levothyroxine", "Albuterol",
    "Amoxicillin", "Omeprazole", "Sertraline", "Gabapentin", "Losartan",
]


def build_person():
    first = fake.first_name()
    last = fake.last_name()
    return {
        "first_name": first,
        "last_name": last,
        "ssn": fake.unique.ssn(),
        "email": f"{first.lower()}.{last.lower()}{random.randint(1,999)}@example.com",
        "phone": fake.phone_number(),
        "dob": fake.date_of_birth(minimum_age=1, maximum_age=95).isoformat(),
        "mrn": f"MRN{random.randint(10000, 99999)}",
        "diagnosis_code": random.choice(DIAGNOSIS_CODES),
    }


def build_address():
    return {
        "street": fake.street_address(),
        "city": fake.city(),
        "state": fake.state_abbr(),
        "zip": fake.zipcode(),
    }


def main():
    cfg = load_config()
    conn = mysql.connector.connect(**{k: cfg["mysql"][k] for k in ("host", "port", "user", "password", "database")})
    cur = conn.cursor()

    print("Creating tables...")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS insurance_claims (
            id INT AUTO_INCREMENT PRIMARY KEY,
            person_id INT,
            subscriber_ssn VARCHAR(11),
            claim_number VARCHAR(12),
            provider_name VARCHAR(100),
            diagnosis_code VARCHAR(10),
            claim_amount DECIMAL(10,2),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (person_id) REFERENCES person(id)
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS prescriptions (
            id INT AUTO_INCREMENT PRIMARY KEY,
            person_id INT,
            medication_name VARCHAR(100),
            prescribing_doctor_name VARCHAR(100),
            dosage VARCHAR(50),
            refill_date DATE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (person_id) REFERENCES person(id)
        )
    """)
    conn.commit()

    print(f"Inserting {N_PEOPLE} person + address rows...")
    person_ids = []
    person_ssns = {}
    for _ in range(N_PEOPLE):
        p = build_person()
        cur.execute(
            "INSERT INTO person (first_name, last_name, ssn, email, phone, dob, mrn, diagnosis_code) "
            "VALUES (%(first_name)s, %(last_name)s, %(ssn)s, %(email)s, %(phone)s, %(dob)s, %(mrn)s, %(diagnosis_code)s)",
            p,
        )
        pid = cur.lastrowid
        person_ids.append(pid)
        person_ssns[pid] = p["ssn"]

        a = build_address()
        a["person_id"] = pid
        cur.execute(
            "INSERT INTO address (person_id, street, city, state, zip) "
            "VALUES (%(person_id)s, %(street)s, %(city)s, %(state)s, %(zip)s)",
            a,
        )
    conn.commit()

    print(f"Inserting {N_CLAIMS} insurance_claims rows (subscriber_ssn mirrors person.ssn)...")
    for _ in range(N_CLAIMS):
        pid = random.choice(person_ids)
        cur.execute(
            "INSERT INTO insurance_claims (person_id, subscriber_ssn, claim_number, provider_name, diagnosis_code, claim_amount) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (
                pid,
                person_ssns[pid],  # <-- same SSN value as in `person`, on purpose
                f"CLM{random.randint(100000, 999999)}",
                fake.company() + " Medical Group",
                random.choice(DIAGNOSIS_CODES),
                round(random.uniform(50, 5000), 2),
            ),
        )
    conn.commit()

    print(f"Inserting {N_PRESCRIPTIONS} prescriptions rows...")
    for _ in range(N_PRESCRIPTIONS):
        pid = random.choice(person_ids)
        cur.execute(
            "INSERT INTO prescriptions (person_id, medication_name, prescribing_doctor_name, dosage, refill_date) "
            "VALUES (%s, %s, %s, %s, %s)",
            (
                pid,
                random.choice(MEDICATIONS),
                "Dr. " + fake.name(),
                f"{random.choice([5,10,20,25,50,100])}mg",
                fake.date_between(start_date="-1y", end_date="+1y").isoformat(),
            ),
        )
    conn.commit()

    cur.close()
    conn.close()
    print("Done.")


if __name__ == "__main__":
    main()
