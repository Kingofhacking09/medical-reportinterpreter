import io
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from werkzeug.security import check_password_hash, generate_password_hash

from app import app
from database import DuplicateEmailError


class RoleWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.original_testing = app.config["TESTING"]
        self.original_upload_folder = app.config["UPLOAD_FOLDER"]
        self.temp_dir = tempfile.TemporaryDirectory()
        app.config["TESTING"] = True
        app.config["UPLOAD_FOLDER"] = self.temp_dir.name
        self.client = app.test_client()

    def tearDown(self):
        app.config["TESTING"] = self.original_testing
        app.config["UPLOAD_FOLDER"] = self.original_upload_folder
        self.temp_dir.cleanup()

    def set_session(self, **values):
        with self.client.session_transaction() as user_session:
            user_session.clear()
            user_session.update(values)

    def test_patients_cannot_self_register(self):
        response = self.client.get("/register")

        self.assertEqual(response.status_code, 404)


    def test_lab_upload_creates_patient_and_shows_one_time_claim_code(self):
        self.set_session(user_id=20, full_name="Lab staff", role="lab", hospital_id=3)
        with patch("app.database.get_patient_by_email", return_value=None), patch(
            "app.database.create_pending_patient", return_value=88
        ) as create_patient, patch(
            "app._process_report",
            return_value=(
                {"age": 42.0},
                {
                    "condition": "Demo category",
                    "predicted": True,
                    "recommendation": "Educational estimate only.",
                },
                "complete",
            ),
        ), patch("app.database.create_report") as create_report:
            response = self.client.post(
                "/lab",
                data={
                    "patient_email": "__new_patient__",
                    "new_patient_name": "New Patient",
                    "new_patient_email": "new@example.com",
                    "report": (io.BytesIO(b"%PDF-1.4 demo"), "lab-report.pdf"),
                },
                content_type="multipart/form-data",
            )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/lab?uploaded=1"))
        with self.client.session_transaction() as user_session:
            claim_info = user_session["new_patient_claim"]
        self.assertNotIn(claim_info["code"], response.location)
        claim_hash = create_patient.call_args.args[2]
        self.assertTrue(check_password_hash(claim_hash, claim_info["code"]))
        self.assertEqual(create_report.call_args.kwargs["patient_id"], 88)

        with patch(
            "app.database.get_patients",
            return_value=[
                {"id": 88, "full_name": "New Patient", "email": "new@example.com"}
            ],
        ), patch("app.database.get_lab_reports", return_value=[]):
            lab_page = self.client.get(response.location)
        self.assertIn(claim_info["code"].encode(), lab_page.data)
        with patch("app.database.get_patients", return_value=[]), patch(
            "app.database.get_lab_reports", return_value=[]
        ):
            refreshed_page = self.client.get("/lab")
        self.assertNotIn(claim_info["code"].encode(), refreshed_page.data)

    def test_lab_reports_duplicate_email_race_without_saving_report(self):
        self.set_session(user_id=20, full_name="Lab staff", role="lab", hospital_id=3)
        with patch("app.database.get_patient_by_email", return_value=None), patch(
            "app.database.create_pending_patient", side_effect=DuplicateEmailError
        ), patch("app.database.get_patients", return_value=[]), patch(
            "app.database.get_lab_reports", return_value=[]
        ), patch("app.database.create_report") as create_report:
            response = self.client.post(
                "/lab",
                data={
                    "patient_email": "__new_patient__",
                    "new_patient_name": "New Patient",
                    "new_patient_email": "new@example.com",
                    "report": (io.BytesIO(b"%PDF-1.4 demo"), "lab-report.pdf"),
                },
                content_type="multipart/form-data",
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"just registered", response.data)
        create_report.assert_not_called()

    def test_patient_can_claim_auto_created_account_and_set_password(self):
        claim_code = "one-time-claim-code"
        patient = {
            "id": 88,
            "password_hash": None,
            "claim_code_hash": generate_password_hash(claim_code),
            "claim_code_valid": True,
        }
        with patch(
            "app.database.get_patient_by_email", return_value=patient
        ), patch("app.database.claim_patient_account", return_value=True) as claim:
            response = self.client.post(
                "/claim-account",
                data={
                    "email": "new@example.com",
                    "claim_code": claim_code,
                    "password": "new-secure-pass",
                    "confirm_password": "new-secure-pass",
                },
            )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/login?claimed=1"))
        self.assertEqual(claim.call_args.args[:2], (88, patient["claim_code_hash"]))
        self.assertTrue(
            check_password_hash(claim.call_args.args[2], "new-secure-pass")
        )

    def test_expired_patient_claim_code_is_rejected(self):
        patient = {
            "id": 88,
            "password_hash": None,
            "claim_code_hash": generate_password_hash("old-claim-code"),
            "claim_code_valid": False,
        }
        with patch(
            "app.database.get_patient_by_email", return_value=patient
        ), patch("app.database.claim_patient_account") as claim:
            response = self.client.post(
                "/claim-account",
                data={
                    "email": "new@example.com",
                    "claim_code": "old-claim-code",
                    "password": "new-secure-pass",
                    "confirm_password": "new-secure-pass",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"invalid or expired", response.data)
        claim.assert_not_called()

    def test_unclaimed_patient_cannot_log_in_until_claimed(self):
        pending_patient = {
            "id": 88,
            "full_name": "New Patient",
            "email": "new@example.com",
            "password_hash": None,
            "role": "patient",
            "hospital_id": None,
        }
        with patch(
            "app.database.get_user_by_email", return_value=pending_patient
        ):
            response = self.client.post(
                "/login",
                data={"email": "new@example.com", "password": "any-password"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Invalid email or password", response.data)

    def test_login_redirects_each_role_to_its_own_dashboard(self):
        roles = {
            "patient": "/patient",
            "lab": "/lab",
            "doctor": "/doctor",
        }
        for role, dashboard in roles.items():
            with self.subTest(role=role):
                self.client.post("/logout")
                user = {
                    "id": 8,
                    "full_name": "Test User",
                    "email": f"{role}@example.com",
                    "password_hash": generate_password_hash("secure-pass-123"),
                    "role": role,
                    "hospital_id": 3 if role != "patient" else None,
                }
                with patch("app.database.get_user_by_email", return_value=user):
                    response = self.client.post(
                        "/login",
                        data={
                            "email": user["email"],
                            "password": "secure-pass-123",
                        },
                    )

                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.location.endswith(dashboard))
                with self.client.session_transaction() as user_session:
                    self.assertEqual(user_session["role"], role)

    def test_patient_cannot_open_another_role_dashboard(self):
        self.set_session(user_id=8, full_name="Patient", role="patient", hospital_id=None)

        response = self.client.get("/doctor")

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/patient"))

    def test_role_dashboards_render(self):
        dashboard_cases = (
            ("patient", "/patient", "get_patient_reports", (8,)),
            ("lab", "/lab", "get_lab_reports", (20,)),
            ("doctor", "/doctor", "get_doctor_reports", (3,)),
        )
        for role, path, query_name, query_args in dashboard_cases:
            with self.subTest(role=role):
                self.set_session(
                    user_id=query_args[0],
                    full_name="Test User",
                    role=role,
                    hospital_id=3 if role != "patient" else None,
                )
                with patch(
                    f"app.database.{query_name}", return_value=[]
                ) as query:
                    if role == "lab":
                        with patch("app.database.get_patients", return_value=[]):
                            response = self.client.get(path)
                    else:
                        response = self.client.get(path)

                self.assertEqual(response.status_code, 200)
                if role == "doctor":
                    query.assert_called_once_with(3)

    def test_lab_patient_dropdown_is_populated_from_patient_accounts(self):
        self.set_session(user_id=20, full_name="Lab staff", role="lab", hospital_id=3)
        patients = [
            {"id": 8, "full_name": "A Patient", "email": "a@example.com"},
            {"id": 9, "full_name": "B Patient", "email": "b@example.com"},
        ]
        with patch("app.database.get_patients", return_value=patients) as get_patients:
            with patch("app.database.get_lab_reports", return_value=[]):
                response = self.client.get("/lab")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"A Patient (a@example.com)", response.data)
        self.assertIn(b"B Patient (b@example.com)", response.data)
        get_patients.assert_called_once_with()

    def test_patient_dashboard_shows_verified_and_unverified_badges(self):
        self.set_session(user_id=8, full_name="Patient", role="patient", hospital_id=None)
        today = datetime.now()
        reports = [
            {
                "id": 1,
                "patient_id": 8,
                "original_filename": "verified.pdf",
                "created_at": today,
                "ml_condition": "Category A",
                "ml_status": "complete",
                "verification_status": "verified",
                "verified_by_name": "Doctor",
            },
            {
                "id": 2,
                "patient_id": 8,
                "original_filename": "pending.pdf",
                "created_at": today - timedelta(days=1),
                "ml_condition": "Category B",
                "ml_status": "insufficient",
                "verification_status": "unverified",
                "verified_by_name": None,
            },
        ]
        with patch("app.database.get_patient_reports", return_value=reports):
            response = self.client.get("/patient")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Verified", response.data)
        self.assertIn(b"Unverified", response.data)
        self.assertIn(b"View PDF", response.data)
        self.assertIn(b'target="_blank" rel="noopener noreferrer">View PDF', response.data)
        self.assertIn(b'<strong class="stat-value">2</strong>', response.data)
        self.assertIn(b'<strong class="stat-value">1</strong>', response.data)
        self.assertIn(b"Dashboard", response.data)

    def test_lab_and_doctor_dashboards_show_report_metrics(self):
        today = datetime.now()
        reports = [
            {
                "id": 1,
                "patient_id": 8,
                "patient_name": "A Patient",
                "patient_email": "a@example.com",
                "original_filename": "today.pdf",
                "created_at": today,
                "ml_condition": "Category A",
                "ml_status": "complete",
                "verification_status": "unverified",
                "verified_by_name": None,
            },
            {
                "id": 2,
                "patient_id": 9,
                "patient_name": "B Patient",
                "patient_email": "b@example.com",
                "original_filename": "yesterday.pdf",
                "created_at": today - timedelta(days=1),
                "ml_condition": "Category B",
                "ml_status": "complete",
                "verification_status": "verified",
                "verified_by_name": "Doctor",
            },
        ]
        dashboard_cases = (
            ("lab", "/lab", "get_lab_reports", (20,)),
            ("doctor", "/doctor", "get_doctor_reports", (3,)),
        )

        for role, path, query_name, query_args in dashboard_cases:
            with self.subTest(role=role):
                self.set_session(
                    user_id=query_args[0],
                    full_name="Staff user",
                    role=role,
                    hospital_id=3,
                )
                with patch(f"app.database.{query_name}", return_value=reports):
                    if role == "lab":
                        with patch("app.database.get_patients", return_value=[]):
                            response = self.client.get(path)
                    else:
                        response = self.client.get(path)

                self.assertEqual(response.status_code, 200)
                self.assertIn(b'<strong class="stat-value">2</strong>', response.data)
                self.assertIn(b'<strong class="stat-value">1</strong>', response.data)
                self.assertIn(b"Reports", response.data)
                self.assertIn(
                    b'target="_blank" rel="noopener noreferrer">View PDF',
                    response.data,
                )
                if role == "lab":
                    self.assertIn(b"Patients served", response.data)
                else:
                    self.assertIn(b"Awaiting review", response.data)

    def test_report_detail_shows_ml_result_review_state_and_extracted_values(self):
        self.set_session(user_id=12, full_name="Doctor", role="doctor", hospital_id=3)
        report = {
            "id": 11,
            "original_filename": "lab-report.pdf",
            "verification_status": "unverified",
            "verified_by_name": None,
            "ml_status": "complete",
            "ml_condition": "Demo category",
            "ml_recommendation": "Educational estimate only.",
            "created_at": "today",
            "extracted_parameters": {"hemoglobin": 13.2},
        }
        with patch("app.database.get_report_for_user", return_value=report):
            response = self.client.get("/reports/11")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Unverified", response.data)
        self.assertIn(b"Demo category", response.data)
        self.assertIn(b"13.2", response.data)
        self.assertIn(b"View original PDF", response.data)
        self.assertIn(
            b'target="_blank" rel="noopener noreferrer">View original PDF',
            response.data,
        )
        self.assertIn(b'href="/doctor"', response.data)

    def test_report_detail_back_link_matches_each_role_dashboard(self):
        report = {
            "id": 11,
            "original_filename": "lab-report.pdf",
            "verification_status": "unverified",
            "verified_by_name": None,
            "ml_status": "complete",
            "ml_condition": "Demo category",
            "ml_recommendation": "Educational estimate only.",
            "created_at": "today",
            "extracted_parameters": {},
        }
        dashboard_links = {
            "patient": b'href="/patient"',
            "lab": b'href="/lab"',
            "doctor": b'href="/doctor"',
        }

        with patch("app.database.get_report_for_user", return_value=report):
            for role, expected_link in dashboard_links.items():
                with self.subTest(role=role):
                    self.set_session(
                        user_id=12,
                        full_name="Demo user",
                        role=role,
                        hospital_id=3 if role != "patient" else None,
                    )
                    response = self.client.get("/reports/11")

                    self.assertEqual(response.status_code, 200)
                    self.assertIn(expected_link, response.data)

    def test_patient_report_lookup_is_scoped_to_the_signed_in_patient(self):
        self.set_session(user_id=8, full_name="Patient", role="patient", hospital_id=None)

        with patch("app.database.get_report_for_user", return_value=None) as lookup:
            response = self.client.get("/reports/11")

        self.assertEqual(response.status_code, 404)
        lookup.assert_called_once_with(
            report_id=11, user_id=8, role="patient", hospital_id=None
        )

    def test_patient_pdf_download_uses_the_same_ownership_check(self):
        self.set_session(user_id=8, full_name="Patient", role="patient", hospital_id=None)

        with patch("app.database.get_report_for_user", return_value=None) as lookup:
            response = self.client.get("/reports/11/pdf")

        self.assertEqual(response.status_code, 404)
        lookup.assert_called_once_with(
            report_id=11, user_id=8, role="patient", hospital_id=None
        )

    def test_doctor_verification_is_scoped_to_the_doctors_hospital(self):
        self.set_session(user_id=12, full_name="Doctor", role="doctor", hospital_id=3)

        with patch("app.database.verify_report", return_value=True) as verify:
            response = self.client.post("/doctor/reports/11/verify")

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/doctor?verified=1"))
        verify.assert_called_once_with(report_id=11, hospital_id=3, doctor_id=12)

    def test_lab_upload_persists_pdf_and_ml_result_for_patient(self):
        self.set_session(user_id=20, full_name="Lab staff", role="lab", hospital_id=3)
        with patch(
            "app.database.get_patient_by_email",
            return_value={
                "id": 8,
                "email": "patient@example.com",
                "password_hash": "existing-password-hash",
            },
        ), patch(
            "app._process_report",
            return_value=(
                {"age": 42.0},
                {
                    "condition": "Demo category",
                    "predicted": True,
                    "recommendation": "Educational estimate only.",
                },
                "complete",
            ),
        ), patch("app.database.create_report") as create_report:
            response = self.client.post(
                "/lab",
                data={
                    "patient_email": "patient@example.com",
                    "report": (io.BytesIO(b"%PDF-1.4 demo"), "lab-report.pdf"),
                },
                content_type="multipart/form-data",
            )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/lab?uploaded=1"))
        report_data = create_report.call_args.kwargs
        self.assertEqual(report_data["patient_id"], 8)
        self.assertEqual(report_data["hospital_id"], 3)
        self.assertEqual(report_data["uploaded_by_id"], 20)
        self.assertEqual(report_data["ml_status"], "complete")
        self.assertTrue((Path(self.temp_dir.name) / report_data["stored_filename"]).is_file())


if __name__ == "__main__":
    unittest.main()
