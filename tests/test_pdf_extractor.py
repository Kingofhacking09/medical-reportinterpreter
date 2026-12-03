import unittest

from pdf_extractor import _extract_parameters_from_text


class ExtractParametersFromTextTests(unittest.TestCase):
    def test_extracts_sterling_accuris_labels_and_values(self):
        text = """
        Sex/Age : Male / 41 Y 01-Feb-1982
        Hemoglobin 14.5 g/dL
        RBC Count 4.79 million/cmm
        WBC Count H10570 /cmm
        Platelet Count 150000 /cmm
        Cholesterol 189.0 mg/dL
        Fasting Blood Sugar H 141.0 mg/dL
        Mean Blood Glucose 157.07 mg/dL
        Creatinine, Serum 0.83 mg/dL
        """

        self.assertEqual(
            _extract_parameters_from_text(text),
            {
                "age": 41.0,
                "hemoglobin": 14.5,
                "wbc": 10.57,
                "rbc": 4.79,
                "platelets": 150.0,
                "sugar": 141.0,
                "cholesterol": 189.0,
                "creatinine": 0.83,
            },
        )

    def test_keeps_support_for_simple_labels(self):
        text = """
        Age 35
        Hb: 13.2
        WBC: 7.1
        RBC: 4.6
        Platelets: 250
        Glucose: 98
        Total Cholesterol: 180
        Creatinine: 1.0
        """

        self.assertEqual(
            _extract_parameters_from_text(text),
            {
                "age": 35.0,
                "hemoglobin": 13.2,
                "wbc": 7.1,
                "rbc": 4.6,
                "platelets": 250.0,
                "sugar": 98.0,
                "cholesterol": 180.0,
                "creatinine": 1.0,
            },
        )

    def test_extracts_merged_janta_style_labels_and_units(self):
        text = """
        Name: Example Age/Gender: 44 Years/FEMALE
        HEMOGLOBIN 10.9 Low 12.0-15.0 g/dL
        RBCCOUNT 4.71 3.80-4.80 10^6/uL
        PLATELETCOUNT 374 150-400 10^3/uL
        TOTALLEUCOCYTECOUNT 6.6 3.5-10.0 10^3/uL
        GLUCOSEFASTING 90.5 70-115 mg/dL
        CHOLESTEROLTOTAL 169.3 Desirable <200 mg/dL
        CREATININE 0.68 0.6-1.00 mg/dL
        """

        self.assertEqual(
            _extract_parameters_from_text(text),
            {
                "age": 44.0,
                "hemoglobin": 10.9,
                "wbc": 6.6,
                "rbc": 4.71,
                "platelets": 374.0,
                "sugar": 90.5,
                "cholesterol": 169.3,
                "creatinine": 0.68,
            },
        )

    def test_extracts_table_rows_without_using_derived_or_subtype_values(self):
        text = """
        Age/Gender : 20 YRS /M
        EsOCRmated Average Glucose 88.2 mg/dl Calculated
        RBC Count 5.45 Millions/cumm 4.5-5.5
        Haemoglobin (HB) 14.3 g/dl 13.0-17.0
        Platelet Count 198 x1000/uL 150-450
        Total WBC Count 6,500 /cumm 4000-10000
        Glucose FasOCRng 89.5 mg/dl 70.0-110.0
        Total Cholesterol 138.4 mg/dL Desirable
        HDL Cholesterol 49.4 mg/dL 40-60
        Creatinine 0.9 mg/dL
        """.replace("OCR", chr(0))

        self.assertEqual(
            _extract_parameters_from_text(text),
            {
                "age": 20.0,
                "hemoglobin": 14.3,
                "wbc": 6.5,
                "rbc": 5.45,
                "platelets": 198.0,
                "sugar": 89.5,
                "cholesterol": 138.4,
                "creatinine": 0.9,
            },
        )

    def test_normalizes_absolute_blood_counts_to_thousands(self):
        text = """
        Age: 35
        Hemoglobin 8.9 g/dL
        RBC Count 3.62 million/cmm
        WBC Count 6420 /cmm
        Platelet Count 435000 /cmm
        Cholesterol 228.0 mg/dL
        Fasting Blood Sugar 89.0 mg/dL
        Creatinine, Serum 0.78 mg/dL
        """

        self.assertEqual(
            _extract_parameters_from_text(text),
            {
                "age": 35.0,
                "hemoglobin": 8.9,
                "wbc": 6.42,
                "rbc": 3.62,
                "platelets": 435.0,
                "sugar": 89.0,
                "cholesterol": 228.0,
                "creatinine": 0.78,
            },
        )

    def test_extracts_table_rows_with_results_on_the_following_line(self):
        text = """
        Sex/Age: Male / 50 Y
        Hemoglobin
        13.8 g/dL 13.0-16.5
        RBC Count
        4.65 million/cmm 4.5-5.5
        WBC Count
        8450 /cmm 4000-10000
        Platelet Count
        245000 /cmm 150000-410000
        Cholesterol
        H 214.0 mg/dL Desirable <200
        Fasting Blood Sugar
        H 212.0 mg/dL 74-106
        Creatinine, Serum
        1.05 mg/dL 0.66-1.25
        """

        self.assertEqual(
            _extract_parameters_from_text(text),
            {
                "age": 50.0,
                "hemoglobin": 13.8,
                "rbc": 4.65,
                "wbc": 8.45,
                "platelets": 245.0,
                "cholesterol": 214.0,
                "sugar": 212.0,
                "creatinine": 1.05,
            },
        )

    def test_reports_a_missing_measurement_instead_of_inventing_it(self):
        text = """
        Age/Gender : 20 YRS /M
        RBC Count 5.45 Millions/cumm
        Haemoglobin (HB) 14.3 g/dl
        Platelet Count 198 x1000/uL
        Total WBC Count 6500 /cumm
        GLUCOSE FASTING 89.5 mg/dl
        Total Cholesterol 138.4 mg/dL
        """

        with self.assertRaisesRegex(ValueError, "creatinine") as error:
            _extract_parameters_from_text(text)

        self.assertEqual(
            str(error.exception),
            "Could not find these fields in the PDF: creatinine. "
            "Check the labels or use the manual demo form.",
        )


if __name__ == "__main__":
    unittest.main()
