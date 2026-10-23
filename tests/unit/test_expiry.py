import unittest
from datetime import date
from backend.services.expiry import assess_expiry, DateType, ExpiryState


class TestExpiryAssessment(unittest.TestCase):
    def setUp(self):
        # Fixed reference date: 2026-06-15
        self.ref_date = date(2026, 6, 15)

    def test_mfg_and_expiry_date_distinction(self):
        # 1. Text with only MFG date: must NOT be classified as expiry
        mfg_only = "Manufactured by FoodSure Labs. MFD: 15/01/2026. Store in a cool place."
        res_mfg = assess_expiry(mfg_only, reference_date=self.ref_date)
        self.assertEqual(res_mfg.state, ExpiryState.INCONCLUSIVE.value)
        self.assertEqual(res_mfg.date_type, DateType.MFG_DATE.value)
        self.assertEqual(res_mfg.mfg_date, "2026-01-15")
        self.assertIn("Manufacturing date detected", res_mfg.explanation)
        self.assertIsNone(res_mfg.parsed_date)

        # 2. Text with only EXP date: classified as expiry
        exp_only = "Net Qty: 200g. EXPIRY DATE: 15/12/2026. MRP Rs. 50"
        res_exp = assess_expiry(exp_only, reference_date=self.ref_date)
        self.assertEqual(res_exp.state, ExpiryState.NOT_EXPIRED.value)
        self.assertEqual(res_exp.date_type, DateType.EXPIRY_DATE.value)
        self.assertEqual(res_exp.parsed_date, "2026-12-15")

        # 3. Text with both MFG and EXP: properly distinguishes both
        both = "MFG: 01/01/2026 EXP: 01/10/2026 BATCH: A1"
        res_both = assess_expiry(both, reference_date=self.ref_date)
        self.assertEqual(res_both.state, ExpiryState.NOT_EXPIRED.value)
        self.assertEqual(res_both.mfg_date, "2026-01-01")
        self.assertEqual(res_both.parsed_date, "2026-10-01")

    def test_expired_and_future_dates(self):
        # 1. Past full date -> EXPIRED
        past_text = "USE BY: 01/01/2026"
        res_past = assess_expiry(past_text, reference_date=self.ref_date)
        self.assertEqual(res_past.state, ExpiryState.EXPIRED.value)
        self.assertEqual(res_past.date_type, DateType.USE_BY_DATE.value)
        self.assertEqual(res_past.parsed_date, "2026-01-01")
        self.assertIn("EXPIRED", res_past.explanation)

        # 2. Future full date -> NOT_EXPIRED
        future_text = "EXP DATE: 25-12-2026"
        res_future = assess_expiry(future_text, reference_date=self.ref_date)
        self.assertEqual(res_future.state, ExpiryState.NOT_EXPIRED.value)
        self.assertEqual(res_future.parsed_date, "2026-12-25")
        self.assertIn("NOT EXPIRED", res_future.explanation)

        # 3. Best before in past -> EXPIRED with non-toxic best-before disclaimer
        bb_past = "BEST BEFORE 10.02.2026"
        res_bb = assess_expiry(bb_past, reference_date=self.ref_date)
        self.assertEqual(res_bb.state, ExpiryState.EXPIRED.value)
        self.assertEqual(res_bb.date_type, DateType.BEST_BEFORE_DATE.value)
        self.assertIn("A passed Best-Before date indicates optimal quality has lapsed", res_bb.explanation)
        self.assertNotIn("unsafe", res_bb.explanation.lower().split("not definitive proof that the commodity is ")[0])

    def test_month_year_declarations_conservative_policy(self):
        # Target month: 05/2026 (May 2026)
        text_may = "EXP: 05/2026"

        # Case A: Reference date is before May 2026 (e.g. 2026-04-10) -> NOT_EXPIRED
        res_before = assess_expiry(text_may, reference_date=date(2026, 4, 10))
        self.assertEqual(res_before.state, ExpiryState.NOT_EXPIRED.value)
        self.assertEqual(res_before.parsed_date, "2026-05")

        # Case B: Reference date is inside May 2026 (e.g. 2026-05-20) -> NOT_EXPIRED (within declared month)
        res_inside = assess_expiry(text_may, reference_date=date(2026, 5, 20))
        self.assertEqual(res_inside.state, ExpiryState.NOT_EXPIRED.value)
        self.assertIn("currently in declared", res_inside.explanation)

        # Case C: Reference date is after May 2026 (e.g. 2026-06-01) -> EXPIRED (entire month elapsed)
        res_after = assess_expiry(text_may, reference_date=date(2026, 6, 1))
        self.assertEqual(res_after.state, ExpiryState.EXPIRED.value)
        self.assertIn("month has completely elapsed", res_after.explanation)

        # Case D: Textual month e.g. "BEST BEFORE: OCT 2025" with ref 2026-06-15 -> EXPIRED
        text_oct = "BEST BEFORE: OCT 2025"
        res_oct = assess_expiry(text_oct, reference_date=self.ref_date)
        self.assertEqual(res_oct.state, ExpiryState.EXPIRED.value)
        self.assertEqual(res_oct.parsed_date, "2025-10")

    def test_best_before_duration_calculation(self):
        # 1. Duration with MFG present -> Calculates valid date
        text_with_mfg = "MFD: 10/01/2026. BEST BEFORE 6 MONTHS FROM MANUFACTURE."
        # Calculated: 2026-01-10 + 6 months = 2026-07-10. Ref date: 2026-06-15 -> NOT_EXPIRED
        res_not_exp = assess_expiry(text_with_mfg, reference_date=self.ref_date)
        self.assertEqual(res_not_exp.state, ExpiryState.NOT_EXPIRED.value)
        self.assertEqual(res_not_exp.date_type, DateType.BEST_BEFORE_DURATION.value)
        self.assertEqual(res_not_exp.parsed_date, "2026-07-10")
        self.assertEqual(res_not_exp.mfg_date, "2026-01-10")
        self.assertEqual(res_not_exp.best_before_duration, "6 months")

        # Evaluated after calculated date (e.g. 2026-08-01) -> EXPIRED
        res_exp = assess_expiry(text_with_mfg, reference_date=date(2026, 8, 1))
        self.assertEqual(res_exp.state, ExpiryState.EXPIRED.value)

        # 2. Duration without MFG present -> INCONCLUSIVE
        text_no_mfg = "BEST BEFORE 12 MONTHS FROM PACKAGING. Store in dry condition."
        res_no_mfg = assess_expiry(text_no_mfg, reference_date=self.ref_date)
        self.assertEqual(res_no_mfg.state, ExpiryState.INCONCLUSIVE.value)
        self.assertIsNone(res_no_mfg.parsed_date)
        self.assertIn("manufacturing or packaging date was not found", res_no_mfg.explanation)

    def test_missing_dates(self):
        # Text without any date declarations
        plain_text = "Whole Wheat Biscuits Ingredients: Wheat, Sugar, Butter. Net Wt: 200g."
        res = assess_expiry(plain_text, reference_date=self.ref_date)
        self.assertEqual(res.state, ExpiryState.INCONCLUSIVE.value)
        self.assertIsNone(res.date_type)
        self.assertIsNone(res.parsed_date)
        self.assertIn("No expiry date", res.explanation)

    def test_ambiguous_and_conflicting_dates(self):
        # 1. Isolated date without any qualifying keyword
        isolated = "Product XYZ 15/06/2026 Batch 500"
        res_isolated = assess_expiry(isolated, reference_date=self.ref_date)
        self.assertEqual(res_isolated.state, ExpiryState.INCONCLUSIVE.value)
        self.assertEqual(res_isolated.date_type, DateType.UNKNOWN.value)
        self.assertIn("without qualifying keyword", res_isolated.explanation)

        # 2. Conflicting expiry dates
        conflict = "EXP: 10/2025 ... EXPIRY: 12/2026"
        res_conflict = assess_expiry(conflict, reference_date=self.ref_date)
        self.assertEqual(res_conflict.state, ExpiryState.INCONCLUSIVE.value)
        self.assertIn("Conflicting expiry date declarations", res_conflict.explanation)

        # 3. Expiry date precedes Manufacturing date
        inverted = "MFG: 01/01/2026 EXP: 01/01/2025"
        res_inverted = assess_expiry(inverted, reference_date=self.ref_date)
        self.assertEqual(res_inverted.state, ExpiryState.INCONCLUSIVE.value)
        self.assertIn("precedes Manufacturing date", res_inverted.explanation)

    def test_invalid_dates_not_guessed(self):
        # 1. Invalid calendar date (e.g. Feb 31)
        invalid_day = "EXP DATE: 31/02/2026"
        res_inv = assess_expiry(invalid_day, reference_date=self.ref_date)
        self.assertEqual(res_inv.state, ExpiryState.INCONCLUSIVE.value)
        self.assertIsNone(res_inv.parsed_date)

        # 2. Degraded / unreadable OCR
        unreadable = "EXP DATE: ??/2026"
        res_unreadable = assess_expiry(unreadable, reference_date=self.ref_date)
        self.assertEqual(res_unreadable.state, ExpiryState.INCONCLUSIVE.value)
        self.assertIn("unreadable or degraded", res_unreadable.explanation)

    def test_unrelated_numbers_not_classified_as_dates(self):
        # Ensure prices, batch numbers, FSSAI numbers, nutrition values are NEVER classified as dates
        tricky_text = """
        BATCH NO: 202601
        LOT NO: 150626
        MRP RS. 150.00 INCL. OF ALL TAXES
        FSSAI LIC NO: 10014022002626
        ENERGY: 450 KCAL
        PROTEIN: 12.5 G
        NET WT: 500 G
        PER 100 G SERVING SIZE: 30 G
        """
        res = assess_expiry(tricky_text, reference_date=self.ref_date)
        self.assertEqual(res.state, ExpiryState.INCONCLUSIVE.value)
        self.assertIsNone(res.date_type)
        self.assertIsNone(res.parsed_date)
        self.assertIn("No expiry date", res.explanation)

    def test_safety_disclaimers_present(self):
        # An unexpired product must not claim the food is guaranteed safe
        future_text = "EXP: 01/12/2028"
        res = assess_expiry(future_text, reference_date=self.ref_date)
        self.assertEqual(res.state, ExpiryState.NOT_EXPIRED.value)
        self.assertIn("does not guarantee food safety", res.explanation)

    def test_date_separators_and_two_digit_years(self):
        # Dots separator with 2-digit year
        res_dot = assess_expiry("EXP. 15.10.26", reference_date=self.ref_date)
        self.assertEqual(res_dot.state, ExpiryState.NOT_EXPIRED.value)
        self.assertEqual(res_dot.parsed_date, "2026-10-15")

        # Hyphen separator
        res_hyphen = assess_expiry("USE BY 10-01-2026", reference_date=self.ref_date)
        self.assertEqual(res_hyphen.state, ExpiryState.EXPIRED.value)
        self.assertEqual(res_hyphen.parsed_date, "2026-01-10")

    def test_duration_in_days(self):
        text_days = "PKD: 01/06/2026. BEST BEFORE 30 DAYS FROM PACKAGING."
        # Calculated: 2026-06-01 + 30 days = 2026-07-01. Ref: 2026-06-15 -> NOT_EXPIRED
        res = assess_expiry(text_days, reference_date=self.ref_date)
        self.assertEqual(res.state, ExpiryState.NOT_EXPIRED.value)
        self.assertEqual(res.parsed_date, "2026-07-01")

    def test_iso_dates_and_textual_month_formats(self):
        # 1. ISO 8601 date (YYYY-MM-DD)
        res_iso = assess_expiry("EXP: 2026-10-15", reference_date=self.ref_date)
        self.assertEqual(res_iso.state, ExpiryState.NOT_EXPIRED.value)
        self.assertEqual(res_iso.parsed_date, "2026-10-15")
        self.assertEqual(res_iso.date_type, DateType.EXPIRY_DATE.value)

        # 2. ISO format with slashes (YYYY/MM/DD) in past
        res_iso_past = assess_expiry("USE BY 2026/01/10", reference_date=self.ref_date)
        self.assertEqual(res_iso_past.state, ExpiryState.EXPIRED.value)
        self.assertEqual(res_iso_past.parsed_date, "2026-01-10")

        # 3. Textual month first: OCT 15, 2026
        res_textual = assess_expiry("EXPIRY: OCT 15, 2026", reference_date=self.ref_date)
        self.assertEqual(res_textual.state, ExpiryState.NOT_EXPIRED.value)
        self.assertEqual(res_textual.parsed_date, "2026-10-15")

        # 4. Ordinal day date: 15th Oct 2026
        res_ordinal = assess_expiry("BEST BEFORE: 15th OCT 2026", reference_date=self.ref_date)
        self.assertEqual(res_ordinal.state, ExpiryState.NOT_EXPIRED.value)
        self.assertEqual(res_ordinal.parsed_date, "2026-10-15")

    def test_word_number_durations_and_packaging_variants(self):
        # 1. Word number duration with 'FROM MANUFACTURE OR PACKAGING'
        text_word = "MFD: 10/01/2026. BEST BEFORE SIX MONTHS FROM MANUFACTURE OR PACKAGING."
        # Calculated: 2026-01-10 + 6 months = 2026-07-10. Ref date: 2026-06-15 -> NOT_EXPIRED
        res_word = assess_expiry(text_word, reference_date=self.ref_date)
        self.assertEqual(res_word.state, ExpiryState.NOT_EXPIRED.value)
        self.assertEqual(res_word.parsed_date, "2026-07-10")
        self.assertEqual(res_word.best_before_duration, "6 months")

        # 2. Duration with 'PKG'
        text_pkg = "PKD: 01/01/2026. BEST BEFORE TWELVE MONTHS FROM PKG."
        res_pkg = assess_expiry(text_pkg, reference_date=self.ref_date)
        self.assertEqual(res_pkg.state, ExpiryState.NOT_EXPIRED.value)
        self.assertEqual(res_pkg.parsed_date, "2027-01-01")

    def test_ocr_confidence_threading(self):
        # When genuine OCR confidence is provided, it must scale evidence confidence without fabrication
        res_high = assess_expiry("EXP: 15/10/2026", reference_date=self.ref_date, ocr_confidence=0.92)
        self.assertEqual(res_high.confidence, 0.92)

        res_low = assess_expiry("EXP: 15/10/2026", reference_date=self.ref_date, ocr_confidence=0.45)
        self.assertEqual(res_low.confidence, 0.45)

        # Missing text has 0.0 confidence regardless
        res_empty = assess_expiry("", reference_date=self.ref_date, ocr_confidence=0.99)
        self.assertEqual(res_empty.confidence, 0.0)

    def test_multi_image_session_declarations_resolution(self):
        # Panel 1 has Best Before duration, but no Mfg date on that panel
        panel_text = "BEST BEFORE 6 MONTHS FROM PACKAGING. Keep refrigerated."
        
        # Session declarations from another panel contains MFG_DATE
        session_decls = {
            "img_panel_front": {
                "mfg_date": {"value": "01/01/2026", "state": "FOUND"},
            }
        }
        res = assess_expiry(panel_text, reference_date=self.ref_date, session_declarations=session_decls)
        self.assertEqual(res.state, ExpiryState.NOT_EXPIRED.value)
        self.assertEqual(res.parsed_date, "2026-07-01")
        self.assertEqual(res.mfg_date, "2026-01-01")

    def test_batch_numbers_with_date_like_digits_disqualified(self):
        # Text where a batch number looks like a date: 'BATCH: 12/25'
        # Must NOT be classified as an expiry date
        batch_text = "BATCH NO: 12/25. NET WT: 200g. MRP: 50.00"
        res = assess_expiry(batch_text, reference_date=self.ref_date)
        self.assertEqual(res.state, ExpiryState.INCONCLUSIVE.value)
        self.assertIsNone(res.date_type)
        self.assertIsNone(res.parsed_date)

    def test_leap_year_handling(self):
        # 29/02/2024 is valid leap day
        res_leap = assess_expiry("MFD: 29/02/2024 EXP: 29/02/2028", reference_date=self.ref_date)
        self.assertEqual(res_leap.state, ExpiryState.NOT_EXPIRED.value)
        self.assertEqual(res_leap.parsed_date, "2028-02-29")

        # 29/02/2025 does not exist -> invalid date, not guessed
        res_non_leap = assess_expiry("EXP: 29/02/2025", reference_date=self.ref_date)
        self.assertEqual(res_non_leap.state, ExpiryState.INCONCLUSIVE.value)
        self.assertIsNone(res_non_leap.parsed_date)


if __name__ == "__main__":
    unittest.main()


