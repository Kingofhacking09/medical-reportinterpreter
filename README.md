# Medical Report Interpreter

An educational Flask project with patient, laboratory, and doctor accounts.
Laboratory staff upload text-based PDF reports, the app extracts supported lab
values and runs a Decision Tree estimate, doctors can mark reports verified,
and patients can view their own PDFs and review status. It is a student demo,
not a medical diagnostic tool.

## How the project works

### A. Train the model

Run `train_model.py`. It reads the labeled CSV, uses eight lab values as model
inputs (`X`), and uses the CSV's last column as the expected category (`y`).

| Model input | CSV column |
| --- | --- |
| age | `age` |
| hemoglobin | `hemoglobin` |
| wbc | `wbc_count` |
| rbc | `rbc_count` |
| platelets | `platelet_count` |
| sugar | `fasting_blood_sugar` |
| cholesterol | `cholesterol` |
| creatinine | `creatinine` |

The CSV stores WBC and platelet counts as absolute counts. Training converts
them to thousands so their units match the PDF parser. The script makes a
stratified 80/20 train/test split, prints the test accuracy, then trains the
final tree on all rows and saves it to `model/decision_tree.pkl`.

The Decision Tree learns a sequence of value-based splits, like a set of
`if/else` questions, to select a category.

### B. Lab uploads and analyzes a PDF

Laboratory staff select a registered patient by email and upload a PDF under
10 MB. The app extracts selectable text with `pdfplumber` and searches for the
eight supported values. It accepts common label variations, adjacent-line
table values, and absolute WBC/platelet counts. The prediction function orders
the values to match the model inputs and asks the saved tree for a category.
Missing or unreadable values are recorded as an ML processing status instead
of being invented.

Scanned/image-only PDFs are not supported because OCR is not included.

### C. Doctor review and patient access

The report record, extracted values, ML result, and verification state are saved
in MySQL. The original PDF is saved in a private local folder and is served only
after an ownership/role check. Doctors seeded for one hospital share access to
that hospital's reports. A doctor can mark a report verified; the patient's
dashboard otherwise shows it as unverified. Patients can only see reports
associated with their own account.

## Student presentation flow

Explain the project in this order: the problem, the training process, the
laboratory upload, doctor review, patient report view, and limitations.

### 1. Opening: what the project does

> “This is a small Flask web application demonstrating a role-based report
> workflow. Laboratory staff upload reports, a Decision Tree estimates a
> category from supported values, doctors can verify the report, and patients
> can view their own report and review status. The estimate is educational, not
> a medical diagnosis.”

Emphasize that the app does not understand every part of a report. It extracts
eight supported numeric values and passes only those values to the model.

### 2. Training: how the model is made

Walk through `train_model.py`:

1. The script opens the labeled CSV in `data_set_csv/`.
2. It takes the final CSV column as the answer the model should learn (`y`).
   It selects the eight mapped lab columns as the inputs (`X`).
3. It converts each input to a number. WBC and platelet counts are divided by
   1,000 because the CSV stores these counts as absolute counts, while the
   report parser represents them in thousands.
4. It divides the rows into training and test portions (80% and 20%). The split
   is stratified so each category is represented proportionally in both
   portions.
5. It fits a `DecisionTreeClassifier` on the training portion and measures its
   score on the held-out portion.
6. It fits the tree again using all CSV rows, then saves the trained model and
   its basic metadata to `model/decision_tree.pkl`.

Explain the model simply: “A Decision Tree learns a series of value checks. At
each branch it asks a question about an input value, and following the branches
leads to a predicted category.” The model can predict for new numeric
combinations; an uploaded report does not have to exactly match a training row.

### 3. Report workflow: upload, review, and patient view

Follow the request through the files:

1. A lab user selects a registered patient's email and uploads a PDF from the
   `/lab` dashboard.
2. `app.py` checks the extension and the 10 MB upload limit, assigns the PDF a
   generated private filename, and runs analysis.
3. `pdf_extractor.py` uses `pdfplumber` to read selectable text from the PDF.
   It searches for supported label variations, including values printed on the
   next line, and normalizes absolute WBC/platelet counts to thousands.
4. `disease_prediction.py` checks for the eight numeric inputs and returns a
   category or an insufficient-values result.
5. `database.py` stores report metadata, extracted values, ML status, and
   verification state in MySQL. The PDF remains in the private upload folder.
6. Doctors at the same hospital see the report in `/doctor` and may mark it
   verified. The patient sees their own report, PDF, ML result, and a verified
   or unverified badge in `/patient`.

### 4. Closing: what the project does not claim

> “The test score measures performance on a held-out part of this dataset only.
> It does not prove that the model is medically accurate or will perform the
> same way on other datasets. The app supports text-based PDFs and these eight
> inputs; it does not perform OCR or replace a healthcare professional.”

### One-line flow to draw on the board

```text
Labeled CSV -> select 8 inputs and category -> train/test split -> Decision Tree
    -> save model

Lab login -> patient email + PDF -> extract and predict -> save report and PDF
    -> doctor review (verified/unverified) -> patient sees own report and PDF
```

### Quick questions the teacher may ask

- **What is `X`?** The eight numeric lab inputs used for learning and prediction.
- **What is `y`?** The expected category from the CSV's final column.
- **Why split the data?** To estimate performance using rows not used for that
  initial fit; after scoring, the final model is trained on all available rows.
- **Why normalize WBC and platelets?** To express training values and extracted
  report values in matching units.
- **Will a changed value still work?** Yes. The tree classifies numeric values
  by its learned thresholds; it does not require an exact matching training row.
- **What if a value is missing?** The app reports insufficient inputs rather
  than filling in a value.
- **What does the accuracy mean?** Only a score on a held-out portion of this
  CSV, not clinical validation or a guarantee for future reports.

## Run in VS Code

1. Open this folder in VS Code and open a terminal in the project directory.
2. Create and activate a virtual environment:

   Windows:
   ```powershell
   py -m venv .venv
   .venv\Scripts\Activate.ps1
   ```

3. Install dependencies and train the model:
   ```powershell
   python -m pip install -r requirements.txt
   python train_model.py
   ```
4. Create your private settings file from the example:
   ```powershell
   Copy-Item .env.example .env
   ```
   Open `.env` in VS Code and replace the placeholder MySQL password, session
   key, and staff account passwords with your own values. Do not share or commit
   `.env`.
5. Start the app:
   ```powershell
   python app.py
   ```
6. Open the local URL printed by Flask (usually `http://127.0.0.1:5000`).

If you change the CSV, rerun `python train_model.py` before using the app.

### Patient, laboratory, and doctor accounts

Patients do not self-register. A lab account selects an existing patient from a
dropdown populated from MySQL, or creates a patient account while uploading a
report. New accounts are inactive until the patient claims them with a one-time
code from the lab and sets a password. Claim codes expire after seven days;
there is no email service in this demo, so the lab must give the code directly
to the patient, who activates the account at `/claim-account`. The app stores
the PDF privately under `instance/report_files/`, runs the demo model, and saves
the ML result, extracted values, and review status in MySQL.

Doctors seeded for the same demo hospital can see that hospital's reports and
PDFs. A doctor can mark a report as verified; until then, its patient-facing
status remains **Unverified**. The badge means a doctor in this demo marked the
report as reviewed; it does not validate the ML prediction or make it a medical
diagnosis.

MySQL connection settings are loaded from `.env` by `python-dotenv`. The
defaults are host `127.0.0.1`, port `3306`, username `root`, and database
`medical_report_interpretor`. The app creates the database and tables on the
first request, so the MySQL account needs permission to create a database.
`.env` is excluded by `.gitignore`; `.env.example` contains placeholders only.

The example `.env` seeds a lab account and three doctors belonging to the same
hospital. Change their example email addresses and use unique passwords. The
app hashes account passwords. This workflow is for a college demo, not a
production patient portal.

## Project files

- `app.py` — handles role-based login, report uploads, review, and access.
- `database.py` — creates the MySQL schema and stores account/report records.
- `pdf_extractor.py` — reads PDF text and extracts supported lab values.
- `train_model.py` — prepares CSV features and trains/saves the Decision Tree.
- `disease_prediction.py` — prepares extracted values and gets the tree's category.
- `templates/login.html` — sign-in page for patient, lab, and doctor accounts.
- `templates/claim_account.html` — claim-code activation for lab-created
  patient accounts.
- `templates/*_dashboard.html` — patient, lab, and doctor dashboards.
- `templates/report_detail.html` — stored ML result, extracted values, and review status.
- `data_set_csv/` — labeled training data.
- `model/` — generated model file.
- `tests/` — parser and model tests.

Run the tests with:

```powershell
python -m unittest discover -s tests -v
```

## Important limitations

- Training and PDF prediction currently use only the eight listed lab values;
  other CSV columns are ignored.
- The displayed test accuracy applies only to a held-out portion of the supplied
  CSV. It does not show how well the model works on other populations or prove
  clinical accuracy.
- The category is an educational model estimate, not a diagnosis or treatment
  recommendation. A qualified healthcare professional must interpret real
  reports.
- PDFs must include all eight supported values in recognizable text. OCR for
  scanned/image-only reports is not included.
