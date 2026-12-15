"""The dashboard's chance figure follows what past picks actually won."""

import unittest


def model(bins, overall, n):
    return {"ready": n >= 20, "n": n, "overall_win_rate": overall, "bins": bins}


class CalibratedProbabilityTests(unittest.TestCase):
    def test_overconfident_band_is_pulled_down_to_its_record(self):
        from backend.confidence_calibration import calibrated_probability

        # 15 Dec 2026: 70-80% band had 22 trades and won 10 (45.5%); overall 17 of 37.
        m = model({(0.70, 0.80): (22, 10)}, 17 / 37, 37)
        self.assertEqual(calibrated_probability(74, m), 46)

    def test_empty_band_falls_back_to_the_overall_win_rate(self):
        from backend.confidence_calibration import calibrated_probability

        self.assertEqual(calibrated_probability(85, model({}, 0.46, 37)), 46)

    def test_too_few_trades_gives_no_calibrated_figure(self):
        from backend.confidence_calibration import calibrated_probability

        self.assertIsNone(calibrated_probability(74, model({(0.70, 0.80): (5, 1)}, 0.3, 12)))
        self.assertIsNone(calibrated_probability(None, model({}, 0.5, 40)))


if __name__ == "__main__":
    unittest.main()
