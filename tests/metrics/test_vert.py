import numpy as np
import pytest
from chironpy.metrics.vert import (
    elevation_gain,
    elevation_smooth,
    elevation_smooth_time,
    grade_smooth,
    grade_smooth_time,
)

# Enough points for savgol_filter (window_len=21) after downsampling at sample_len=5m:
# need span >= 21*5 = 105m. Use 300 points at 1m spacing.
DISTANCES = np.arange(0, 300, 1.0)
N = len(DISTANCES)


class TestElevationGain:
    def test_flat(self):
        assert elevation_gain([100.0] * 10) == 0.0

    def test_pure_climb(self):
        elevations = [100.0 + i for i in range(10)]
        assert elevation_gain(elevations) == pytest.approx(9.0)

    def test_pure_descent(self):
        elevations = [100.0 - i for i in range(10)]
        assert elevation_gain(elevations) == 0.0

    def test_mixed(self):
        elevations = [0.0, 10.0, 5.0, 15.0]
        assert elevation_gain(elevations) == pytest.approx(20.0)


class TestElevationSmooth:
    def test_returns_array_same_length(self):
        elevations = np.full(N, 100.0)
        result = elevation_smooth(DISTANCES, elevations)
        assert len(result) == N

    def test_flat_input_stays_flat(self):
        elevations = np.full(N, 100.0)
        result = elevation_smooth(DISTANCES, elevations)
        assert np.allclose(result, 100.0, atol=1e-6)

    def test_linear_ramp_approximately_preserved(self):
        # A perfect linear ramp should survive smoothing with small edge distortion.
        elevations = 100.0 + DISTANCES * 0.05  # 5% grade
        result = elevation_smooth(DISTANCES, elevations)
        # Interior values (away from edges) should be close to original
        interior = slice(30, N - 30)
        assert np.allclose(result[interior], elevations[interior], atol=1.0)

    def test_noisy_input_is_smoothed(self):
        rng = np.random.default_rng(42)
        elevations = 100.0 + DISTANCES * 0.05 + rng.normal(0, 2.0, N)
        result = elevation_smooth(DISTANCES, elevations)
        # Smoothed output should have lower variance than noisy input
        assert result.std() < elevations.std()


class TestElevationSmoothTime:
    def test_returns_array_same_length(self):
        elevations = np.full(N, 100.0)
        result = elevation_smooth_time(elevations)
        assert len(result) == N

    def test_flat_input_stays_flat(self):
        elevations = np.full(N, 100.0)
        result = elevation_smooth_time(elevations)
        assert np.allclose(result, 100.0, atol=1e-6)


class TestGradeSmooth:
    def test_returns_array_same_length(self):
        elevations = np.full(N, 100.0)
        result = grade_smooth(DISTANCES, elevations)
        assert len(result) == N

    def test_flat_course_near_zero_grade(self):
        elevations = np.full(N, 100.0)
        result = grade_smooth(DISTANCES, elevations)
        assert np.allclose(result, 0.0, atol=1e-6)

    def test_linear_climb_positive_grade(self):
        elevations = 100.0 + DISTANCES * 0.05
        result = grade_smooth(DISTANCES, elevations)
        interior = slice(30, N - 30)
        assert np.all(result[interior] > 0)


class TestGradeSmoothTime:
    def test_returns_array_same_length(self):
        elevations = np.full(N, 100.0)
        result = grade_smooth_time(DISTANCES, elevations)
        assert len(result) == N

    def test_flat_course_near_zero_grade(self):
        elevations = np.full(N, 100.0)
        result = grade_smooth_time(DISTANCES, elevations)
        assert np.allclose(result, 0.0, atol=1e-6)


class TestShortRecordings:
    """Regression tests for recordings shorter than the SG filter window."""

    def test_elevation_smooth_time_short_data_no_error(self):
        # 2-second recording: fewer points than default window_len=21
        elevations = [100.0, 101.0]
        result = elevation_smooth_time(elevations)
        assert len(result) == 2

    def test_elevation_smooth_time_single_point(self):
        result = elevation_smooth_time([100.0])
        assert len(result) == 1

    def test_grade_smooth_time_short_data_no_error(self):
        distances = [0.0, 5.0]
        elevations = [100.0, 101.0]
        result = grade_smooth_time(distances, elevations)
        assert len(result) == 2

    def test_elevation_smooth_time_window_boundary(self):
        # Exactly window_len - 1 points (20 points, default window=21)
        elevations = np.full(20, 100.0)
        result = elevation_smooth_time(elevations)
        assert len(result) == 20


# --- NaN elevation (e.g. merge_many gaps) -----------------------------------


def _reference_elevation_smooth_time(elevations, window_len=21, polyorder=2):
    """``elevation_smooth_time`` as of chironpy 0.30.2, for NaN-free input."""
    import warnings

    from scipy.signal import savgol_filter

    elev_list = list(elevations)
    n = len(elev_list)
    if n < polyorder + 2:
        return elev_list
    if window_len > n:
        window_len = n if n % 2 == 1 else n - 1
        if window_len <= polyorder:
            window_len = polyorder + 1 if (polyorder + 1) % 2 == 1 else polyorder + 2
    with warnings.catch_warnings():
        warnings.simplefilter(action="ignore", category=FutureWarning)
        warnings.simplefilter(action="ignore", category=RuntimeWarning)
        return savgol_filter(elev_list, window_len, polyorder)


def _reference_grade_smooth_time(distances, elevations):
    """``grade_smooth_time`` as of chironpy 0.30.2, for NaN-free input."""
    import pandas

    distances = pandas.Series(distances).reset_index(drop=True)
    elevations = pandas.Series(elevations).reset_index(drop=True)
    elevations_smooth = pandas.Series(_reference_elevation_smooth_time(elevations))
    grade = elevations_smooth.diff() / distances.diff()
    grade.fillna(0, inplace=True)
    return np.array(grade)


def _noisy_course(n, seed=0):
    rng = np.random.default_rng(seed)
    distances = np.cumsum(rng.uniform(0.0, 4.0, n))
    if n > 8:
        distances[5:8] = distances[4]  # stationary samples: zero distance diffs
    elevations = 100.0 + 10.0 * np.sin(np.arange(n) / 40.0) + rng.normal(0, 0.8, n)
    return distances, elevations


class TestNoNaNUnchanged:
    """Input without NaNs must give bit-for-bit the 0.30.2 output."""

    @pytest.mark.parametrize("n", [1, 2, 3, 4, 5, 20, 21, 22, 300, 1001])
    def test_elevation_smooth_time_identical(self, n):
        _, elevations = _noisy_course(n)
        result = elevation_smooth_time(elevations)
        expected = _reference_elevation_smooth_time(elevations)
        assert type(result) is type(expected)
        np.testing.assert_array_equal(np.asarray(result), np.asarray(expected))

    @pytest.mark.parametrize("n", [1, 2, 3, 4, 5, 20, 21, 22, 300, 1001])
    def test_grade_smooth_time_identical(self, n):
        distances, elevations = _noisy_course(n)
        result = grade_smooth_time(distances, elevations)
        expected = _reference_grade_smooth_time(distances, elevations)
        np.testing.assert_array_equal(result, expected)

    def test_list_input_identical(self):
        distances, elevations = _noisy_course(50)
        np.testing.assert_array_equal(
            grade_smooth_time(list(distances), list(elevations)),
            _reference_grade_smooth_time(list(distances), list(elevations)),
        )


def _with_gaps(n, gaps, seed=1):
    distances, elevations = _noisy_course(n, seed)
    elevations = elevations.copy()
    for start, stop in gaps:
        elevations[start:stop] = np.nan
    return distances, elevations


def _assert_runs_smoothed_independently(distances, elevations):
    """Check output on each NaN-free run equals smoothing that run alone."""
    smooth = np.asarray(elevation_smooth_time(elevations), dtype=float)
    grade = grade_smooth_time(distances, elevations)
    nan = np.isnan(elevations)

    assert len(smooth) == len(elevations)
    assert len(grade) == len(elevations)
    np.testing.assert_array_equal(np.isnan(smooth), nan)
    np.testing.assert_array_equal(np.isnan(grade), nan)

    padded = np.concatenate(([True], nan, [True]))
    edges = np.flatnonzero(np.diff(padded.astype(int)))
    for start, stop in zip(edges[0::2], edges[1::2]):
        np.testing.assert_array_equal(
            smooth[start:stop],
            np.asarray(_reference_elevation_smooth_time(elevations[start:stop])),
        )
        np.testing.assert_array_equal(
            grade[start:stop],
            _reference_grade_smooth_time(distances[start:stop], elevations[start:stop]),
        )
    return smooth, grade


class TestNaNElevation:
    @pytest.mark.parametrize(
        "n, gaps",
        [
            pytest.param(200, [(0, 30)], id="nan-at-start"),
            pytest.param(200, [(170, 200)], id="nan-at-end"),
            pytest.param(200, [(90, 110)], id="nan-in-middle"),
            pytest.param(300, [(0, 5), (40, 60), (100, 101), (250, 300)], id="several"),
            pytest.param(200, [(0, 100), (101, 200)], id="run-of-length-1"),
            pytest.param(200, [(0, 100), (102, 200)], id="run-of-length-2"),
            pytest.param(200, [(0, 100), (103, 200)], id="run-of-length-3"),
            pytest.param(200, [(10, 50), (60, 200)], id="run-shorter-than-window"),
            pytest.param(200, [(i, i + 1) for i in range(1, 200, 2)], id="alternating"),
        ],
    )
    def test_runs_smoothed_independently(self, n, gaps):
        distances, elevations = _with_gaps(n, gaps)
        _assert_runs_smoothed_independently(distances, elevations)

    def test_all_nan(self):
        elevations = np.full(50, np.nan)
        distances = np.arange(50.0)
        assert np.isnan(np.asarray(elevation_smooth_time(elevations))).all()
        assert np.isnan(grade_smooth_time(distances, elevations)).all()

    def test_first_sample_of_each_run_has_zero_grade(self):
        distances, elevations = _with_gaps(200, [(90, 110)])
        grade = grade_smooth_time(distances, elevations)
        assert grade[0] == 0.0
        assert grade[110] == 0.0
        assert np.isfinite(grade[110:120]).all()

    def test_gap_not_filled_with_terrain(self):
        distances, elevations = _with_gaps(200, [(90, 110)])
        smooth = np.asarray(elevation_smooth_time(elevations))
        assert np.isnan(smooth[90:110]).all()

    def test_pandas_series_input(self):
        import pandas as pd

        distances, elevations = _with_gaps(200, [(90, 110)])
        idx = pd.date_range("2026-01-01", periods=200, freq="1s")
        _, grade = _assert_runs_smoothed_independently(distances, elevations)
        np.testing.assert_array_equal(
            grade_smooth_time(pd.Series(distances, idx), pd.Series(elevations, idx)),
            grade,
        )
