from fastapi import APIRouter, Depends, Body
from app.core.database.db_manager import get_database
import random
import math
from typing import List, Optional
import logging
from scipy.stats import norm
from app.schemas.response import BaseResponse, BaseErrorResponse, ErrorDetail
from fastapi.responses import JSONResponse
from fastapi import status
from app.core.auth import get_current_user
from app.api.v2.submit.tasks.data_processing import (
    map_race,
    VALUES_MAP,
    compute_sample_size,
    filter_docs_by_age_cohort,
    sample_pediatric_by_bands,
    normalize_pediatric_bands,
    PEDIATRIC_AGE_BANDS,
    ADULT_SAMPLING_SUBGROUPS,
    ADULT_STRATUM_COUNT,
    ADULT_AGE_BAND_COUNT,
    PEDIATRIC_STRATUM_COUNT,
    sample_adult_by_age_bands,
)

from bson import ObjectId

from collections import defaultdict, Counter
import numpy as np

router = APIRouter()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def get_sampling_data(
    user_input_list: List[str],
    user_output_list: List[str],
    alpha: float,
    power: float,
    sigma: float,
    delta: float,
    selected_subgroups: List[str],
    target_sample_size: int,
    filter_db_names: Optional[List[str]] = None,
    age_cohort: str = "adult",
    pediatric_age_bands: Optional[List[str]] = None,
    exclude_edf_paths: Optional[List[str]] = None,
):
    """
    ✅ 항상 List만 반환! (Celery, 평가 파이프라인 안전)

    exclude_edf_paths: optional list of EDF paths (or basenames) to drop from the
    sampling pool before stratified sampling (e.g. offline external holdout).
    """
    db = await get_database()
    logger.info("Fetching sampling data with dynamic stratified sampling...")

    match_criteria = {"output_parameter_list": {"$all": user_output_list}}
    input_conditions = [
        {f"input_mapping_dict.{input_param}": {"$exists": True}}
        for input_param in user_input_list
    ]
    match_criteria["$and"] = input_conditions

    sub_result_list = await db.dbparameters.find(match_criteria).to_list(None)
    db_names = [doc["db_name"] for doc in sub_result_list]
    # Optional: restrict to specific datasets (for single-dataset evaluation)
    if filter_db_names:
        db_names = [d for d in db_names if d in filter_db_names]
        logger.info(f"filter_db_names 적용: {db_names}")

    # 수정 전: 정보가 모두 있어야만 가져옴
    # filter_criteria = {
    #     "db_name": {"$in": db_names},
    #     **{f"parameter_value.{param}": {"$exists": True} for param in user_output_list},
    #     "bmi": {"$exists": True, "$ne": None},
    #     "age": {"$exists": True, "$ne": None},
    #     "sex": {"$exists": True, "$ne": None},
    #     "race": {"$exists": True, "$ne": None},
    #     "osa_severity": {"$exists": True, "$ne": None}
    # }

    # 수정 후: 핵심 정보(db_name, output 등)만 체크하고 인적 사항은 없어도 가져옴
    filter_criteria = {
        "db_name": {"$in": db_names},
        **{f"parameter_value.{param}": {"$exists": True} for param in user_output_list}
        # bmi, age, sex, race, osa_severity 조건 삭제
    }

    projection = {f"parameter_value.{param}": 1 for param in user_output_list}
    projection.update({
        "db_name": 1, "subject_id": 1, "bmi": 1, "age": 1, "sex": 1,
        "race": 1, "osa_severity": 1, "edf_path": 1,
    })

    result_list = await db.answers.find(filter_criteria, projection).to_list(None)
    logger.info(f"Fetched {len(result_list)} rows before age-cohort filter")

    if exclude_edf_paths:
        excl = set()
        for p in exclude_edf_paths:
            if not p:
                continue
            norm = str(p).replace("\\", "/").lstrip("/")
            excl.add(norm)
            excl.add(norm.split("/")[-1])
        before = len(result_list)

        def _kept(doc):
            ep = str(doc.get("edf_path") or "").replace("\\", "/").lstrip("/")
            return ep not in excl and ep.split("/")[-1] not in excl

        result_list = [d for d in result_list if _kept(d)]
        logger.info(
            f"exclude_edf_paths applied: {before} → {len(result_list)} "
            f"(excluded_keys={len(excl)})"
        )

    cohort = (age_cohort or "adult").lower()
    result_list = filter_docs_by_age_cohort(
        result_list, cohort, pediatric_age_bands
    )
    logger.info(
        f"After age_cohort={cohort} filter: {len(result_list)} rows"
        + (
            f" (pediatric bands={pediatric_age_bands})"
            if cohort == "pediatric"
            else ""
        )
    )

    if not result_list:
        logger.warning("No records left after age-cohort filter")
        return []

    if cohort == "pediatric":
        bands = normalize_pediatric_bands(pediatric_age_bands)
        logger.info(
            f"Pediatric pooled sampling: total_target={target_sample_size}, "
            f"bands={bands}, subgroups={selected_subgroups}"
        )
        sampled_result = sample_pediatric_by_bands(
            result_list,
            bands,
            selected_subgroups,
            target_sample_size,
        )
    else:
        logger.info(
            f"Adult age-band stratified sampling: {len(result_list)} pool → "
            f"{target_sample_size} target, age_bands={ADULT_AGE_BAND_COUNT} × "
            f"{ADULT_SAMPLING_SUBGROUPS}+sex ({ADULT_STRATUM_COUNT} strata/band); "
            f"report_subgroups={selected_subgroups}"
        )
        sampled_result = sample_adult_by_age_bands(
            result_list,
            selected_subgroups,
            target_sample_size,
        )

    logger.info(f"Sampling 완료: {len(sampled_result)}개")

    sample_data_ans = [
        {doc["edf_path"]: doc.get("parameter_value", {})} for doc in sampled_result
    ]

    return sample_data_ans  # ✅ list만!


@router.post("/get_sample_size/")
async def get_sample_size(
    user: str = Depends(get_current_user),
    alpha: float = Body(...),
    power: float = Body(...),
    sigma: float = Body(...),
    delta: float = Body(...),
    selected_subgroups: List[str] = Body(...),
    age_cohort: str = Body("adult"),
    pediatric_age_bands: Optional[List[str]] = Body(None),
):
    logger.info(f"get_sample_size 호출됨: alpha={alpha}, power={power}, sigma={sigma}, delta={delta}")
    logger.info(f"selected_subgroups: {selected_subgroups}, age_cohort: {age_cohort}")
    try:
        # 1️⃣ 비열등성 검정 수 계산
        logger.info(f"compute_sample_size 호출: alpha={alpha}, power={power}, sigma={sigma}, delta={delta}")
        n_per_group = compute_sample_size(alpha, power, sigma, delta)
        logger.info(f"compute_sample_size 결과: {n_per_group}")

        if n_per_group is None:
            raise ValueError("유효하지 않은 샘플 크기 계산")

        cohort = (age_cohort or "adult").lower()

        if cohort == "pediatric":
            total_sample_size = max(
                n_per_group * len(VALUES_MAP["severity"]),
                PEDIATRIC_STRATUM_COUNT,
            )
            group_count = total_sample_size
            logger.info(
                f"Pediatric mode: n_per_group={n_per_group}, "
                f"total_sample_size={total_sample_size} (pooled contiguous bands, "
                f"strata={PEDIATRIC_STRATUM_COUNT})"
            )
        else:
            # 2️⃣ 각 서브그룹별 분류 그룹 수 계산
            subgroup_counts = []
            for key in selected_subgroups:
                lower_key = key.lower()
                if lower_key in VALUES_MAP:
                    count = len(VALUES_MAP[lower_key])
                    subgroup_counts.append(count)
                    logger.info(f"서브그룹 {key}: {count}개 하위그룹")

            if subgroup_counts:
                group_count = max(subgroup_counts)
                logger.info(f"최대 하위그룹 수: {group_count}")
            else:
                group_count = 1
                logger.warning("유효한 서브그룹이 없어서 group_count = 1로 설정")

            # 3️⃣ 최종 샘플 수 계산 (비열등성 검정 수 × 최대 하위그룹 수)
            total_sample_size = n_per_group * group_count
            # 성인은 BMI·Severity·Race·Sex 64층 층화 최소 표본 수 보장
            total_sample_size = max(total_sample_size, ADULT_STRATUM_COUNT)
            logger.info(
                f"비열등성 검정 수: {n_per_group}, 최대 하위그룹 수: {group_count}, "
                f"최종 샘플 수: {total_sample_size} (adult min strata={ADULT_STRATUM_COUNT})"
            )

        return BaseResponse(
            status=200,
            message="OK",
            data={
                "sample_size": n_per_group,
                "total_sample_size": total_sample_size,
                "group_count": group_count,
            }
        )

    except Exception as e:
        logger.exception(e)
        error_detail = ErrorDetail(
            code="500",
            message="Sample size calculation failed",
            details=str(e)
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(status=500, message="An error occurred", error=error_detail).dict(),
        )


@router.get("/pediatric_band_counts/")
async def get_pediatric_band_counts(user: str = Depends(get_current_user)):
    """소아·청소년 연령대별 answers 건수 (UI에서 0건 연령대 비활성화용)."""
    try:
        db = await get_database()
        counts = {}
        for band_id, (lo, hi) in PEDIATRIC_AGE_BANDS.items():
            counts[band_id] = await db.answers.count_documents(
                {"age": {"$gte": lo, "$lt": hi}}
            )
        return BaseResponse(
            status=200,
            message="OK",
            data={"counts": counts},
        )
    except Exception as e:
        logger.exception(e)
        error_detail = ErrorDetail(
            code="500",
            message="Pediatric band count query failed",
            details=str(e),
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(
                status=500, message="An error occurred", error=error_detail
            ).dict(),
        )
