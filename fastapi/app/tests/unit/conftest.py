"""
공통 fixtures 및 설정.
- DB, Redis, RQ 등 외부 의존성 없이 실행 가능하도록 모킹 제공
"""
import os

os.environ.setdefault("SECRET_KEY", "pytest-secret-key")
os.environ.setdefault("REDIS_PASSWORD", "pytest-redis-password")

import pytest
import numpy as np


# ── 수면 단계 분류 fixture ──────────────────────────────────────────────────

@pytest.fixture
def perfect_5class():
    """5클래스(0-4) 완벽 예측 데이터."""
    labels = [0, 1, 2, 3, 4, 0, 1, 2, 3, 4]
    return labels, labels[:]

@pytest.fixture
def noisy_5class():
    """5클래스 일부 오분류 데이터."""
    answer = [0, 0, 1, 1, 2, 2, 3, 3, 4, 4]
    pred   = [0, 1, 1, 2, 2, 3, 3, 4, 4, 0]  # 5개 오분류
    return answer, pred

@pytest.fixture
def regression_data():
    """회귀 지표용 numpy 배열 (완벽 선형 관계 y=x)."""
    x = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0])
    return x, x.copy()

@pytest.fixture
def regression_data_noisy():
    """약간의 노이즈가 있는 회귀 데이터."""
    x = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0])
    y = x + np.array([0.1, -0.1, 0.2, -0.2, 0.1, 0.0, -0.1, 0.2, -0.1, 0.1])
    return x, y

@pytest.fixture
def sample_docs():
    """balanced_stratified_sampling 용 간단한 도큐먼트 목록."""
    base = []
    for i in range(60):
        base.append({
            "edf_path": f"file_{i}.edf",
            "age": 30 + (i % 40),
            "bmi": 22 + (i % 10),
            "osa_severity": ["normal", "mild", "moderate", "severe"][i % 4],
            "race": ["white", "black", "asian", "hispanic"][i % 4],
            "sex": "male" if i % 2 == 0 else "female",
        })
    return base
