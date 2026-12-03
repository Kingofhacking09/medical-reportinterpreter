"""Extract the lab values used by the Decision Tree from selectable PDF text."""
import re

import pdfplumber

# The model uses WBC and platelet counts in thousands.
NUMBER = r"(\d[\d,]*(?:\.\d+)?)"
COUNT_THRESHOLDS = {"wbc": 100, "platelets": 1000}
THOUSAND_COUNT_UNIT = re.compile(
    r"(?:\b10\s*(?:\^\s*3|³)\s*/|\bx\s*1000\s*/|\bthousand\b)",
    re.IGNORECASE,
)
ABSOLUTE_COUNT_UNIT = re.compile(
    r"/\s*(?:cmm|cumm|mm(?:\^?3|³)|ul|[µμ]l)\b",
    re.IGNORECASE,
)
LABELS = {
    "hemoglobin": ("hemoglobin", "haemoglobin", "hb"),
    "wbc": (
        "total leucocyte count",
        "total leukocyte count",
        "total white blood cell count",
        "total wbc count",
        "white blood cell count",
        "white blood cells",
        "white blood cells count",
        "wbc count",
        "wbc",
    ),
    "rbc": ("red blood cell count", "rbc count", "rbc"),
    "platelets": ("platelet count", "platelets", "plt"),
    "sugar": (
        "fasting blood sugar",
        "blood sugar",
        "fasting glucose",
        "glucose fasting",
        "glucose",
        "fbs",
        "sugar",
    ),
    "cholesterol": ("total cholesterol", "cholesterol total", "cholesterol"),
    "creatinine": ("creatinine",),
}


def _label_pattern(labels):
    """Build a regex that accepts the listed names before a numeric result."""
    phrases = [
        r"\s*".join(re.escape(word) for word in label.split())
        for label in sorted(labels, key=len, reverse=True)
    ]
    return re.compile(
        r"(?<![a-z])(?:"
        + "|".join(phrases)
        + r")(?![a-z])\s*(?:\([^)]{1,12}\)|,\s*serum)?\s*[:=]?\s*[hl]?\s*"
        + NUMBER
        + r"\b",
        flags=re.IGNORECASE,
    )


def _normalize_count(feature, value, result_line):
    """Convert absolute WBC/platelet counts to the model's thousands scale."""
    if feature not in COUNT_THRESHOLDS:
        return value
    if THOUSAND_COUNT_UNIT.search(result_line):
        return value
    if ABSOLUTE_COUNT_UNIT.search(result_line) or value > COUNT_THRESHOLDS[feature]:
        return value / 1000
    return value


VALUE_PATTERNS = {
    feature: _label_pattern(labels) for feature, labels in LABELS.items()
}
OCR_SUGAR_PATTERN = re.compile(
    r"(?<![a-z])glucose\s+fas.{0,3}ng\s*[:=]?\s*[hl]?\s*" + NUMBER + r"\b",
    re.IGNORECASE,
)
AGE_PATTERNS = (
    re.compile(
        r"\bage\s*/\s*gender\s*[:=]?\s*(\d{1,3})\s*(?:years?|yrs?|y)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bsex\s*/\s*age\s*[:=]?\s*(?:female|male|f|m)\s*/\s*"
        r"(\d{1,3})\s*(?:years?|yrs?|y)?\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bage(?:\s*\(\s*(?:yrs?|years?)\s*\))?\s*[:=]?\s*"
        r"(?:(?:female|male|f|m)\s*/\s*)?"
        r"(\d{1,3})\s*(?:years?|yrs?|y)?\b",
        re.IGNORECASE,
    ),
)


def extract_parameters(pdf_path):
    """Extract supported numeric lab values from selectable PDF text."""
    return extract_parameters_from_text(extract_report_text(pdf_path))


def extract_report_text(pdf_path):
    """Return selectable text from a PDF report."""
    try:
        with pdfplumber.open(pdf_path) as pdf:
            text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    except Exception as exc:
        raise ValueError("Could not read this PDF. Try another text-based PDF.") from exc

    if not text.strip():
        raise ValueError("No selectable text found. Scanned PDFs need OCR, which is not included.")

    return text


def extract_available_parameters_from_text(text):
    """Return recognized values; fields not found are left out of the result."""
    values = {}
    lines = [
        re.sub(r"\s+", " ", line.lower()).strip()
        for line in text.splitlines()
    ]

    for index, line in enumerate(lines):
        if not line:
            continue
        context = line
        if index + 1 < len(lines) and lines[index + 1]:
            context += " " + lines[index + 1]

        if "age" not in values:
            for pattern in AGE_PATTERNS:
                match = pattern.search(context)
                if match:
                    values["age"] = float(match.group(1))
                    break

        for feature, pattern in VALUE_PATTERNS.items():
            if feature in values:
                continue
            if feature == "sugar" and re.search(
                r"\b(?:estimated|average|hba1c)\b", context
            ):
                continue
            if feature == "cholesterol" and re.search(
                r"\b(?:hdl|ldl|vldl|ratio)\b", context
            ):
                continue
            match = pattern.search(context)
            if feature == "sugar" and not match:
                match = OCR_SUGAR_PATTERN.search(context)
            if match:
                value = float(match.group(1).replace(",", ""))
                values[feature] = _normalize_count(
                    feature, value, context[match.end():]
                )

    return values


def extract_parameters_from_text(text):
    """Parse all model inputs or raise an error listing the missing fields."""
    values = extract_available_parameters_from_text(text)
    required = ["age", "hemoglobin", "wbc", "rbc", "platelets", "sugar", "cholesterol", "creatinine"]
    missing = [name for name in required if name not in values]
    if missing:
        missing_labels = ", ".join(missing)
        raise ValueError(f"Could not find these fields in the PDF: {missing_labels}. Check the labels or use the manual demo form.")

    return values


def _extract_parameters_from_text(text):
    """Backward-compatible alias for the strict parameter parser."""
    return extract_parameters_from_text(text)
