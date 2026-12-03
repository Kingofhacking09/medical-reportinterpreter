"""Train the demo Decision Tree from labeled lab-value data."""
import csv
from pathlib import Path

import joblib
from sklearn.model_selection import train_test_split
from sklearn.tree import DecisionTreeClassifier

from disease_prediction import FEATURES, MODEL_PATH

DATASET_PATH = (
    Path(__file__).resolve().parent
    / "data_set_csv"
    / "pathology_disease_classification_dataset.csv"
)

# Match the app's input names to the corresponding CSV column names.
CSV_COLUMNS = {
    "age": "age",
    "hemoglobin": "hemoglobin",
    "wbc": "wbc_count",
    "rbc": "rbc_count",
    "platelets": "platelet_count",
    "sugar": "fasting_blood_sugar",
    "cholesterol": "cholesterol",
    "creatinine": "creatinine",
}


def train_model(dataset_path=DATASET_PATH, model_path=MODEL_PATH):
    """Load labeled rows, evaluate the tree, and save the final model."""
    dataset_path = Path(dataset_path)
    X, y = [], []

    with dataset_path.open("r", encoding="utf-8-sig", newline="") as dataset:
        reader = csv.DictReader(dataset)
        if not reader.fieldnames:
            raise ValueError(f"No column headers found in {dataset_path}.")

        # The dataset stores its category label in the final column.
        target_column = reader.fieldnames[-1]
        missing_columns = [
            column for column in CSV_COLUMNS.values()
            if column not in reader.fieldnames
        ]
        if missing_columns:
            raise ValueError(
                "Dataset is missing required columns: " + ", ".join(missing_columns)
            )

        for row_number, row in enumerate(reader, start=2):
            label = (row.get(target_column) or "").strip()
            if not label:
                raise ValueError(f"Missing target label on CSV row {row_number}.")

            try:
                values = []
                for feature in FEATURES:
                    value = float(row[CSV_COLUMNS[feature]])
                    if feature in ("wbc", "platelets"):
                        value /= 1000
                    values.append(value)
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"Invalid lab value on CSV row {row_number}."
                ) from exc

            X.append(values)
            y.append(label)

    if not X:
        raise ValueError(f"No training rows found in {dataset_path}.")

    # Keep one stratified portion aside to measure performance on unseen rows.
    X_train, X_test, y_train, y_test = train_test_split(
        X,
        y,
        test_size=0.2,
        random_state=42,
        stratify=y,
    )
    tree = DecisionTreeClassifier(random_state=42)
    tree.fit(X_train, y_train)
    test_accuracy = tree.score(X_test, y_test)

    # Refit on all labeled rows after measuring held-out accuracy.
    tree.fit(X, y)
    model = {
        "classifier": tree,
        "training_count": len(y),
        "test_accuracy": float(test_accuracy),
        "target_column": target_column,
    }

    model_path = Path(model_path)
    model_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, model_path)
    print(f"Trained on {len(y)} labeled rows ({len(tree.classes_)} categories).")
    print(f"Held-out accuracy: {test_accuracy:.1%}")
    print(f"Model saved to {model_path}")
    return model


if __name__ == "__main__":
    train_model()
