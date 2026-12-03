import csv
import tempfile
import unittest
from pathlib import Path

from disease_prediction import FEATURES, classify_parameters
from train_model import CSV_COLUMNS, DATASET_PATH, train_model


class CsvDecisionTreeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        cls.model_path = Path(cls.temp_dir.name) / "decision_tree.pkl"
        cls.model = train_model(DATASET_PATH, cls.model_path)

        with DATASET_PATH.open("r", encoding="utf-8-sig", newline="") as dataset:
            reader = csv.DictReader(dataset)
            cls.csv_headers = reader.fieldnames
            first_row = next(reader)

        cls.parameters = {
            feature: float(first_row[CSV_COLUMNS[feature]])
            for feature in FEATURES
        }
        cls.parameters["wbc"] /= 1000
        cls.parameters["platelets"] /= 1000

    @classmethod
    def tearDownClass(cls):
        cls.temp_dir.cleanup()

    def test_trains_from_csv_and_uses_its_last_column_as_the_label(self):
        self.assertTrue(self.model_path.is_file())
        self.assertEqual(self.model["target_column"], self.csv_headers[-1])
        self.assertGreater(self.model["training_count"], 0)
        self.assertGreaterEqual(self.model["test_accuracy"], 0)
        self.assertLessEqual(self.model["test_accuracy"], 1)

    def test_predicts_for_values_that_differ_from_training_rows(self):
        parameters = dict(self.parameters)
        parameters["wbc"] += 0.1

        result = classify_parameters(parameters, self.model)

        self.assertTrue(result["predicted"])
        self.assertIn(result["condition"], self.model["classifier"].classes_)

    def test_requires_all_model_features(self):
        result = classify_parameters({"age": 45}, self.model)

        self.assertFalse(result["predicted"])
        self.assertEqual(result["condition"], "Not enough lab values to classify")


if __name__ == "__main__":
    unittest.main()
