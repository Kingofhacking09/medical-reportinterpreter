"""Prepare extracted lab values and get a category from the trained tree."""
from pathlib import Path

import joblib
import numpy as np

MODEL_PATH = Path(__file__).resolve().parent / "model" / "decision_tree.pkl"

FEATURES = [
    "age",
    "hemoglobin",
    "wbc",
    "rbc",
    "platelets",
    "sugar",
    "cholesterol",
    "creatinine",
]


def _insufficient_values(features):
    """Describe which required model inputs are missing or invalid."""
    return {
        "condition": "Not enough lab values to classify",
        "predicted": False,
        "recommendation": (
            "The model needs valid numeric values for these fields: "
            + ", ".join(features)
        ),
    }


def classify_parameters(parameters, model):
    """Order report values as model inputs and return the predicted category."""
    missing_features = [feature for feature in FEATURES if feature not in parameters]
    if missing_features:
        return _insufficient_values(missing_features)

    try:
        row = np.array(
            [[float(parameters[feature]) for feature in FEATURES]],
            dtype=float,
        )
    except (TypeError, ValueError):
        return _insufficient_values(FEATURES)

    if not np.isfinite(row).all():
        return _insufficient_values(FEATURES)

    label = str(model["classifier"].predict(row)[0])
    return {
        "condition": label,
        "predicted": True,
        "recommendation": (
            f"The educational Decision Tree estimates the category “{label}” from "
            "the extracted lab values. This is not a medical diagnosis or clinical "
            "interpretation."
        ),
    }


def predict_condition(parameters):
    """Load the Decision Tree and estimate a category from extracted values."""
    if not MODEL_PATH.exists():
        raise ValueError("Demo model is missing. Run: python train_model.py")

    model = joblib.load(MODEL_PATH)
    return classify_parameters(parameters, model)
