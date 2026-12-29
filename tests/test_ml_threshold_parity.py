"""Cross-package threshold consistency between `ml/card-detection` and `ml/image-quality`.

ML packages deliberately share no runtime code (only `tcg_domain` types), so
thresholds that mirror each other across stages rely on tests rather than
imports to stay in sync.
"""

from __future__ import annotations

import pytest

card_detection_thresholds = pytest.importorskip("tcg_ml_card_detection.thresholds")
card_detection_detector = pytest.importorskip("tcg_ml_card_detection.detector")
image_quality_thresholds = pytest.importorskip("tcg_ml_image_quality.thresholds")


def test_detector_and_quality_gate_share_working_scale() -> None:
    """Both stages downscale to the same long edge for consistent coordinates."""
    detector = card_detection_thresholds.DEFAULT_DETECTION_THRESHOLDS
    gate = image_quality_thresholds.DEFAULT_THRESHOLDS

    assert detector.work_long_edge == gate.work_long_edge


def test_detector_min_area_stays_below_quality_gate_unusable_line() -> None:
    """Small cards must reach the gate as `insufficient_card_size`, not `no_card_found`."""
    detector = card_detection_thresholds.DEFAULT_DETECTION_THRESHOLDS
    gate = image_quality_thresholds.DEFAULT_THRESHOLDS

    assert detector.min_area_fraction < gate.card_area_unusable


def test_detector_edge_tolerance_matches_quality_gate_ideal_margin() -> None:
    """The detector's confidence edge clearance mirrors the gate's `border_margin_ideal`."""
    gate = image_quality_thresholds.DEFAULT_THRESHOLDS

    assert gate.border_margin_ideal == card_detection_detector._EDGE_TOLERANCE
