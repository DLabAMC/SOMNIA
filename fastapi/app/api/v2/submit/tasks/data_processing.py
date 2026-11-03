import os
import math
import logging
import numpy as np
from scipy.stats import norm
from collections import defaultdict
from typing import Optional
import json
import ast

logger = logging.getLogger(__name__)

# 서브그룹별 가능한 값들 정의
VALUES_MAP = {
    "age": ["adult", "child"],
    "bmi": ["obese", "not_obese"],
    "severity": ["normal", "mild", "moderate", "severe"],
    "race": ["white", "black", "asian", "other"],
}

# 성인 샘플링 층화 축 — UI 서브그룹(리포트) 선택과 무관하게 항상 적용
ADULT_SAMPLING_SUBGROUPS = ["bmi", "severity", "race"]
ADULT_STRATUM_COUNT = (
    len(VALUES_MAP["bmi"])
    * len(VALUES_MAP["severity"])
    * len(VALUES_MAP["race"])
    * 2  # sex
)

# 성인(>18) 연령대 — N=128을 구간별 균등 배분 후 구간 내 BMI/Severity/Race+Sex 층화
ADULT_AGE_BANDS = {
    "19_39": (19, 40),
    "40_59": (40, 60),
    "60_74": (60, 75),
    "75_plus": (75, 200),
}
ADULT_AGE_BAND_ORDER = list(ADULT_AGE_BANDS.keys())
ADULT_AGE_BAND_COUNT = len(ADULT_AGE_BAND_ORDER)

# 소아 샘플링 층화 축 — 선택 연령 구간 내 OSA Severity + Sex (리포트 서브그룹 선택과 무관)
PEDIATRIC_SAMPLING_SUBGROUPS = ["severity"]
PEDIATRIC_STRATUM_COUNT = len(VALUES_MAP["severity"]) * 2  # 4 × 2 = 8

# 18세 이하 연령 그룹 (5구간)
INFANT_MIN_AGE_YEARS = 4 / 12  # 4개월

PEDIATRIC_AGE_BANDS = {
    "0_1": (INFANT_MIN_AGE_YEARS, 1),  # 4~12개월
    "1_2": (1, 3),      # 1세 이상 ~ 3세 미만
    "3_5": (3, 6),
    "6_12": (6, 13),
    "13_18": (13, 19),  # 13세 이상 ~ 19세 미만 (13~18세 포함)
}

PEDIATRIC_BAND_ORDER = list(PEDIATRIC_AGE_BANDS.keys())


def is_pediatric_bands_contiguous(bands: Optional[list]) -> bool:
    """연령대 키가 PEDIATRIC_BAND_ORDER 상 연속 구간인지 확인."""
    if not bands:
        return False
    indices = sorted(
        PEDIATRIC_BAND_ORDER.index(b)
        for b in bands
        if b in PEDIATRIC_AGE_BANDS
    )
    if len(indices) != len(set(bands)):
        return False
    return indices[-1] - indices[0] + 1 == len(indices)


def normalize_pediatric_bands(bands: Optional[list]) -> list:
    """정렬된 연령대 키 목록 (순서 고정)."""
    allowed = set(bands or [])
    return [b for b in PEDIATRIC_BAND_ORDER if b in allowed]


PEDIATRIC_COMBINED_RANGE_KEY = "range"


def pediatric_combined_range_key(bands: Optional[list]) -> str:
    """리포트·성능 결과용 키 — 연속 다중 연령대는 단일 range로 통합."""
    normalized = normalize_pediatric_bands(bands)
    if len(normalized) <= 1:
        return normalized[0] if normalized else PEDIATRIC_COMBINED_RANGE_KEY
    return PEDIATRIC_COMBINED_RANGE_KEY

PEDIATRIC_AGE_BAND_LABELS = {
    "0_1": "4~12개월 영아",
    "1_2": "1~2세 유아",
    "3_5": "3~5세 유아",
    "6_12": "6~12세 아동",
    "13_18": "13~18세 청소년",
}

# OSA severity (AHI) — 성인 vs 소아·청소년(≤18) 기준
# 성인: normal AHI<5 | mild 5–14.99 | moderate 15–29.99 | severe ≥30
# 소아 AASM: normal AHI<1 | mild 1–4.99 | moderate 5–9.99 | severe ≥10
# DB(answers)의 osa_severity는 소아(≤18)는 소아 AASM, 성인(>18)은 원본/성인 기준 유지.


def pediatric_osa_severity_from_ahi(ahi) -> Optional[str]:
    """소아·청소년(≤18) AASM OSA severity from AHI."""
    if not is_real_number(ahi):
        return None
    a = float(ahi)
    if a < 1:
        return "normal"
    if a < 5:
        return "mild"
    if a < 10:
        return "moderate"
    return "severe"


def adult_osa_severity_from_ahi(ahi) -> Optional[str]:
    """성인(>18) OSA severity from AHI (참고용)."""
    if not is_real_number(ahi):
        return None
    a = float(ahi)
    if a < 5:
        return "normal"
    if a < 15:
        return "mild"
    if a < 30:
        return "moderate"
    return "severe"

def map_race(raw_race):
    """
    DB Race 값을 표준 Race 그룹으로 매핑:
    - white → white
    - black or african american → black
    - asian → asian
    - 그 외 (hispanic, multiple 등) → other
    - null / 빈 값 → None (other에 포함하지 않음)
    """
    if not raw_race:
        return None

    r = raw_race.lower().strip().replace(" ", "_")

    if "not_reported" in r:
        return None

    if "white" in r:
        return "white"
    elif "black" in r or "african" in r:
        return "black"
    elif "asian" in r:
        return "asian"
    else:
        return "other"


def is_real_number(x):
    """int/float 허용; bool은 제외(Python에서 bool은 int 서브클래스)."""
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def subgroup_age_label(rec):
    """Mongo age가 null이거나 숫자가 아니면 'unknown' (성능 분석에서 None 비교 방지)."""
    a = rec.get("age") if isinstance(rec, dict) else None
    if not is_real_number(a):
        return "unknown"
    return "child" if a <= 18 else "adult"


def subgroup_bmi_label(rec):
    """Mongo bmi가 null이거나 숫자가 아니면 'unknown'."""
    b = rec.get("bmi") if isinstance(rec, dict) else None
    if not is_real_number(b):
        return "unknown"
    return "obese" if b >= 25 else "not_obese"


def pediatric_age_band(age) -> Optional[str]:
    """18세 이하 연령을 PEDIATRIC_AGE_BANDS 구간으로 분류."""
    if not is_real_number(age) or age > 18:
        return None
    for band_id, (lo, hi) in PEDIATRIC_AGE_BANDS.items():
        if lo <= age < hi:
            return band_id
    return None


def adult_age_band(age) -> Optional[str]:
    """18세 초과 연령을 ADULT_AGE_BANDS 구간으로 분류."""
    if not is_real_number(age) or age <= 18:
        return None
    a = float(age)
    if a < 19:
        return "19_39"
    for band_id, (lo, hi) in ADULT_AGE_BANDS.items():
        if lo <= a < hi:
            return band_id
    if a >= ADULT_AGE_BANDS["75_plus"][0]:
        return "75_plus"
    return None


def count_pediatric_age_bands(docs: list) -> dict:
    """answers 등 레코드 목록에서 연령대별 건수 집계."""
    counts = {band_id: 0 for band_id in PEDIATRIC_AGE_BANDS}
    for doc in docs:
        band = pediatric_age_band(doc.get("age"))
        if band:
            counts[band] += 1
    return counts


def filter_docs_by_age_cohort(
    docs: list,
    age_cohort: str = "adult",
    pediatric_age_bands: Optional[list] = None,
) -> list:
    """
    age_cohort: 'adult' (>18) | 'pediatric' (<=18, 선택 연령대만)
    """
    cohort = (age_cohort or "adult").lower()
    if cohort == "pediatric":
        allowed = set(pediatric_age_bands or list(PEDIATRIC_AGE_BANDS.keys()))
        filtered = []
        for doc in docs:
            band = pediatric_age_band(doc.get("age"))
            if band and band in allowed:
                filtered.append(doc)
        return filtered
    # adult: 18세 초과만
    return [
        d for d in docs
        if is_real_number(d.get("age")) and d["age"] > 18
    ]


_UNIDENTIFIED_SUBJECT_IDS = {"", "none", "null", "nan", "unknown", "-"}


def _subject_key(doc) -> Optional[str]:
    """식별 가능한 환자 키. subject_id가 없으면 None (record 단위로 유지).

    같은 subject_id라도 DB가 다르면 다른 환자로 본다.
    """
    raw = doc.get("subject_id")
    if raw is None:
        return None
    sid = str(raw).strip()
    if sid.lower() in _UNIDENTIFIED_SUBJECT_IDS:
        return None
    db = doc.get("db_name")
    db_name = str(db).strip() if db is not None else ""
    if db_name:
        return f"{db_name}\x1f{sid}"
    return sid


def _sample_one_per_subject(docs, k: int, taken: set) -> list:
    """최대 k건. 식별 가능한 subject는 taken 및 이번 추출 안에서 한 건만."""
    import random

    if k <= 0 or not docs:
        return []
    by_subject: dict = defaultdict(list)
    unidentified = []
    for doc in docs:
        key = _subject_key(doc)
        if key is None:
            unidentified.append(doc)
        elif key not in taken:
            by_subject[key].append(doc)
    pool = list(unidentified)
    for records in by_subject.values():
        pool.append(random.choice(records))
    if not pool:
        return []
    chosen = random.sample(pool, min(k, len(pool)))
    for doc in chosen:
        key = _subject_key(doc)
        if key is not None:
            taken.add(key)
    return chosen


def _exclude_sampled(docs, sampled) -> list:
    """이미 뽑힌 edf와, 식별된 subject의 다른 record를 후보에서 제외."""
    sampled_edfs = {doc.get("edf_path") for doc in sampled}
    taken = {key for key in (_subject_key(doc) for doc in sampled) if key}
    remaining = []
    for doc in docs:
        if doc.get("edf_path") in sampled_edfs:
            continue
        key = _subject_key(doc)
        if key is not None and key in taken:
            continue
        remaining.append(doc)
    return remaining


def simple_random_sampling(docs, target_sample_size: int) -> list:
    """층화 없이 단순 무작위 추출 (소아 코호트용).

    subject_id로 환자를 구분할 수 있으면 한 세트에 한 record만 넣는다.
    """
    if not docs or target_sample_size <= 0:
        return []
    return _sample_one_per_subject(docs, target_sample_size, set())


def sample_pediatric_by_bands(
    docs: list,
    pediatric_age_bands: Optional[list],
    selected_subgroups: Optional[list],
    target_sample_size: int,
) -> list:
    """
    선택한 연속 연령 구간을 하나의 풀로 합쳐 target_sample_size만큼 샘플링.
    OSA Severity + Sex 층화 무작위 추출을 항상 적용한다.
    selected_subgroups는 리포트 분석 범위용(로깅)이며 샘플링 축에는 사용하지 않는다.
    """
    if target_sample_size <= 0:
        return []
    bands = normalize_pediatric_bands(pediatric_age_bands)
    if not bands:
        return []
    if not is_pediatric_bands_contiguous(bands):
        logger.warning(f"Non-contiguous pediatric bands ignored: {bands}")
        return []

    allowed = set(bands)
    pool = [d for d in docs if pediatric_age_band(d.get("age")) in allowed]
    if not pool:
        logger.warning(f"Pediatric pool empty for bands={bands}")
        return []

    sampled = balanced_stratified_sampling(
        pool, PEDIATRIC_SAMPLING_SUBGROUPS, target_sample_size
    )
    logger.info(
        f"Pediatric pooled sampling: bands={bands}, pool={len(pool)} → "
        f"sampled={len(sampled)} (target={target_sample_size}, "
        f"strata={PEDIATRIC_STRATUM_COUNT}, report_subgroups={selected_subgroups})"
    )
    return sampled


def _allocate_equal_quotas(
    bands: list,
    pool_sizes: dict,
    target_sample_size: int,
) -> dict:
    """키별 균등 quota; 풀 부족 quota는 여유가 있는 키로 재배분."""
    n_bands = len(bands)
    if n_bands == 0 or target_sample_size <= 0:
        return {}

    base = target_sample_size // n_bands
    remainder = target_sample_size % n_bands
    quotas = {
        band: base + (1 if i < remainder else 0)
        for i, band in enumerate(bands)
    }

    deficit = 0
    capped = {}
    for band in bands:
        avail = pool_sizes.get(band, 0)
        q = min(quotas[band], avail)
        deficit += quotas[band] - q
        capped[band] = q

    while deficit > 0:
        progress = False
        for band in bands:
            if capped[band] < pool_sizes.get(band, 0):
                capped[band] += 1
                deficit -= 1
                progress = True
                if deficit <= 0:
                    break
        if not progress:
            break
    return capped


# 연령대 균등 + Race/Sex/Severity/BMI 마진 greedy (동시 최대한 균등)


def sample_adult_by_age_bands(
    docs: list,
    selected_subgroups: Optional[list],
    target_sample_size: int,
) -> list:
    """
    성인 풀(>18) 샘플링 (최대한 균등):
    1) 연령대별로 목표 N을 균등 배분
    2) 각 연령대 안에서 Race / Sex / Severity / BMI 마진을
       greedy로 동시에 맞춤 (정확한 교차칸 강제 아님; 가용 범위 내 최대 균등)
    subject_id가 있는 환자는 한 sampling set에 record 하나만 넣는다.
    selected_subgroups는 리포트용 로깅.
    """
    import random

    if target_sample_size <= 0:
        return []

    bands = ADULT_AGE_BAND_ORDER
    by_band: dict[str, list] = defaultdict(list)
    for doc in docs:
        band = adult_age_band(doc.get("age"))
        if band:
            by_band[band].append(doc)

    pool_sizes = {band: len(by_band.get(band, [])) for band in bands}
    quotas = _allocate_equal_quotas(bands, pool_sizes, target_sample_size)

    race_keys = ["white", "black", "asian", "other"]
    sex_keys = ["male", "female"]
    sev_keys = list(VALUES_MAP["severity"])
    bmi_keys = list(VALUES_MAP["bmi"])

    def _labels(doc) -> dict:
        return {
            "race": map_race(doc.get("race")),
            "sex": _doc_stratification_key(doc, "sex"),
            "severity": _doc_stratification_key(doc, "severity"),
            "bmi": _doc_stratification_key(doc, "bmi"),
        }

    taken_subjects: set = set()

    def _greedy_margin_sample(band_docs: list, n: int) -> list:
        if n <= 0 or not band_docs:
            return []
        n = min(n, len(band_docs))
        remaining = list(band_docs)
        random.shuffle(remaining)

        targets = {
            "race": {k: n / len(race_keys) for k in race_keys},
            "sex": {k: n / len(sex_keys) for k in sex_keys},
            "severity": {k: n / len(sev_keys) for k in sev_keys},
            "bmi": {k: n / len(bmi_keys) for k in bmi_keys},
        }
        counts = {
            "race": {k: 0.0 for k in race_keys},
            "sex": {k: 0.0 for k in sex_keys},
            "severity": {k: 0.0 for k in sev_keys},
            "bmi": {k: 0.0 for k in bmi_keys},
        }
        sampled_local: list = []

        for _ in range(n):
            best_i = None
            best_score = None
            for i, doc in enumerate(remaining):
                subj = _subject_key(doc)
                if subj is not None and subj in taken_subjects:
                    continue
                lab = _labels(doc)
                score = 0.0
                for axis, key in lab.items():
                    if key not in targets[axis]:
                        continue
                    deficit = targets[axis][key] - counts[axis].get(key, 0.0)
                    score += deficit
                if best_score is None or score > best_score:
                    best_score = score
                    best_i = i
            if best_i is None:
                break
            doc = remaining.pop(best_i)
            sampled_local.append(doc)
            subj = _subject_key(doc)
            if subj is not None:
                taken_subjects.add(subj)
            lab = _labels(doc)
            for axis, key in lab.items():
                if key in counts[axis]:
                    counts[axis][key] += 1.0
        return sampled_local

    sampled: list = []
    for band in bands:
        band_docs = by_band.get(band, [])
        band_target = quotas.get(band, 0)
        if band_target <= 0 or not band_docs:
            continue
        sampled.extend(_greedy_margin_sample(band_docs, band_target))

    if len(sampled) < target_sample_size:
        needed = target_sample_size - len(sampled)
        remaining = _exclude_sampled(docs, sampled)
        if remaining:
            sampled.extend(_sample_one_per_subject(remaining, needed, taken_subjects))

    logger.info(
        f"Adult age-band greedy-margin sampling: pool={len(docs)} → "
        f"sampled={len(sampled)} (target={target_sample_size}, bands={bands}, "
        f"quotas={quotas}, margins=race/sex/severity/bmi, "
        f"report_subgroups={selected_subgroups})"
    )
    return sampled[:target_sample_size]



def compute_sample_size(alpha: float, power: float, sigma: float, delta: float) -> int:
    try:
        if any(param <= 0 for param in [alpha, power, sigma, delta]):
            raise ValueError("모든 입력값은 양수여야 합니다.")
        z_alpha = norm.ppf(1 - alpha)
        z_power = norm.ppf(power)
        numerator = (z_alpha + z_power) ** 2 * (sigma**2)
        denominator = delta**2
        return math.ceil(numerator / denominator)
    except Exception as e:
        logger.error(f"샘플 크기 계산 오류: {e}")
        return None

def _doc_stratification_key(doc, sg: str) -> str:
    if sg == "bmi":
        bmi_raw = doc.get("bmi")
        return (
            "obese"
            if isinstance(bmi_raw, (int, float)) and bmi_raw >= 25
            else "not_obese"
        )
    if sg == "severity":
        return doc.get("osa_severity", "unknown").lower()
    if sg == "race":
        raw = doc.get("race")
        return map_race(raw) if raw else None
    if sg == "sex":
        return doc.get("sex", "unknown").lower()
    return "unknown"


def _stratification_axes(selected_subgroups):
    """
    층화 축: selected_subgroups에 포함된 BMI/Severity/Race + Sex.
    성인 샘플링 호출 시 ADULT_SAMPLING_SUBGROUPS(3축 전체)를 넘긴다.
    Age는 상단 코호트(>18 / <=18) 선택으로 구분; 성인은 연령대 균등 배분은
    sample_adult_by_age_bands()에서 처리하고 여기서는 제외.
    """
    chosen = {sg.lower() for sg in (selected_subgroups or [])}
    chosen.discard("age")
    chosen.discard("age_group")
    axes = [sg for sg in ("bmi", "severity", "race") if sg in chosen]
    axes.append("sex")
    value_lists = []
    for sg in axes:
        if sg == "sex":
            value_lists.append(["male", "female"])
        else:
            value_lists.append(VALUES_MAP[sg])
    return axes, value_lists


def balanced_stratified_sampling(
    docs,
    selected_subgroups,
    target_sample_size,
    min_one_per_stratum: bool = True,
):
    """
    모든 가능한 서브그룹 조합을 미리 정의하고 균등하게 샘플링
    존재하지 않는 조합도 0개로 처리하여 완전한 균등 분배 보장
    성별도 포함하여 균등 분배
    subject_id가 있는 환자는 한 sampling set에 record 하나만 넣는다.
    """
    from collections import defaultdict
    from itertools import product

    taken_subjects: set = set()

    if not selected_subgroups:
        return _sample_one_per_subject(
            docs, min(target_sample_size, len(docs)), taken_subjects
        )

    axes, value_lists = _stratification_axes(selected_subgroups)
    all_possible_combinations = list(product(*value_lists))

    logger.info(f"층화 축: {axes}")
    logger.info(f"총 가능한 조합 수 (성별 포함): {len(all_possible_combinations)}")

    subgroup_combinations = defaultdict(list)
    for doc in docs:
        key = tuple(_doc_stratification_key(doc, sg) for sg in axes)
        subgroup_combinations[key].append(doc)

    available_combinations_count = len([k for k, v in subgroup_combinations.items() if v])
    logger.info(f"실제 데이터가 있는 조합 수: {available_combinations_count}")
    logger.info(f"데이터가 있는 조합들: {list(subgroup_combinations.keys())[:10]}...")

    total_combinations = len(all_possible_combinations)
    combos_with_data = [
        c for c in all_possible_combinations if subgroup_combinations.get(c)
    ]

    if (
        target_sample_size <= total_combinations
        and not min_one_per_stratum
    ):
        adjusted_target = min(target_sample_size, len(docs))
        if not combos_with_data:
            return _sample_one_per_subject(docs, adjusted_target, taken_subjects)

        n_avail = len(combos_with_data)
        base_per_combination = adjusted_target // n_avail
        remaining = adjusted_target % n_avail
        logger.info(
            f"부분 층화 전략: target={target_sample_size}, "
            f"available_strata={n_avail}, base={base_per_combination}, rem={remaining}"
        )

        sampled = []
        for i, combination in enumerate(combos_with_data):
            take = base_per_combination + (1 if i < remaining else 0)
            if take <= 0:
                continue
            group_docs = subgroup_combinations[combination]
            sampled.extend(_sample_one_per_subject(group_docs, take, taken_subjects))

        if len(sampled) < adjusted_target:
            needed = adjusted_target - len(sampled)
            remaining_docs = _exclude_sampled(docs, sampled)
            if remaining_docs:
                sampled.extend(
                    _sample_one_per_subject(remaining_docs, needed, taken_subjects)
                )

        logger.info(f"부분 층화 최종 샘플 수: {len(sampled)}")
        return sampled[:adjusted_target]

    if target_sample_size <= total_combinations:
        logger.info(
            f"낮은 샘플 수 전략: {target_sample_size}개 → {total_combinations}개로 증가하여 모든 조합에서 1개씩 샘플링"
        )
        base_per_combination = 1
        remaining = 0
        adjusted_target = total_combinations
    else:
        # 샘플 수가 높으면: 올림하여 균등 분배
        samples_per_combination = target_sample_size / total_combinations
        rounded_samples = math.ceil(samples_per_combination)
        logger.info(f"높은 샘플 수 전략: 조합당 {samples_per_combination:.2f}개 → 올림 {rounded_samples}개씩")
        base_per_combination = rounded_samples
        remaining = 0
        adjusted_target = target_sample_size
    
    logger.info(f"원본 목표 샘플 크기: {target_sample_size}")
    logger.info(f"조정된 목표 샘플 크기: {adjusted_target}")
    logger.info(f"각 조합당 기본 샘플 수: {base_per_combination}")
    logger.info(f"추가 샘플이 필요한 조합 수: {remaining}")
    
    sampled = []
    available_combinations = []
    
    # 1차: 모든 조합에서 균등하게 샘플링
    for combination in all_possible_combinations:
        take = base_per_combination
        if remaining > 0:
            take += 1
            remaining -= 1
        
        # 해당 조합의 데이터가 있으면 샘플링
        group_docs = subgroup_combinations.get(combination, [])
        if group_docs and take > 0:
            drawn = _sample_one_per_subject(group_docs, take, taken_subjects)
            if drawn:
                sampled.extend(drawn)
                available_combinations.append(combination)
    
    logger.info(f"1차 샘플링 결과: {len(sampled)}개")
    logger.info(f"1차에서 샘플링한 조합 수: {len(available_combinations)}")
    
    # 성별 분포 확인
    male_count = sum(1 for doc in sampled if doc.get("sex", "").lower() == "male")
    female_count = sum(1 for doc in sampled if doc.get("sex", "").lower() == "female")
    logger.info(f"1차 샘플링 후 성별 분포: 남성 {male_count}명, 여성 {female_count}명")
    
    # 2차: 목표 샘플 수에 도달하지 못한 경우 추가 샘플링
    if len(sampled) < adjusted_target:
        needed = adjusted_target - len(sampled)
        logger.info(f"1차 샘플링 후 {len(sampled)}개, 추가로 {needed}개 필요")
        
        # 사용 가능한 모든 데이터에서 추가 샘플링
        all_available_docs = []
        for combination in available_combinations:
            group_docs = subgroup_combinations.get(combination, [])
            all_available_docs.extend(_exclude_sampled(group_docs, sampled))
        
        logger.info(f"2차에서 사용 가능한 데이터 수: {len(all_available_docs)}")
        
        if all_available_docs:
            before = len(sampled)
            sampled.extend(
                _sample_one_per_subject(all_available_docs, needed, taken_subjects)
            )
            logger.info(f"추가 샘플링: {len(sampled) - before}개")
        
        # 여전히 부족한 경우 전체에서 랜덤 샘플링
        if len(sampled) < adjusted_target:
            final_needed = adjusted_target - len(sampled)
            remaining_all_docs = _exclude_sampled(docs, sampled)
            
            logger.info(f"3차에서 사용 가능한 데이터 수: {len(remaining_all_docs)}")
            
            if remaining_all_docs:
                before = len(sampled)
                sampled.extend(
                    _sample_one_per_subject(
                        remaining_all_docs, final_needed, taken_subjects
                    )
                )
                logger.info(f"최종 랜덤 샘플링: {len(sampled) - before}개")
    
    # 최종 성별 분포 확인
    final_male_count = sum(1 for doc in sampled if doc.get("sex", "").lower() == "male")
    final_female_count = sum(1 for doc in sampled if doc.get("sex", "").lower() == "female")
    logger.info(f"최종 성별 분포: 남성 {final_male_count}명, 여성 {final_female_count}명")
    
    logger.info(f"최종 샘플링 결과: {len(sampled)}개")
    # 조정된 목표 크기만큼 반환 (올림된 크기)
    logger.info(f"반환할 샘플 크기: {adjusted_target}개 (원본 목표: {target_sample_size}개)")
    return sampled[:adjusted_target]

def generate_overall_statistics(records):
    ages = [r["age"] for r in records if is_real_number(r.get("age"))]
    bmis = [r["bmi"] for r in records if is_real_number(r.get("bmi"))]
    sexes = [r.get("sex", "Unknown") for r in records]

    male = sum(1 for s in sexes if s.lower() == "male")
    female = sum(1 for s in sexes if s.lower() == "female")
    total = len(records)

    return {
        "total_sample_size": total,
        "age_mean": round(np.mean(ages), 2) if ages else 0,
        "age_std": round(np.std(ages), 2) if ages else 0,
        "bmi_mean": round(np.mean(bmis), 2) if bmis else 0,
        "bmi_std": round(np.std(bmis), 2) if bmis else 0,
        "male_count": male,
        "female_count": female,
        "male_ratio": round(male / total, 4) if total > 0 else 0,
        "female_ratio": round(female / total, 4) if total > 0 else 0,
    }

def generate_subgroup_reports(sampled_records, selected_subgroups):
    final_reports = {}
    count_info = {}

    for subgroup in selected_subgroups:
        grouped = defaultdict(list)
        for rec in sampled_records:
            if subgroup.lower() in ("age", "age_group"):
                key = subgroup_age_label(rec)
            elif subgroup.lower() in ("bmi", "bmi_group"):
                key = subgroup_bmi_label(rec)
            elif subgroup.lower() in ("severity", "ahi_group"):
                sv = rec.get("osa_severity", "unknown")
                key = sv.lower() if isinstance(sv, str) and sv.strip() else "unknown"
            elif subgroup.lower() == "race":
                raw = rec.get("race")
                if not raw:
                    continue
                key = map_race(raw)
            elif subgroup.lower() == "sex":
                sex_val = rec.get("sex", "unknown")
                key = sex_val.lower() if isinstance(sex_val, str) and sex_val.strip() else "unknown"
            else:
                key = "unknown"
            grouped[key].append(rec)

        report = {}
        subgroup_count = {}

        for key, records in grouped.items():
            ages = [r["age"] for r in records if is_real_number(r.get("age"))]
            bmis = [r["bmi"] for r in records if is_real_number(r.get("bmi"))]
            sexes = [r.get("sex", "Unknown") for r in records]

            male = sum(1 for s in sexes if s.lower() == "male")
            female = sum(1 for s in sexes if s.lower() == "female")
            total = len(records)

            report[key] = {
                "n": total,
                "age_mean": round(np.mean(ages), 2) if ages else 0,
                "age_std": round(np.std(ages), 2) if ages else 0,
                "bmi_mean": round(np.mean(bmis), 2) if bmis else 0,
                "bmi_std": round(np.std(bmis), 2) if bmis else 0,
                "sex_counts": {"Male": male, "Female": female},
                "sample_ratio": (
                    round(total / len(sampled_records), 4) if sampled_records else 0
                ),
            }

            subgroup_count[key] = total

        final_reports[subgroup] = report

        if subgroup.lower() == "race":
            count_info["race_count"] = subgroup_count
        elif subgroup.lower() == "severity":
            count_info["osa_severity_count"] = subgroup_count

    return final_reports, count_info


def generate_pediatric_band_reports(sampled_records, bands=None):
    """선택한 연속 연령 구간을 하나의 풀로 표본 통계 산출 (리포트용)."""
    allowed = set(normalize_pediatric_bands(bands) or list(PEDIATRIC_AGE_BANDS.keys()))
    records = [
        rec
        for rec in sampled_records
        if pediatric_age_band(rec.get("age")) in allowed
    ]
    if not records:
        return {}

    ages = [r["age"] for r in records if is_real_number(r.get("age"))]
    bmis = [r["bmi"] for r in records if is_real_number(r.get("bmi"))]
    sexes = [r.get("sex", "Unknown") for r in records]
    male = sum(1 for s in sexes if str(s).lower() == "male")
    female = sum(1 for s in sexes if str(s).lower() == "female")
    total = len(records)
    range_key = pediatric_combined_range_key(bands)

    return {
        range_key: {
            "n": total,
            "age_mean": round(np.mean(ages), 2) if ages else 0,
            "age_std": round(np.std(ages), 2) if ages else 0,
            "bmi_mean": round(np.mean(bmis), 2) if bmis else 0,
            "bmi_std": round(np.std(bmis), 2) if bmis else 0,
            "sex_counts": {"Male": male, "Female": female},
            "sample_ratio": (
                round(total / len(sampled_records), 4) if sampled_records else 0
            ),
        }
    }

def run_sampling_with_stats(docs, selected_subgroups, target_sample_size):
    sampled = balanced_stratified_sampling(docs, selected_subgroups, target_sample_size)
    overall_stats = generate_overall_statistics(sampled)
    subgroup_reports, count_info = generate_subgroup_reports(sampled, selected_subgroups)
    return {
        "sampled_edfs": sampled,
        "overall_stats": overall_stats,
        "subgroup_reports": subgroup_reports,
        "group_counts": count_info
    }

def merge_data(actual_data, predicted_data, metadata_list=None):
    """
    ✅ EDF별로 sleep_stage_5, sleep_stage_3 같이 list형은 epoch 기준으로 맞춰 붙이고,
       나머지는 단일 값으로 붙인다.
    ✅ 메타데이터는 epoch 개수와 동일해야 한다.
    """
    # sleep_stage로 시작하는 모든 키를 포함
    sleep_stages = set()
    for d in actual_data:
        for key in d.values():
            if isinstance(key, dict):
                for k in key.keys():
                    if k.startswith("sleep_stage"):
                        sleep_stages.add(k)
    
    logger.info(f"Detected sleep_stages: {sleep_stages}")
    _label_logged = set()  # 키별 Label matching 로그 1회만
    actual_data_dict = {}
    for d in actual_data:
        # d가 딕셔너리가 아닌 경우 처리
        if not isinstance(d, dict):
            logger.warning(f"actual_data element is not a dict: {type(d)}")
            continue
            
        for key, value in d.items():
            base_key = os.path.basename(key)
            # value가 문자열인 경우 JSON으로 파싱 시도
            if isinstance(value, str):
                try:
                    parsed_value = json.loads(value)
                    actual_data_dict[base_key] = parsed_value
                except (json.JSONDecodeError, TypeError):
                    actual_data_dict[base_key] = value
            else:
                actual_data_dict[base_key] = value
    
    logger.info(f"actual_data_dict: {len(actual_data_dict)} items")

    merged_data = {}

    for pred in predicted_data:
        # pred가 딕셔너리가 아닌 경우 처리
        if not isinstance(pred, dict):
            logger.warning(f"predicted_data element is not a dict: {type(pred)}")
            # 문자열인 경우 JSON 파싱 시도
            if isinstance(pred, str):
                try:
                    parsed_pred = json.loads(pred)
                    logger.info(f"✅ Successfully parsed predicted_data string to dict")
                    if isinstance(parsed_pred, dict):
                        for pred_key, pred_value in parsed_pred.items():
                            # 여기서 기존 로직 계속
                            base_pred_key = os.path.basename(pred_key)
                            if base_pred_key not in actual_data_dict:
                                logger.warning(
                                    f"Missing key '{base_pred_key}' in actual_data_dict → Skip"
                                )
                                continue
                            # ... 나머지 로직은 기존과 동일하게 처리
                            actual_value = actual_data_dict[base_pred_key]
                            
                            # actual_value가 딕셔너리가 아닌 경우 처리
                            if not isinstance(actual_value, dict):
                                logger.warning(f"actual_value for {base_pred_key} is not a dict: {type(actual_value)}")
                                # 문자열인 경우 JSON 파싱 재시도
                                if isinstance(actual_value, str):
                                    try:
                                        actual_value = json.loads(actual_value)
                                        logger.info(f"✅ Successfully parsed actual_value for {base_pred_key}")
                                    except (json.JSONDecodeError, TypeError):
                                        logger.warning(f"⚠️ Failed to parse actual_value as JSON for {base_pred_key}, skipping")
                                        continue
                                else:
                                    logger.warning(f"⚠️ actual_value is not string or dict for {base_pred_key}, skipping")
                                    continue
                            
                            # 이제 actual_value가 딕셔너리인지 다시 확인
                            if not isinstance(actual_value, dict):
                                logger.warning(f"actual_value still not a dict after parsing for {base_pred_key}, skipping")
                                continue
                            
                            for k in pred_value:
                                if k not in actual_value:
                                    logger.warning(
                                        f"Missing key '{k}' in actual for {base_pred_key} → Skip"
                                    )
                                    continue
                                
                                # 성능 분석 로직 계속...
                                # (기존 코드와 동일)
                    else:
                        logger.warning(f"Parsed predicted_data is not a dict: {type(parsed_pred)}")
                        continue
                except (json.JSONDecodeError, TypeError) as e:
                    logger.warning(f"⚠️ Failed to parse predicted_data as JSON: {e}")
                    continue
            else:
                logger.warning(f"predicted_data element is not string or dict: {type(pred)}")
                continue
        else:
            # 기존 딕셔너리 처리 로직
            for pred_key, pred_value in pred.items():
                base_pred_key = os.path.basename(pred_key)
                if base_pred_key not in actual_data_dict:
                    logger.warning(f"Missing actual for {base_pred_key} → Skip")
                    continue

                actual_value = actual_data_dict[base_pred_key]
                
                # actual_value가 딕셔너리가 아닌 경우 처리
                if not isinstance(actual_value, dict):
                    logger.warning(f"actual_value for {base_pred_key} is not a dict: {type(actual_value)}")
                    # 문자열인 경우 JSON 파싱 재시도
                    if isinstance(actual_value, str):
                        try:
                            actual_value = json.loads(actual_value)
                            logger.info(f"✅ Successfully parsed actual_value for {base_pred_key}")
                        except (json.JSONDecodeError, TypeError):
                            logger.error(f"❌ Failed to parse actual_value as JSON for {base_pred_key}: {actual_value[:100]}...")
                            continue
                    else:
                        logger.error(f"❌ actual_value is neither dict nor string for {base_pred_key}: {type(actual_value)}")
                        continue

                for k in pred_value:
                    if k not in actual_value:
                        logger.warning(
                            f"Missing key '{k}' in actual for {base_pred_key} → Skip"
                        )
                        continue

                    if k not in merged_data:
                        merged_data[k] = {"actual_values": [], "predicted_values": []}

                    if k in sleep_stages:
                        # Epoch list: trim if mismatch
                        a = actual_value[k]
                        p = pred_value[k]
                        
                        # actual이 문자열(JSON/리스트 문자열)이면 한 번만 리스트로 파싱 → EDF마다 경고 방지
                        if isinstance(p, list) and isinstance(a, str):
                            try:
                                if '[' in a and ']' in a:
                                    a = ast.literal_eval(a)
                                elif ',' in a:
                                    a = [int(x.strip()) for x in a.split(',') if x.strip()]
                                else:
                                    a = [int(a)] if a.strip() else []
                            except (ValueError, AttributeError, SyntaxError, TypeError):
                                a = [a] if a is not None else []
                            if not isinstance(a, list):
                                a = [a] if a is not None else []
                        
                        # 레이블 형식 정규화: 문자열 레이블을 숫자로 변환
                        def normalize_sleep_stage_labels(labels):
                            """
                            sleep_stage 레이블을 0-4 숫자로 정규화.
                            0-4 범위 밖 코드는 평가에서 제외하기 위해 None으로 표시한다.
                            """
                            if not labels:
                                return labels
                            
                            # 문자열 레이블 매핑
                            label_map = {
                                "wake": 0, "w": 0, "0": 0,
                                "s1": 1, "stage1": 1, "1": 1,
                                "s2": 2, "stage2": 2, "2": 2,
                                "s3": 3, "stage3": 3, "3": 3,
                                "rem": 4, "r": 4, "4": 4
                            }
                            
                            if isinstance(labels, list):
                                normalized = []
                                for label in labels:
                                    if isinstance(label, (int, float)):
                                        val = int(label)
                                        if 0 <= val <= 4:
                                            normalized.append(val)
                                        else:
                                            # 0-4 밖 코드는 평가에서 제외 (None)
                                            logger.warning(f"Invalid sleep stage label: {val}, excluding from evaluation")
                                            normalized.append(None)
                                    elif isinstance(label, str):
                                        label_lower = label.lower().strip()
                                        if label_lower in label_map:
                                            normalized.append(label_map[label_lower])
                                        else:
                                            try:
                                                val = int(float(label_lower))
                                                if 0 <= val <= 4:
                                                    normalized.append(val)
                                                else:
                                                    logger.warning(f"Invalid sleep stage label: {val}, excluding from evaluation")
                                                    normalized.append(None)
                                            except (ValueError, TypeError):
                                                logger.warning(f"Unknown sleep stage label: {label}, excluding from evaluation")
                                                normalized.append(None)
                                    else:
                                        logger.warning(f"Unexpected label type: {type(label)}, excluding from evaluation")
                                        normalized.append(None)
                                return normalized
                            else:
                                # 단일 값인 경우도 처리
                                single = normalize_sleep_stage_labels([labels])
                                return single[0] if single else labels
                        
                        # 레이블 정규화 적용
                        if isinstance(a, list):
                            a = normalize_sleep_stage_labels(a)
                        if isinstance(p, list):
                            p = normalize_sleep_stage_labels(p)
                        
                        # 레이블 검증 및 로깅 (키당 1회만)
                        if isinstance(a, list) and isinstance(p, list) and len(a) > 0:
                            a_valid = [x for x in a if isinstance(x, int)]
                            p_valid = [x for x in p if isinstance(x, int)]
                            a_unique = sorted(set(a_valid))
                            p_unique = sorted(set(p_valid))
                            if (len(a_unique) > 0 or len(p_unique) > 0) and k not in _label_logged:
                                logger.info(f"Label matching for {k}: actual_unique={a_unique}, predicted_unique={p_unique}")
                                _label_logged.add(k)
                        
                        # None(0-4 밖 코드) 위치는 완전히 제거하여 평가에서 제외
                        if isinstance(a, list) and isinstance(p, list):
                            filtered_a = []
                            filtered_p = []
                            for aa, pp in zip(a, p):
                                if isinstance(aa, int) and isinstance(pp, int) and 0 <= aa <= 4 and 0 <= pp <= 4:
                                    filtered_a.append(aa)
                                    filtered_p.append(pp)
                            a = filtered_a
                            p = filtered_p

                        if isinstance(a, list) and isinstance(p, list):
                            if len(a) != len(p):
                                logger.warning(
                                    f"Length mismatch for {base_pred_key} key={k}: actual={len(a)}, predicted={len(p)}. Trimming to shorter length."
                                )
                                # 짧은 쪽을 기준으로 맞춤
                                min_length = min(len(a), len(p))
                                a = a[:min_length]
                                p = p[:min_length]
                            merged_data[k]["actual_values"].extend(a)
                            merged_data[k]["predicted_values"].extend(p)
                        elif isinstance(a, list) and not isinstance(p, list):
                            logger.warning(
                                f"Actual is list but predicted is not for {k}: actual={type(a)}, predicted={type(p)}. Converting predicted to list."
                            )
                            # predicted를 리스트로 변환
                            p = [p] if p is not None else []
                            # 변환 후 레이블 정규화
                            a = normalize_sleep_stage_labels(a)
                            p = normalize_sleep_stage_labels(p)
                            
                            # None(제외 대상) 제거 후 정렬
                            filtered_a = []
                            filtered_p = []
                            for aa, pp in zip(a, p):
                                if isinstance(aa, int) and isinstance(pp, int) and 0 <= aa <= 4 and 0 <= pp <= 4:
                                    filtered_a.append(aa)
                                    filtered_p.append(pp)
                            a = filtered_a
                            p = filtered_p

                            merged_data[k]["actual_values"].extend(a)
                            merged_data[k]["predicted_values"].extend(p)
                        elif not isinstance(a, list) and isinstance(p, list):
                            logger.warning(
                                f"Predicted is list but actual is not for {k}: actual={type(a)}, predicted={type(p)}. Converting actual to list."
                            )
                            # actual을 리스트로 변환 (문자열인 경우 적절히 처리)
                            if isinstance(a, str):
                                try:
                                    # 문자열을 숫자로 변환 시도 (여러 형태 지원)
                                    if '[' in a and ']' in a:
                                        # "[0, 1, 2, 3]" 형태
                                        a = ast.literal_eval(a)
                                    elif ',' in a:
                                        # "0,1,2,3" 형태
                                        a = [int(x.strip()) for x in a.split(',') if x.strip()]
                                    else:
                                        # 단일 값
                                        a = [int(a)]
                                except (ValueError, AttributeError, SyntaxError):
                                    # 변환 실패시 단일 값으로 처리
                                    logger.warning(f"Failed to parse actual string '{a}', treating as single value")
                                    a = [a]
                            else:
                                a = [a] if a is not None else []
                            
                            # 변환 후 레이블 정규화 (0~4 범위 밖 값은 평가에서 제외)
                            a = normalize_sleep_stage_labels(a)
                            p = normalize_sleep_stage_labels(p)
                            
                            filtered_a = []
                            filtered_p = []
                            for aa, pp in zip(a, p):
                                if isinstance(aa, int) and isinstance(pp, int) and 0 <= aa <= 4 and 0 <= pp <= 4:
                                    filtered_a.append(aa)
                                    filtered_p.append(pp)
                            a = filtered_a
                            p = filtered_p

                            merged_data[k]["actual_values"].extend(a)
                            merged_data[k]["predicted_values"].extend(p)
                        else:
                            logger.error(
                                f"Unexpected data types for {k}: actual={type(a)}={a}, predicted={type(p)}={p}"
                            )
                    else:
                        # Scalar
                        merged_data[k]["actual_values"].append(actual_value[k])
                        merged_data[k]["predicted_values"].append(pred_value[k])

    # ✅ Debug log
    for k, v in merged_data.items():
        logger.info(
            f"[merge_data] {k}: actual={len(v['actual_values'])}, predicted={len(v['predicted_values'])}"
        )

    # ✅ Metadata log
    # if metadata_list:
    #     logger.info(f"[merge_data] Metadata length: {len(metadata_list)}")
    #     merged_data["metadata"] = metadata_list
    # else:
    #     logger.warning("[merge_data] No metadata provided!")
    #     merged_data["metadata"] = []

    return merged_data

def check_elements(user_parameter_list, psg_parameter_list):
    missing = [e for e in user_parameter_list if e not in psg_parameter_list]
    return missing

from collections import defaultdict

def aggregate_cross_results(cross_results: dict, selected_subgroups: list) -> dict:
    """
    교차조합 결과를 단일 서브그룹별로 집계하여 평균을 구함.
    """
    agg = {}

    for idx, subgroup in enumerate(selected_subgroups):
        subgroup_map = defaultdict(list)

        for cross_key, metrics in cross_results.items():
            if isinstance(cross_key, tuple):
                key = cross_key[idx]
            else:
                parts = cross_key.split("_")
                key = parts[idx]
            subgroup_map[key].append(metrics)

        result = {}
        for key, metrics_list in subgroup_map.items():
            avg = {}
            metric_names = metrics_list[0].keys()
            for metric in metric_names:
                avg[metric] = sum(m[metric] for m in metrics_list) / len(metrics_list)
            result[key] = avg

        agg[subgroup] = result

    return agg 