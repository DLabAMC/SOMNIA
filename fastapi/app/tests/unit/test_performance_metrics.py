"""
app/api/v2/submit/tasks/performance.py — 평가 지표 함수 테스트
플랫폼 검증의 핵심. 의존성: numpy, scipy, scikit-learn (모두 설치됨)

주의사항:
- accuracy/sensitivity/specificity 는 값이 0-4 범위이면 labels=[0,1,2,3,4] 로 강제 → 5×5 CM
  따라서 완벽 예측 테스트는 반드시 5개 클래스를 모두 포함해야 sensitivity=1.0 보장
- deming_regression_coef 은 numpy 배열을 입력으로 받음
- bootstrap_confidence_intervals 은 (lower, upper) 스칼라 튜플 반환
"""
import pytest
import numpy as np
from pytest import approx

from app.api.v2.submit.tasks.performance import (
    ttest,
    r2,
    rmse,
    calculate_confusion_matrix,
    accuracy,
    sensitivity,
    specificity,
    balanced_accuracy,
    kappa,
    deming_regression_coef,
    bootstrap_confidence_intervals,
)


# ── 공통 fixture ─────────────────────────────────────────────────────────────

@pytest.fixture
def perfect_5():
    """5클래스 완벽 예측 (각 클래스 2개씩)."""
    labels = [0, 0, 1, 1, 2, 2, 3, 3, 4, 4]
    return labels, labels[:]

@pytest.fixture
def noisy_5():
    """5클래스 일부 오분류 (50% 정확도)."""
    answer = [0, 0, 1, 1, 2, 2, 3, 3, 4, 4]
    pred   = [0, 1, 1, 2, 2, 3, 3, 4, 4, 0]
    return answer, pred

@pytest.fixture
def reg_perfect():
    """완벽한 회귀 (y = x)."""
    x = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0])
    return x, x.copy()

@pytest.fixture
def reg_noisy():
    """약간의 노이즈 회귀 데이터."""
    np.random.seed(42)
    x = np.linspace(1, 10, 30)
    y = x + np.random.normal(0, 0.3, 30)
    return x, y


# ── ttest ────────────────────────────────────────────────────────────────────

class TestTtest:

    def test_identical_arrays_p1(self, reg_perfect):
        x, y = reg_perfect
        p = ttest(x.tolist(), y.tolist())
        assert p == approx(1.0, abs=1e-6)

    def test_different_arrays_small_p(self):
        answer = list(range(1, 51))
        pred   = [v + 10 for v in answer]
        p = ttest(answer, pred)
        assert p < 0.05

    def test_empty_answer_returns_1(self):
        assert ttest([], [1, 2, 3]) == 1.0

    def test_empty_pred_returns_1(self):
        assert ttest([1, 2, 3], []) == 1.0

    def test_length_mismatch_uses_min(self):
        """길이 불일치 시 min_length 로 truncate 후 계산."""
        answer = [1.0, 2.0, 3.0]
        pred   = [1.0, 2.0]  # 짧음
        result = ttest(answer, pred)
        assert isinstance(result, float)

    def test_return_type_is_float(self):
        result = ttest([1.0, 2.0, 3.0], [1.0, 2.0, 3.5])
        assert isinstance(result, float)


# ── r2 ───────────────────────────────────────────────────────────────────────

class TestR2:

    def test_perfect_prediction_r2_is_1(self, reg_perfect):
        x, y = reg_perfect
        assert r2(x.tolist(), y.tolist()) == approx(1.0, abs=1e-9)

    def test_noisy_r2_between_0_and_1(self, reg_noisy):
        x, y = reg_noisy
        result = r2(x.tolist(), y.tolist())
        assert 0.0 < result <= 1.0

    def test_empty_returns_0(self):
        assert r2([], [1, 2, 3]) == 0

    def test_length_mismatch_uses_min(self):
        result = r2([1.0, 2.0, 3.0], [1.0, 2.0])
        assert isinstance(result, float)


# ── rmse ─────────────────────────────────────────────────────────────────────

class TestRmse:

    def test_perfect_prediction_rmse_is_0(self, reg_perfect):
        x, y = reg_perfect
        assert rmse(x.tolist(), y.tolist()) == approx(0.0, abs=1e-9)

    def test_known_rmse(self):
        """RMSE = sqrt(mean([1,1,1,1])) = 1.0"""
        answer = [0.0, 0.0, 0.0, 0.0]
        pred   = [1.0, 1.0, 1.0, 1.0]
        assert rmse(answer, pred) == approx(1.0, abs=1e-9)

    def test_rmse_is_nonnegative(self, reg_noisy):
        x, y = reg_noisy
        assert rmse(x.tolist(), y.tolist()) >= 0

    def test_empty_returns_0(self):
        assert rmse([], [1, 2, 3]) == 0

    def test_length_mismatch_uses_min(self):
        result = rmse([1.0, 2.0, 3.0], [1.0, 2.0])
        assert isinstance(result, float)


# ── calculate_confusion_matrix ───────────────────────────────────────────────

class TestCalculateConfusionMatrix:

    def test_perfect_5class_diagonal(self, perfect_5):
        answer, pred = perfect_5
        cm = calculate_confusion_matrix(answer, pred)
        assert isinstance(cm, list)
        assert len(cm) == 5
        # 대각선 합 = 전체 샘플 수
        diagonal_sum = sum(cm[i][i] for i in range(5))
        total = sum(sum(row) for row in cm)
        assert diagonal_sum == total

    def test_returns_list_of_lists(self, perfect_5):
        answer, pred = perfect_5
        cm = calculate_confusion_matrix(answer, pred)
        assert all(isinstance(row, list) for row in cm)

    def test_empty_input_returns_empty(self):
        assert calculate_confusion_matrix([], []) == []

    def test_5class_forces_5x5(self):
        """0-4 범위 값이면 labels=[0,1,2,3,4] 강제 → 5×5."""
        answer = [0, 1, 2]
        pred   = [0, 1, 2]
        cm = calculate_confusion_matrix(answer, pred)
        assert len(cm) == 5
        assert len(cm[0]) == 5

    def test_sum_equals_sample_count(self, noisy_5):
        answer, pred = noisy_5
        cm = calculate_confusion_matrix(answer, pred)
        total = sum(sum(row) for row in cm)
        assert total == len(answer)

    def test_with_explicit_labels(self):
        answer = [0, 1, 2, 0]
        pred   = [0, 1, 1, 0]
        cm = calculate_confusion_matrix(answer, pred, labels=[0, 1, 2])
        assert len(cm) == 3


# ── accuracy ─────────────────────────────────────────────────────────────────

class TestAccuracy:

    def test_perfect_overall_accuracy(self, perfect_5):
        answer, pred = perfect_5
        assert accuracy(answer, pred) == approx(1.0, abs=1e-9)

    def test_overall_accuracy_with_errors(self, noisy_5):
        answer, pred = noisy_5
        result = accuracy(answer, pred)
        assert 0.0 <= result <= 1.0

    def test_class_specific_accuracy_perfect(self, perfect_5):
        answer, pred = perfect_5
        for cls in range(5):
            assert accuracy(answer, pred, class_idx=cls) == approx(1.0, abs=1e-9)

    def test_empty_returns_0(self):
        assert accuracy([], []) == 0

    def test_out_of_range_class_idx_returns_0(self, perfect_5):
        answer, pred = perfect_5
        assert accuracy(answer, pred, class_idx=99) == 0


# ── sensitivity ──────────────────────────────────────────────────────────────

class TestSensitivity:

    def test_perfect_sensitivity_all_classes(self, perfect_5):
        answer, pred = perfect_5
        # 5클래스 모두 있을 때 평균 sensitivity = 1.0
        assert sensitivity(answer, pred) == approx(1.0, abs=1e-9)

    def test_per_class_sensitivity_perfect(self, perfect_5):
        answer, pred = perfect_5
        for cls in range(5):
            assert sensitivity(answer, pred, class_idx=cls) == approx(1.0, abs=1e-9)

    def test_sensitivity_between_0_and_1(self, noisy_5):
        answer, pred = noisy_5
        result = sensitivity(answer, pred)
        assert 0.0 <= result <= 1.0

    def test_empty_returns_0(self):
        assert sensitivity([], []) == 0

    def test_return_type_float(self, noisy_5):
        answer, pred = noisy_5
        assert isinstance(sensitivity(answer, pred), float)


# ── specificity ──────────────────────────────────────────────────────────────

class TestSpecificity:

    def test_perfect_specificity_all_classes(self, perfect_5):
        answer, pred = perfect_5
        assert specificity(answer, pred) == approx(1.0, abs=1e-9)

    def test_per_class_specificity_perfect(self, perfect_5):
        answer, pred = perfect_5
        for cls in range(5):
            assert specificity(answer, pred, class_idx=cls) == approx(1.0, abs=1e-9)

    def test_specificity_between_0_and_1(self, noisy_5):
        answer, pred = noisy_5
        result = specificity(answer, pred)
        assert 0.0 <= result <= 1.0

    def test_empty_returns_0(self):
        assert specificity([], []) == 0


# ── balanced_accuracy ────────────────────────────────────────────────────────

class TestBalancedAccuracy:

    def test_perfect_balanced_accuracy(self, perfect_5):
        answer, pred = perfect_5
        result = balanced_accuracy(answer, pred)
        assert result == approx(1.0, abs=1e-9)

    def test_is_mean_of_sensitivity_and_specificity(self, noisy_5):
        """balanced_accuracy = (sensitivity + specificity) / 2."""
        answer, pred = noisy_5
        expected = (sensitivity(answer, pred) + specificity(answer, pred)) / 2
        assert balanced_accuracy(answer, pred) == approx(expected, abs=1e-9)

    def test_empty_returns_0(self):
        assert balanced_accuracy([], []) == 0


# ── kappa ────────────────────────────────────────────────────────────────────

class TestKappa:

    def test_perfect_kappa_is_1(self, perfect_5):
        answer, pred = perfect_5
        assert kappa(answer, pred) == approx(1.0, abs=1e-9)

    def test_kappa_between_neg1_and_1(self, noisy_5):
        answer, pred = noisy_5
        result = kappa(answer, pred)
        assert -1.0 <= result <= 1.0

    def test_empty_returns_0(self):
        assert kappa([], []) == 0

    def test_matches_sklearn_cohen_kappa(self, noisy_5):
        """sklearn cohen_kappa_score 와 동일한 결과."""
        from sklearn.metrics import cohen_kappa_score
        answer, pred = noisy_5
        expected = cohen_kappa_score(answer, pred)
        assert kappa(answer, pred) == approx(expected, abs=1e-9)


# ── deming_regression_coef ───────────────────────────────────────────────────

class TestDemingRegressionCoef:

    def test_perfect_linear_slope_near_1(self, reg_perfect):
        x, y = reg_perfect
        alpha_val, beta, p_alpha, p_beta, ci_alpha, ci_beta = deming_regression_coef(x, y)
        assert beta == approx(1.0, abs=1e-6)

    def test_perfect_linear_intercept_near_0(self, reg_perfect):
        x, y = reg_perfect
        alpha_val, beta, *_ = deming_regression_coef(x, y)
        assert alpha_val == approx(0.0, abs=1e-6)

    def test_returns_6_values(self, reg_noisy):
        x, y = reg_noisy
        result = deming_regression_coef(x, y)
        assert len(result) == 6

    def test_ci_beta_lower_less_than_upper(self, reg_noisy):
        x, y = reg_noisy
        _, _, _, _, _, ci_beta = deming_regression_coef(x, y)
        assert ci_beta[0] < ci_beta[1]

    def test_raises_with_single_point(self):
        with pytest.raises(ValueError):
            deming_regression_coef(np.array([1.0]), np.array([1.0]))

    def test_noisy_slope_close_to_1(self, reg_noisy):
        x, y = reg_noisy
        _, beta, *_ = deming_regression_coef(x, y)
        assert beta == approx(1.0, abs=0.2)


# ── bootstrap_confidence_intervals ──────────────────────────────────────────

class TestBootstrapCI:

    def test_returns_two_values(self, reg_noisy):
        x, y = reg_noisy
        result = bootstrap_confidence_intervals(x, y, num_bootstrap=100)
        assert len(result) == 2

    def test_lower_less_than_upper(self, reg_noisy):
        x, y = reg_noisy
        lower, upper = bootstrap_confidence_intervals(x, y, num_bootstrap=100)
        assert lower < upper

    def test_perfect_data_ci_contains_1(self, reg_perfect):
        """완벽한 y=x 관계에서 CI는 slope=1을 포함해야 함."""
        x, y = reg_perfect
        lower, upper = bootstrap_confidence_intervals(x, y, num_bootstrap=200)
        assert lower <= 1.0 <= upper

    def test_returns_floats(self, reg_noisy):
        x, y = reg_noisy
        lower, upper = bootstrap_confidence_intervals(x, y, num_bootstrap=50)
        assert isinstance(lower, float)
        assert isinstance(upper, float)
