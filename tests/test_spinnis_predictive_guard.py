"""Regression tests for the conservative learned brake veto."""

import importlib.util
import sys
import unittest
from pathlib import Path

path = (
    Path(__file__).resolve().parents[1] / "custom_components/pumpsteer/thermal_model.py"
)
spec = importlib.util.spec_from_file_location("spinnis_guard_model", path)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)


class PredictiveGuardTest(unittest.TestCase):
    def model(self):
        m = module.ThermalModel()
        m._valid = True
        m._k = 0.02
        m._sample_count = 60
        m._fit_rmse = 0.05
        m._learning_sessions = 5
        m._validated_sessions = 3
        m._prediction_mae = 0.1
        m._validation_mean_drop = 0.5
        return m

    def test_untrained_does_not_veto_above_floor(self):
        self.assertFalse(module.ThermalModel().predictive_brake_guard(22.1, 0, 22, 15))

    def test_untrained_preserves_existing_floor_boundary(self):
        self.assertFalse(module.ThermalModel().predictive_brake_guard(22, 0, 22, 15))

    def test_validated_model_vetoes_at_floor(self):
        self.assertTrue(self.model().predictive_brake_guard(22, 0, 22, 15))

    def test_validated_model_vetoes_risk(self):
        self.assertTrue(self.model().predictive_brake_guard(22.2, 0, 22, 15))

    def test_validated_model_allows_headroom(self):
        self.assertFalse(self.model().predictive_brake_guard(23, 0, 22, 15))

    def test_high_error_disables_model_veto(self):
        m = self.model()
        m._prediction_mae = 0.4
        self.assertFalse(m.predictive_brake_guard(22.2, 0, 22, 15))

    def test_nonfinite_input(self):
        self.assertFalse(self.model().predictive_brake_guard(float("nan"), 0, 22, 15))
