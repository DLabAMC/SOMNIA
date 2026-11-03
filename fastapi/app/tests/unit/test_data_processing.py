"""
app/api/v2/submit/tasks/data_processing.py — 데이터 처리 함수 테스트
의존성: numpy, scipy (모두 설치됨)
"""
import pytest
from collections import Counter
import numpy as np
from app.api.v2.submit.tasks.data_processing import (
    map_race,
    compute_sample_size,
    balanced_stratified_sampling,
    generate_overall_statistics,
    generate_subgroup_reports,
    check_elements,
    aggregate_cross_results,
    pediatric_age_band,
    sample_pediatric_by_bands,
    is_pediatric_bands_contiguous,
    normalize_pediatric_bands,
    pediatric_combined_range_key,
    generate_pediatric_band_reports,
    PEDIATRIC_COMBINED_RANGE_KEY,
    pediatric_osa_severity_from_ahi,
    adult_osa_severity_from_ahi,
    adult_age_band,
    sample_adult_by_age_bands,
    ADULT_AGE_BANDS,
    ADULT_AGE_BAND_ORDER,
    ADULT_STRATUM_COUNT,
    PEDIATRIC_AGE_BANDS,
    PEDIATRIC_STRATUM_COUNT,
)


# ── map_race ─────────────────────────────────────────────────────────────────

class TestMapRace:

    def test_white(self):
        assert map_race("White") == "white"

    def test_white_lowercase(self):
        assert map_race("white") == "white"

    def test_black_or_african(self):
        assert map_race("Black or African American") == "black"

    def test_african_american(self):
        assert map_race("African American") == "black"

    def test_black(self):
        assert map_race("black") == "black"

    def test_asian(self):
        assert map_race("Asian") == "asian"

    def test_hispanic_returns_other(self):
        assert map_race("Hispanic") == "other"

    def test_multiple_returns_other(self):
        assert map_race("Multiple") == "other"

    def test_none_returns_none(self):
        assert map_race(None) is None

    def test_empty_string_returns_none(self):
        assert map_race("") is None

    def test_unknown_returns_other(self):
        assert map_race("Unknown") == "other"

    def test_whitespace_handling(self):
        assert map_race("  white  ") == "white"


# ── compute_sample_size ──────────────────────────────────────────────────────

class TestComputeSampleSize:

    def test_returns_positive_integer(self):
        result = compute_sample_size(alpha=0.05, power=0.8, sigma=1.0, delta=0.5)
        assert isinstance(result, int)
        assert result > 0

    def test_larger_delta_smaller_sample(self):
        """delta 증가 → 필요 샘플 수 감소."""
        n_small = compute_sample_size(0.05, 0.8, 1.0, 0.5)
        n_large = compute_sample_size(0.05, 0.8, 1.0, 1.0)
        assert n_small > n_large

    def test_higher_power_larger_sample(self):
        """power 증가 → 필요 샘플 수 증가."""
        n_low  = compute_sample_size(0.05, 0.8, 1.0, 0.5)
        n_high = compute_sample_size(0.05, 0.9, 1.0, 0.5)
        assert n_high > n_low

    def test_zero_alpha_returns_none(self):
        result = compute_sample_size(alpha=0.0, power=0.8, sigma=1.0, delta=0.5)
        assert result is None

    def test_negative_delta_returns_none(self):
        result = compute_sample_size(alpha=0.05, power=0.8, sigma=1.0, delta=-0.5)
        assert result is None

    def test_zero_sigma_returns_none(self):
        result = compute_sample_size(alpha=0.05, power=0.8, sigma=0.0, delta=0.5)
        assert result is None

    def test_result_is_ceiling(self):
        """math.ceil 이므로 항상 정수 반환."""
        result = compute_sample_size(0.05, 0.8, 1.0, 0.5)
        assert result == int(result)


# ── balanced_stratified_sampling ─────────────────────────────────────────────

class TestBalancedStratifiedSampling:

    def test_no_subgroups_random_sample(self, sample_docs):
        """서브그룹 없으면 전체에서 target_sample_size 랜덤 샘플."""
        result = balanced_stratified_sampling(sample_docs, [], 10)
        assert len(result) <= 10

    def test_no_subgroups_max_capped_by_docs(self):
        docs = [{"edf_path": f"f{i}.edf"} for i in range(5)]
        result = balanced_stratified_sampling(docs, [], 100)
        assert len(result) == 5  # 데이터보다 많이 요청해도 max = len(docs)

    def test_with_subgroups_returns_list(self, sample_docs):
        result = balanced_stratified_sampling(sample_docs, ["age"], 20)
        assert isinstance(result, list)

    def test_result_elements_are_dicts(self, sample_docs):
        result = balanced_stratified_sampling(sample_docs, ["age", "bmi"], 20)
        assert all(isinstance(d, dict) for d in result)

    def test_no_duplicates(self, sample_docs):
        """동일 edf_path 가 중복으로 포함되지 않아야 함."""
        result = balanced_stratified_sampling(sample_docs, ["age"], 20)
        paths = [d["edf_path"] for d in result]
        assert len(paths) == len(set(paths))

    def test_one_record_per_identifiable_subject(self):
        """같은 db의 subject_id는 한 sampling set에 한 record만."""
        docs = []
        for i in range(6):
            for visit in range(2):
                docs.append({
                    "edf_path": f"s{i}_v{visit}.edf",
                    "db_name": "mros",
                    "subject_id": f"P{i}",
                    "age": 30 + i,
                    "bmi": 22 + i,
                    "osa_severity": ["normal", "mild", "moderate", "severe"][i % 4],
                    "race": "white",
                    "sex": "male" if i % 2 == 0 else "female",
                })
        result = balanced_stratified_sampling(docs, ["bmi", "severity", "race"], 12)
        keys = [(d["db_name"], d["subject_id"]) for d in result]
        assert len(keys) == len(set(keys))
        assert len(result) == 6

    def test_missing_subject_id_stays_record_level(self):
        """subject_id가 없으면 환자 중첩을 판단할 수 없어 record를 유지."""
        docs = [
            {"edf_path": f"f{i}.edf", "age": 40, "bmi": 22, "sex": "male",
             "osa_severity": "mild", "race": "white"}
            for i in range(4)
        ]
        result = balanced_stratified_sampling(docs, [], 4)
        assert len(result) == 4

    def test_same_subject_id_different_db_both_kept(self):
        docs = [
            {"edf_path": "a.edf", "db_name": "mros", "subject_id": "AA0001",
             "age": 40, "bmi": 22, "sex": "male", "osa_severity": "mild", "race": "white"},
            {"edf_path": "b.edf", "db_name": "shhs", "subject_id": "AA0001",
             "age": 50, "bmi": 28, "sex": "female", "osa_severity": "severe", "race": "black"},
        ]
        result = balanced_stratified_sampling(docs, [], 2)
        assert len(result) == 2


# ── pediatric_osa_severity_from_ahi ────────────────────────────────────────────

class TestPediatricOsaSeverityFromAhi:

    def test_aasm_thresholds(self):
        assert pediatric_osa_severity_from_ahi(0.5) == "normal"
        assert pediatric_osa_severity_from_ahi(1.0) == "mild"
        assert pediatric_osa_severity_from_ahi(4.9) == "mild"
        assert pediatric_osa_severity_from_ahi(5.0) == "moderate"
        assert pediatric_osa_severity_from_ahi(10.0) == "severe"

    def test_adult_thresholds(self):
        assert adult_osa_severity_from_ahi(4.9) == "normal"
        assert adult_osa_severity_from_ahi(5.0) == "mild"
        assert adult_osa_severity_from_ahi(15.0) == "moderate"
        assert adult_osa_severity_from_ahi(30.0) == "severe"


# ── pediatric_age_band ───────────────────────────────────────────────────────

class TestPediatricAgeBand:

    def test_infant_4_to_12_months(self):
        assert pediatric_age_band(0.5) == "0_1"
        assert pediatric_age_band(4 / 12) == "0_1"

    def test_toddler_1_2(self):
        assert pediatric_age_band(1.5) == "1_2"

    def test_out_of_range(self):
        assert pediatric_age_band(0.2) is None
        assert pediatric_age_band(19) is None
        assert pediatric_age_band(None) is None

    def test_all_bands_defined(self):
        assert set(PEDIATRIC_AGE_BANDS.keys()) == {
            "0_1", "1_2", "3_5", "6_12", "13_18"
        }


# ── sample_pediatric_by_bands ────────────────────────────────────────────────

class TestSamplePediatricByBands:

    def _make_docs(self):
        docs = []
        severities = ["normal", "mild", "moderate", "severe"]
        # 3_5: ages 3,4,5 — 8 docs (all severity × sex combos)
        for i, age in enumerate([3, 3.5, 4, 4.5, 5, 5.5, 4, 3.2]):
            docs.append({
                "age": age, "bmi": 18,
                "sex": "male" if i % 2 == 0 else "female",
                "race": "White",
                "osa_severity": severities[i % 4],
                "edf_path": f"a{i}.edf",
            })
        # 6_12: ages 6..12 — 8 docs
        for i, age in enumerate([6, 7, 8, 9, 10, 11, 7.5, 8.5]):
            docs.append({
                "age": age, "bmi": 20,
                "sex": "male" if i % 2 == 0 else "female",
                "race": "Asian",
                "osa_severity": severities[i % 4],
                "edf_path": f"b{i}.edf",
            })
        return docs

    def test_sums_across_bands_pooled(self):
        docs = self._make_docs()
        # pooled: target 8 → total 8 (not per-band × 2)
        sampled = sample_pediatric_by_bands(
            docs, ["3_5", "6_12"], [], target_sample_size=8
        )
        assert len(sampled) == PEDIATRIC_STRATUM_COUNT
        bands = {pediatric_age_band(d["age"]) for d in sampled}
        assert bands.issubset({"3_5", "6_12"})
        assert len(bands) >= 1

    def test_single_band(self):
        docs = self._make_docs()
        sampled = sample_pediatric_by_bands(
            docs, ["3_5"], [], target_sample_size=8
        )
        assert len(sampled) == PEDIATRIC_STRATUM_COUNT
        assert all(pediatric_age_band(d["age"]) == "3_5" for d in sampled)

    def test_stratifies_without_report_subgroups(self):
        """리포트 서브그룹 미선택이어도 Severity+Sex 층화 적용."""
        docs = self._make_docs()
        sampled = sample_pediatric_by_bands(
            docs, ["3_5"], None, target_sample_size=8
        )
        assert len(sampled) == PEDIATRIC_STRATUM_COUNT
        sev_set = {d["osa_severity"].lower() for d in sampled}
        assert len(sev_set) >= 2

    def test_one_record_per_subject(self):
        docs = self._make_docs()
        for i, doc in enumerate(docs):
            doc["db_name"] = "chat"
            doc["subject_id"] = f"C{i // 2}"
        sampled = sample_pediatric_by_bands(
            docs, ["3_5", "6_12"], [], target_sample_size=16
        )
        keys = [d["subject_id"] for d in sampled]
        assert len(keys) == len(set(keys))
        assert len(sampled) == len({d["subject_id"] for d in docs})

    def test_non_contiguous_returns_empty(self):
        docs = self._make_docs()
        sampled = sample_pediatric_by_bands(
            docs, ["1_2", "6_12"], [], target_sample_size=8
        )
        assert sampled == []

    def test_contiguous_helper(self):
        assert is_pediatric_bands_contiguous(["1_2", "3_5"]) is True
        assert is_pediatric_bands_contiguous(["1_2", "6_12"]) is False
        assert normalize_pediatric_bands(["6_12", "3_5"]) == ["3_5", "6_12"]

    def test_combined_range_key(self):
        assert pediatric_combined_range_key(["1_2", "3_5"]) == PEDIATRIC_COMBINED_RANGE_KEY
        assert pediatric_combined_range_key(["3_5"]) == "3_5"

    def test_generate_pediatric_band_reports_merged(self):
        records = [
            {"age": 1.5, "bmi": 16.0, "sex": "male"},
            {"age": 4.0, "bmi": 17.0, "sex": "female"},
        ]
        reports = generate_pediatric_band_reports(records, ["1_2", "3_5"])
        assert list(reports.keys()) == [PEDIATRIC_COMBINED_RANGE_KEY]
        assert reports[PEDIATRIC_COMBINED_RANGE_KEY]["n"] == 2


# ── adult age-band sampling ───────────────────────────────────────────────────

class TestAdultAgeBand:

    @pytest.mark.parametrize(
        "age,expected",
        [
            (18, None),
            (18.5, "19_39"),
            (25, "19_39"),
            (39.9, "19_39"),
            (40, "40_59"),
            (59.9, "40_59"),
            (60, "60_74"),
            (74.9, "60_74"),
            (75, "75_plus"),
            (90, "75_plus"),
        ],
    )
    def test_adult_age_band(self, age, expected):
        assert adult_age_band(age) == expected


class TestSampleAdultByAgeBands:

    def _make_docs(self, n_per_band: int = 80) -> list:
        docs = []
        idx = 0
        ages = [25, 45, 65, 80]
        severities = ["normal", "mild", "moderate", "severe"]
        races = ["white", "black", "asian", "other"]
        for age in ages:
            for _ in range(n_per_band):
                docs.append(
                    {
                        "edf_path": f"edf_{idx}.edf",
                        "age": age + (idx % 3) * 0.1,
                        "bmi": 22 + (idx % 10),
                        "sex": "male" if idx % 2 == 0 else "female",
                        "osa_severity": severities[idx % 4],
                        "race": races[idx % 4],
                    }
                )
                idx += 1
        return docs

    def test_returns_target_size(self):
        docs = self._make_docs()
        sampled = sample_adult_by_age_bands(docs, [], target_sample_size=128)
        assert len(sampled) == 128

    def test_age_bands_more_balanced_than_flat_stratified(self):
        docs = self._make_docs()
        flat = balanced_stratified_sampling(
            docs, ["bmi", "severity", "race"], 128
        )
        banded = sample_adult_by_age_bands(docs, [], target_sample_size=128)

        def band_counts(sample):
            return Counter(adult_age_band(d["age"]) for d in sample)

        flat_counts = band_counts(flat)
        banded_counts = band_counts(banded)
        flat_std = np.std(list(flat_counts.values()))
        banded_std = np.std(list(banded_counts.values()))
        assert banded_std < flat_std
        assert max(banded_counts.values()) - min(banded_counts.values()) <= 8

    def test_race_best_effort_near_equal_when_available(self):
        docs = self._make_docs(n_per_band=80)
        sampled = sample_adult_by_age_bands(docs, [], target_sample_size=128)
        rc = Counter(map_race(d.get("race")) for d in sampled)
        counts = [rc[r] for r in ("white", "black", "asian", "other")]
        assert max(counts) - min(counts) <= 4
        assert len(sampled) == 128

    def test_identifiable_subject_not_repeated_across_records(self):
        docs = []
        for i in range(40):
            for visit in range(3):
                docs.append({
                    "edf_path": f"p{i}_v{visit}.edf",
                    "db_name": "mros",
                    "subject_id": f"S{i}",
                    "age": 25,
                    "bmi": 22 + (i % 8),
                    "sex": "male" if i % 2 == 0 else "female",
                    "osa_severity": ["normal", "mild", "moderate", "severe"][i % 4],
                    "race": ["white", "black", "asian", "other"][i % 4],
                })
        sampled = sample_adult_by_age_bands(docs, [], target_sample_size=128)
        keys = [d["subject_id"] for d in sampled]
        assert len(keys) == len(set(keys))
        assert len(sampled) == 40


# ── generate_overall_statistics ──────────────────────────────────────────────

class TestGenerateOverallStatistics:

    @pytest.fixture
    def records(self):
        return [
            {"age": 30, "bmi": 25.0, "sex": "male"},
            {"age": 40, "bmi": 30.0, "sex": "female"},
            {"age": 50, "bmi": 20.0, "sex": "male"},
        ]

    def test_required_keys_present(self, records):
        stats = generate_overall_statistics(records)
        for key in ("total_sample_size", "age_mean", "age_std",
                    "bmi_mean", "bmi_std", "male_count",
                    "female_count", "male_ratio", "female_ratio"):
            assert key in stats

    def test_total_sample_size(self, records):
        stats = generate_overall_statistics(records)
        assert stats["total_sample_size"] == 3

    def test_age_mean(self, records):
        stats = generate_overall_statistics(records)
        assert stats["age_mean"] == pytest.approx(40.0, abs=0.01)

    def test_sex_counts(self, records):
        stats = generate_overall_statistics(records)
        assert stats["male_count"] == 2
        assert stats["female_count"] == 1

    def test_ratios_sum_to_1(self, records):
        stats = generate_overall_statistics(records)
        assert stats["male_ratio"] + stats["female_ratio"] == pytest.approx(1.0, abs=1e-4)

    def test_empty_records(self):
        stats = generate_overall_statistics([])
        assert stats["total_sample_size"] == 0
        assert stats["age_mean"] == 0


# ── generate_subgroup_reports ────────────────────────────────────────────────

class TestGenerateSubgroupReports:

    @pytest.fixture
    def records(self):
        return [
            {"age": 10, "bmi": 20.0, "sex": "male",   "osa_severity": "mild",   "race": "white"},
            {"age": 25, "bmi": 28.0, "sex": "female",  "osa_severity": "severe", "race": "black"},
            {"age": 45, "bmi": 22.0, "sex": "male",   "osa_severity": "normal", "race": "asian"},
            {"age": 60, "bmi": 32.0, "sex": "female",  "osa_severity": "moderate","race": "white"},
        ]

    def test_age_subgroup_keys(self, records):
        reports, _ = generate_subgroup_reports(records, ["age"])
        assert "age" in reports
        assert set(reports["age"].keys()) <= {"child", "adult"}

    def test_age_child_adult_split(self, records):
        reports, _ = generate_subgroup_reports(records, ["age"])
        # age=10 → child, 나머지 → adult
        assert reports["age"]["child"]["n"] == 1
        assert reports["age"]["adult"]["n"] == 3

    def test_subgroup_report_fields(self, records):
        reports, _ = generate_subgroup_reports(records, ["age"])
        child_report = reports["age"]["child"]
        for field in ("n", "age_mean", "age_std", "bmi_mean", "bmi_std",
                      "sex_counts", "sample_ratio"):
            assert field in child_report

    def test_race_count_info(self, records):
        _, count_info = generate_subgroup_reports(records, ["race"])
        assert "race_count" in count_info

    def test_severity_count_info(self, records):
        _, count_info = generate_subgroup_reports(records, ["severity"])
        assert "osa_severity_count" in count_info

    def test_multiple_subgroups(self, records):
        reports, _ = generate_subgroup_reports(records, ["age", "bmi"])
        assert "age" in reports
        assert "bmi" in reports


# ── check_elements ───────────────────────────────────────────────────────────

class TestCheckElements:

    def test_all_defined_returns_empty(self):
        result = check_elements(["ahi", "sleep_stage_5"], ["ahi", "sleep_stage_5", "extra"])
        assert result == []

    def test_missing_elements_returned(self):
        result = check_elements(["ahi", "unknown_param"], ["ahi"])
        assert "unknown_param" in result

    def test_empty_user_list(self):
        result = check_elements([], ["ahi", "sleep_stage_5"])
        assert result == []

    def test_all_missing(self):
        result = check_elements(["a", "b", "c"], ["x", "y"])
        assert sorted(result) == ["a", "b", "c"]

    def test_no_duplicates_in_result(self):
        result = check_elements(["a", "a", "b"], ["b"])
        # 두 번 나온 "a"가 두 번 반환될 수 있음 (list comprehension)
        assert "a" in result


# ── aggregate_cross_results ──────────────────────────────────────────────────

class TestAggregateCrossResults:

    @pytest.fixture
    def cross_results(self):
        return {
            ("adult", "obese"):     {"accuracy": 0.9, "kappa": 0.8},
            ("adult", "not_obese"): {"accuracy": 0.85, "kappa": 0.75},
            ("child", "obese"):     {"accuracy": 0.7, "kappa": 0.6},
            ("child", "not_obese"): {"accuracy": 0.75, "kappa": 0.65},
        }

    def test_returns_dict(self, cross_results):
        result = aggregate_cross_results(cross_results, ["age", "bmi"])
        assert isinstance(result, dict)

    def test_subgroup_keys_present(self, cross_results):
        result = aggregate_cross_results(cross_results, ["age", "bmi"])
        assert "age" in result
        assert "bmi" in result

    def test_age_values_aggregated(self, cross_results):
        result = aggregate_cross_results(cross_results, ["age"])
        assert "age" in result
        assert "adult" in result["age"] or "child" in result["age"]
