import os
import re
import secrets
import uuid
from datetime import date
from functools import wraps
from pathlib import Path

from flask import (
    Flask,
    abort,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from dotenv import load_dotenv
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

import database
from disease_prediction import predict_condition
from pdf_extractor import extract_available_parameters_from_text, extract_report_text

load_dotenv(Path(__file__).resolve().parent / ".env")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config["MYSQL_HOST"] = os.environ.get("MYSQL_HOST", "127.0.0.1")
app.config["MYSQL_PORT"] = int(os.environ.get("MYSQL_PORT", "3306"))
app.config["MYSQL_USER"] = os.environ.get("MYSQL_USER", "root")
app.config["MYSQL_PASSWORD"] = os.environ.get("MYSQL_PASSWORD")
app.config["MYSQL_DATABASE"] = os.environ.get(
    "MYSQL_DATABASE", "medical_report_interpretor"
)
app.config["DEMO_HOSPITAL_NAME"] = os.environ.get(
    "DEMO_HOSPITAL_NAME", "Demo Hospital"
)
app.config["DEMO_STAFF_ACCOUNTS"] = os.environ.get("DEMO_STAFF_ACCOUNTS", "[]")
app.config["UPLOAD_FOLDER"] = str(Path(app.instance_path) / "report_files")
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
ALLOWED_EXTENSIONS = {"pdf"}
ROLE_DASHBOARDS = {
    "patient": "patient_dashboard",
    "lab": "lab_dashboard",
    "doctor": "doctor_dashboard",
}


def _dashboard_metrics(reports):
    today = date.today()
    return {
        "total_reports": len(reports),
        "today_reports": sum(report["created_at"].date() == today for report in reports),
        "verified_reports": sum(
            report["verification_status"] == "verified" for report in reports
        ),
        "pending_reports": sum(
            report["verification_status"] != "verified" for report in reports
        ),
        "unique_patients": len({report["patient_id"] for report in reports}),
    }


Path(app.instance_path).mkdir(parents=True, exist_ok=True)
Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)


@app.before_request
def initialize_database():
    if app.config["TESTING"] or app.extensions.get("mysql_initialized"):
        return
    database.initialize_database()
    app.extensions["mysql_initialized"] = True


def login_required(*roles):
    """Require an authenticated user and, optionally, one of the listed roles."""
    def decorate(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            role = session.get("role")
            if not session.get("user_id") or role not in ROLE_DASHBOARDS:
                return redirect(url_for("login"))
            if roles and role not in roles:
                return redirect(url_for(ROLE_DASHBOARDS[role]))
            return view(*args, **kwargs)

        return wrapped_view

    return decorate


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def _issue_patient_claim_code(patient):
    claim_code = secrets.token_urlsafe(12)
    if not database.refresh_patient_claim_code(
        patient["id"], generate_password_hash(claim_code)
    ):
        return None
    return {"email": patient["email"], "code": claim_code}


def _process_report(file_path):
    try:
        report_text = extract_report_text(file_path)
        parameters = extract_available_parameters_from_text(report_text)
        prediction = predict_condition(parameters)
        status = "complete" if prediction["predicted"] else "insufficient"
    except ValueError as exc:
        parameters = {}
        prediction = {
            "condition": "Not available",
            "predicted": False,
            "recommendation": str(exc),
        }
        status = "error"
    except Exception:
        app.logger.exception("Unexpected error while processing uploaded report")
        parameters = {}
        prediction = {
            "condition": "Not available",
            "predicted": False,
            "recommendation": "The report could not be processed.",
        }
        status = "error"

    return parameters, prediction, status


@app.route("/")
def index():
    role = session.get("role")
    if role in ROLE_DASHBOARDS:
        return redirect(url_for(ROLE_DASHBOARDS[role]))
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("role") in ROLE_DASHBOARDS:
        return redirect(url_for(ROLE_DASHBOARDS[session["role"]]))

    error = None
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = database.get_user_by_email(email) if email else None

        if (
            user is None
            or not user["password_hash"]
            or not check_password_hash(user["password_hash"], password)
        ):
            error = "Invalid email or password."
        else:
            session.clear()
            session["user_id"] = user["id"]
            session["full_name"] = user["full_name"]
            session["role"] = user["role"]
            session["hospital_id"] = user["hospital_id"]
            return redirect(url_for(ROLE_DASHBOARDS[user["role"]]))

    return render_template(
        "login.html",
        error=error,
        claimed=request.args.get("claimed") == "1",
    )


@app.route("/claim-account", methods=["GET", "POST"])
def claim_account():
    if session.get("role") in ROLE_DASHBOARDS:
        return redirect(url_for(ROLE_DASHBOARDS[session["role"]]))

    error = None
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        claim_code = request.form.get("claim_code", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not email or not claim_code or not password:
            error = "Please complete all fields."
        elif not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            error = "Please enter a valid email address."
        elif len(password) < 8:
            error = "Password must be at least 8 characters."
        elif password != confirm_password:
            error = "Passwords do not match."
        else:
            patient = database.get_patient_by_email(email)
            valid_claim = (
                patient is not None
                and not patient["password_hash"]
                and patient["claim_code_hash"]
                and patient["claim_code_valid"]
                and check_password_hash(patient["claim_code_hash"], claim_code)
            )
            if not valid_claim:
                error = "The email or claim code is invalid or expired."
            elif not database.claim_patient_account(
                patient["id"],
                patient["claim_code_hash"],
                generate_password_hash(password),
            ):
                error = "The email or claim code is invalid or expired."
            else:
                return redirect(url_for("login", claimed="1"))

    return render_template("claim_account.html", error=error)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/patient")
@login_required("patient")
def patient_dashboard():
    reports = database.get_patient_reports(session["user_id"])
    return render_template(
        "patient_dashboard.html",
        reports=reports,
        metrics=_dashboard_metrics(reports),
    )


@app.route("/lab", methods=["GET", "POST"])
@login_required("lab")
def lab_dashboard():
    error = None
    uploaded = request.args.get("uploaded") == "1"
    claim_info = session.pop("new_patient_claim", None) if request.method == "GET" else None

    if request.method == "POST":
        patient_selection = request.form.get("patient_email", "").strip().lower()
        uploaded_file = request.files.get("report")

        if not uploaded_file or not uploaded_file.filename:
            error = "Please choose a PDF report."
        elif not allowed_file(uploaded_file.filename):
            error = "Only PDF files are supported."
        else:
            patient = None
            if patient_selection == "__new_patient__":
                full_name = request.form.get("new_patient_name", "").strip()
                patient_email = request.form.get("new_patient_email", "").strip().lower()
                if not full_name or not patient_email:
                    error = "Enter the new patient's name and email."
                elif not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", patient_email):
                    error = "Enter a valid email address for the new patient."
                else:
                    patient = database.get_patient_by_email(patient_email)
                    if patient and patient["password_hash"]:
                        error = "That patient already has an account. Select them from the list."
                    elif patient:
                        claim_info = _issue_patient_claim_code(patient)
                        if claim_info is None:
                            error = "The patient account changed. Refresh the page and try again."
                    else:
                        claim_code = secrets.token_urlsafe(12)
                        try:
                            patient_id = database.create_pending_patient(
                                full_name,
                                patient_email,
                                generate_password_hash(claim_code),
                            )
                        except database.DuplicateEmailError:
                            error = "That email was just registered. Refresh the page and select the patient."
                        else:
                            patient = {
                                "id": patient_id,
                                "full_name": full_name,
                                "email": patient_email,
                                "password_hash": None,
                            }
                            claim_info = {
                                "email": patient_email,
                                "code": claim_code,
                            }
            elif patient_selection:
                patient = database.get_patient_by_email(patient_selection)
                if not patient:
                    error = "Select a patient account from the list."
                elif not patient["password_hash"]:
                    claim_info = _issue_patient_claim_code(patient)
                    if claim_info is None:
                        error = "The patient account changed. Refresh the page and try again."
            else:
                error = "Select a registered patient or create a new patient account."

            if not error and patient:
                stored_filename = f"{uuid.uuid4().hex}.pdf"
                file_path = Path(app.config["UPLOAD_FOLDER"]) / stored_filename
                original_filename = secure_filename(uploaded_file.filename)[:255]

                try:
                    file_path.parent.mkdir(parents=True, exist_ok=True)
                    uploaded_file.save(file_path)
                    parameters, prediction, ml_status = _process_report(file_path)
                    database.create_report(
                        patient_id=patient["id"],
                        hospital_id=session["hospital_id"],
                        uploaded_by_id=session["user_id"],
                        stored_filename=stored_filename,
                        original_filename=original_filename or "medical-report.pdf",
                        ml_status=ml_status,
                        ml_condition=prediction["condition"],
                        ml_recommendation=prediction["recommendation"],
                        extracted_parameters=parameters,
                    )
                except Exception:
                    if file_path.exists():
                        file_path.unlink()
                    app.logger.exception("Unable to save uploaded report")
                    error = "The report could not be saved. Please try again."
                else:
                    if claim_info:
                        session["new_patient_claim"] = claim_info
                    return redirect(url_for("lab_dashboard", uploaded="1"))

    patients = database.get_patients()
    reports = database.get_lab_reports(session["user_id"])
    return render_template(
        "lab_dashboard.html",
        patients=patients,
        reports=reports,
        metrics=_dashboard_metrics(reports),
        error=error,
        uploaded=uploaded,
        claim_info=claim_info,
    )


@app.route("/doctor")
@login_required("doctor")
def doctor_dashboard():
    reports = database.get_doctor_reports(session["hospital_id"])
    return render_template(
        "doctor_dashboard.html",
        reports=reports,
        metrics=_dashboard_metrics(reports),
    )


@app.route("/doctor/reports/<int:report_id>/verify", methods=["POST"])
@login_required("doctor")
def verify_report(report_id):
    updated = database.verify_report(
        report_id=report_id,
        hospital_id=session["hospital_id"],
        doctor_id=session["user_id"],
    )
    if not updated:
        abort(404)
    return redirect(url_for("doctor_dashboard", verified="1"))


@app.route("/reports/<int:report_id>")
@login_required("patient", "lab", "doctor")
def report_detail(report_id):
    report = database.get_report_for_user(
        report_id=report_id,
        user_id=session["user_id"],
        role=session["role"],
        hospital_id=session.get("hospital_id"),
    )
    if not report:
        abort(404)
    return render_template("report_detail.html", report=report)


@app.route("/reports/<int:report_id>/pdf")
@login_required("patient", "lab", "doctor")
def report_pdf(report_id):
    report = database.get_report_for_user(
        report_id=report_id,
        user_id=session["user_id"],
        role=session["role"],
        hospital_id=session.get("hospital_id"),
    )
    if not report:
        abort(404)

    upload_folder = Path(app.config["UPLOAD_FOLDER"]).resolve()
    file_path = upload_folder / Path(report["stored_filename"]).name
    if not file_path.is_file():
        abort(404)
    return send_file(
        file_path,
        mimetype="application/pdf",
        as_attachment=False,
        download_name=report["original_filename"],
    )


if __name__ == "__main__":
    app.run(debug=True)
