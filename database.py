import json
import re
from contextlib import closing

import mysql.connector
from flask import current_app
from mysql.connector import IntegrityError
from werkzeug.security import generate_password_hash


class DuplicateEmailError(Exception):
    """Raised when an email address is already associated with an account."""


def _connection(include_database=True):
    config = current_app.config
    password = config.get("MYSQL_PASSWORD")
    if password is None:
        raise RuntimeError("Set the MYSQL_PASSWORD environment variable.")

    connection_options = {
        "host": config["MYSQL_HOST"],
        "port": config["MYSQL_PORT"],
        "user": config["MYSQL_USER"],
        "password": password,
    }
    if include_database:
        connection_options["database"] = config["MYSQL_DATABASE"]
    return mysql.connector.connect(**connection_options)


def initialize_database():
    database_name = current_app.config["MYSQL_DATABASE"]
    if not re.fullmatch(r"[A-Za-z0-9_]+", database_name):
        raise ValueError("MYSQL_DATABASE must contain only letters, numbers, and underscores.")

    with closing(_connection(include_database=False)) as connection:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{database_name}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
        connection.commit()

    with closing(_connection()) as connection:
        with closing(connection.cursor(dictionary=True)) as cursor:
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS hospitals (
                    id INT UNSIGNED NOT NULL AUTO_INCREMENT,
                    name VARCHAR(150) NOT NULL,
                    PRIMARY KEY (id),
                    UNIQUE KEY uq_hospitals_name (name)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
                    full_name VARCHAR(255) NOT NULL,
                    email VARCHAR(320) NOT NULL,
                    password_hash VARCHAR(255) NULL,
                    claim_code_hash VARCHAR(255) NULL,
                    claim_code_expires_at DATETIME NULL,
                    user_role VARCHAR(16) NOT NULL,
                    hospital_id INT UNSIGNED NULL,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (id),
                    UNIQUE KEY uq_users_email (email),
                    CONSTRAINT fk_users_hospital
                        FOREIGN KEY (hospital_id) REFERENCES hospitals (id)
                        ON DELETE SET NULL
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                """
            )
            cursor.execute(
                "ALTER TABLE users MODIFY COLUMN password_hash VARCHAR(255) NULL"
            )
            cursor.execute("SHOW COLUMNS FROM users LIKE 'claim_code_hash'")
            if cursor.fetchone() is None:
                cursor.execute(
                    "ALTER TABLE users ADD COLUMN claim_code_hash VARCHAR(255) NULL"
                )
            cursor.execute("SHOW COLUMNS FROM users LIKE 'claim_code_expires_at'")
            if cursor.fetchone() is None:
                cursor.execute(
                    "ALTER TABLE users ADD COLUMN claim_code_expires_at DATETIME NULL"
                )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS reports (
                    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
                    patient_id BIGINT UNSIGNED NOT NULL,
                    hospital_id INT UNSIGNED NOT NULL,
                    uploaded_by_id BIGINT UNSIGNED NOT NULL,
                    stored_filename VARCHAR(80) NOT NULL,
                    original_filename VARCHAR(255) NOT NULL,
                    ml_status VARCHAR(16) NOT NULL,
                    ml_condition VARCHAR(255) NOT NULL,
                    ml_recommendation TEXT NOT NULL,
                    extracted_parameters JSON NOT NULL,
                    verification_status VARCHAR(16) NOT NULL DEFAULT 'unverified',
                    verified_by_id BIGINT UNSIGNED NULL,
                    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    verified_at TIMESTAMP NULL,
                    PRIMARY KEY (id),
                    KEY ix_reports_patient_created (patient_id, created_at),
                    KEY ix_reports_hospital_created (hospital_id, created_at),
                    KEY ix_reports_lab_created (uploaded_by_id, created_at),
                    CONSTRAINT fk_reports_patient
                        FOREIGN KEY (patient_id) REFERENCES users (id),
                    CONSTRAINT fk_reports_hospital
                        FOREIGN KEY (hospital_id) REFERENCES hospitals (id),
                    CONSTRAINT fk_reports_uploader
                        FOREIGN KEY (uploaded_by_id) REFERENCES users (id),
                    CONSTRAINT fk_reports_verifier
                        FOREIGN KEY (verified_by_id) REFERENCES users (id)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                """
            )
            _seed_staff_accounts(cursor)
        connection.commit()


def _seed_staff_accounts(cursor):
    try:
        staff_accounts = json.loads(current_app.config["DEMO_STAFF_ACCOUNTS"])
    except json.JSONDecodeError as exc:
        raise ValueError("DEMO_STAFF_ACCOUNTS must be a JSON array.") from exc
    if not isinstance(staff_accounts, list):
        raise ValueError("DEMO_STAFF_ACCOUNTS must be a JSON array.")

    hospital_name = current_app.config["DEMO_HOSPITAL_NAME"].strip()
    if not hospital_name:
        raise ValueError("DEMO_HOSPITAL_NAME cannot be empty.")

    cursor.execute(
        "INSERT INTO hospitals (name) VALUES (%s) "
        "ON DUPLICATE KEY UPDATE name = VALUES(name)",
        (hospital_name,),
    )
    cursor.execute("SELECT id FROM hospitals WHERE name = %s", (hospital_name,))
    hospital_id = cursor.fetchone()["id"]

    for account in staff_accounts:
        if not isinstance(account, dict):
            raise ValueError("Each demo staff account must be a JSON object.")
        role = account.get("role")
        full_name = account.get("full_name")
        email = account.get("email")
        password = account.get("password", "")
        if (
            not isinstance(role, str)
            or role.strip().lower() not in {"lab", "doctor"}
        ):
            raise ValueError("Demo staff account roles must be 'lab' or 'doctor'.")
        if not isinstance(full_name, str) or not isinstance(email, str):
            raise ValueError("Each demo staff account needs a name and email.")
        if not isinstance(password, str) or len(password) < 8:
            raise ValueError(
                "Each demo staff account needs a name, email, and password of at least 8 characters."
            )
        role = role.strip().lower()
        full_name = full_name.strip()
        email = email.strip().lower()
        if not full_name or not email:
            raise ValueError("Each demo staff account needs a name and email.")

        cursor.execute("SELECT user_role FROM users WHERE email = %s", (email,))
        existing = cursor.fetchone()
        if existing and existing["user_role"] == "patient":
            raise ValueError("A demo staff email is already registered as a patient.")

        cursor.execute(
            """
            INSERT INTO users (full_name, email, password_hash, user_role, hospital_id)
            VALUES (%s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
                full_name = VALUES(full_name),
                password_hash = VALUES(password_hash),
                user_role = VALUES(user_role),
                hospital_id = VALUES(hospital_id)
            """,
            (
                full_name,
                email,
                generate_password_hash(password),
                role,
                hospital_id,
            ),
        )


def get_user_by_email(email):
    with closing(_connection()) as connection:
        with closing(connection.cursor(dictionary=True)) as cursor:
            cursor.execute(
                """
                SELECT id, full_name, email, password_hash,
                       user_role AS role, hospital_id
                FROM users
                WHERE email = %s
                """,
                (email,),
            )
            return cursor.fetchone()


def get_patient_by_email(email):
    with closing(_connection()) as connection:
        with closing(connection.cursor(dictionary=True)) as cursor:
            cursor.execute(
                """
                SELECT id, full_name, email, password_hash, claim_code_hash,
                       claim_code_expires_at,
                       claim_code_expires_at > UTC_TIMESTAMP() AS claim_code_valid
                FROM users
                WHERE email = %s AND user_role = 'patient'
                """,
                (email,),
            )
            return cursor.fetchone()


def create_pending_patient(full_name, email, claim_code_hash):
    with closing(_connection()) as connection:
        with closing(connection.cursor()) as cursor:
            try:
                cursor.execute(
                    """
                    INSERT INTO users (
                        full_name, email, password_hash, user_role,
                        claim_code_hash, claim_code_expires_at
                    )
                    VALUES (
                        %s, %s, NULL, 'patient', %s,
                        DATE_ADD(UTC_TIMESTAMP(), INTERVAL 7 DAY)
                    )
                    """,
                    (full_name, email, claim_code_hash),
                )
                connection.commit()
                return cursor.lastrowid
            except IntegrityError as exc:
                if exc.errno == 1062:
                    raise DuplicateEmailError from exc
                raise


def refresh_patient_claim_code(patient_id, claim_code_hash):
    with closing(_connection()) as connection:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                """
                UPDATE users
                SET claim_code_hash = %s,
                    claim_code_expires_at = DATE_ADD(UTC_TIMESTAMP(), INTERVAL 7 DAY)
                WHERE id = %s AND user_role = 'patient' AND password_hash IS NULL
                """,
                (claim_code_hash, patient_id),
            )
            connection.commit()
            return cursor.rowcount == 1


def claim_patient_account(patient_id, claim_code_hash, password_hash):
    with closing(_connection()) as connection:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                """
                UPDATE users
                SET password_hash = %s,
                    claim_code_hash = NULL,
                    claim_code_expires_at = NULL
                WHERE id = %s AND user_role = 'patient'
                    AND password_hash IS NULL
                    AND claim_code_hash = %s
                    AND claim_code_expires_at > UTC_TIMESTAMP()
                """,
                (password_hash, patient_id, claim_code_hash),
            )
            connection.commit()
            return cursor.rowcount == 1


def get_patients():
    with closing(_connection()) as connection:
        with closing(connection.cursor(dictionary=True)) as cursor:
            cursor.execute(
                """
                SELECT id, full_name, email
                FROM users
                WHERE user_role = 'patient'
                ORDER BY full_name, email
                """
            )
            return cursor.fetchall()


def create_report(
    patient_id,
    hospital_id,
    uploaded_by_id,
    stored_filename,
    original_filename,
    ml_status,
    ml_condition,
    ml_recommendation,
    extracted_parameters,
):
    with closing(_connection()) as connection:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                """
                INSERT INTO reports (
                    patient_id, hospital_id, uploaded_by_id, stored_filename,
                    original_filename, ml_status, ml_condition,
                    ml_recommendation, extracted_parameters
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    patient_id,
                    hospital_id,
                    uploaded_by_id,
                    stored_filename,
                    original_filename,
                    ml_status,
                    ml_condition,
                    ml_recommendation,
                    json.dumps(extracted_parameters),
                ),
            )
            connection.commit()
            return cursor.lastrowid


def _decode_report(report):
    if report and isinstance(report["extracted_parameters"], str):
        report["extracted_parameters"] = json.loads(report["extracted_parameters"])
    return report


def _fetch_reports(query, params):
    with closing(_connection()) as connection:
        with closing(connection.cursor(dictionary=True)) as cursor:
            cursor.execute(query, params)
            return [_decode_report(report) for report in cursor.fetchall()]


def get_patient_reports(patient_id):
    return _fetch_reports(
        """
        SELECT r.*, verifier.full_name AS verified_by_name
        FROM reports AS r
        LEFT JOIN users AS verifier ON verifier.id = r.verified_by_id
        WHERE r.patient_id = %s
        ORDER BY r.created_at DESC
        """,
        (patient_id,),
    )


def get_lab_reports(lab_user_id):
    return _fetch_reports(
        """
        SELECT r.*, patient.full_name AS patient_name,
               patient.email AS patient_email,
               verifier.full_name AS verified_by_name
        FROM reports AS r
        JOIN users AS patient ON patient.id = r.patient_id
        LEFT JOIN users AS verifier ON verifier.id = r.verified_by_id
        WHERE r.uploaded_by_id = %s
        ORDER BY r.created_at DESC
        """,
        (lab_user_id,),
    )


def get_doctor_reports(hospital_id):
    return _fetch_reports(
        """
        SELECT r.*, patient.full_name AS patient_name,
               patient.email AS patient_email,
               verifier.full_name AS verified_by_name
        FROM reports AS r
        JOIN users AS patient ON patient.id = r.patient_id
        LEFT JOIN users AS verifier ON verifier.id = r.verified_by_id
        WHERE r.hospital_id = %s
        ORDER BY r.created_at DESC
        """,
        (hospital_id,),
    )


def get_report_for_user(report_id, user_id, role, hospital_id):
    with closing(_connection()) as connection:
        with closing(connection.cursor(dictionary=True)) as cursor:
            cursor.execute(
                """
                SELECT r.*, patient.full_name AS patient_name,
                       patient.email AS patient_email,
                       verifier.full_name AS verified_by_name
                FROM reports AS r
                JOIN users AS patient ON patient.id = r.patient_id
                LEFT JOIN users AS verifier ON verifier.id = r.verified_by_id
                WHERE r.id = %s AND (
                    (%s = 'patient' AND r.patient_id = %s)
                    OR (%s = 'doctor' AND r.hospital_id = %s)
                    OR (%s = 'lab' AND r.uploaded_by_id = %s)
                )
                """,
                (
                    report_id,
                    role,
                    user_id,
                    role,
                    hospital_id,
                    role,
                    user_id,
                ),
            )
            return _decode_report(cursor.fetchone())


def verify_report(report_id, hospital_id, doctor_id):
    with closing(_connection()) as connection:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                """
                UPDATE reports
                SET verification_status = 'verified',
                    verified_by_id = %s,
                    verified_at = UTC_TIMESTAMP()
                WHERE id = %s AND hospital_id = %s
                """,
                (doctor_id, report_id, hospital_id),
            )
            connection.commit()
            return cursor.rowcount == 1
