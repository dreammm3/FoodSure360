import unittest
from backend.services.declarations import extract_declarations


class TestDeclarations(unittest.TestCase):
    def test_extract_net_quantity(self):
        sample_text = "Whole Wheat Bread\nNet Weight: 400 g\nStore in cool place"
        decl = extract_declarations(sample_text)
        self.assertIn("net_quantity", decl)
        self.assertEqual(decl["net_quantity"].normalized_value, 400.0)
        self.assertEqual(decl["net_quantity"].unit, "g")

    def test_extract_mrp(self):
        sample_text = "MRP: Rs. 120.00 (Incl. of all taxes)\nBatch: A102"
        decl = extract_declarations(sample_text)
        self.assertIn("mrp", decl)
        self.assertEqual(decl["mrp"].normalized_value, 120.00)
        self.assertGreater(decl["mrp"].confidence, 0.8)


if __name__ == "__main__":
    unittest.main()
