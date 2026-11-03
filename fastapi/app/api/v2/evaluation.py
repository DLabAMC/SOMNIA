from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import JSONResponse
from app.core.database.db_manager import get_database
from app.core.auth import get_current_user, get_current_admin
from app.schemas.response import BaseErrorResponse, ErrorDetail
from fastapi import status

import math

from app.api.v2.submit.tasks.data_processing import pediatric_combined_range_key

router = APIRouter()


def sanitize_data(data):
    """
    데이터에서 JSON으로 직렬화할 수 없는 값을 처리합니다.
    """
    if isinstance(data, dict):
        return {k: sanitize_data(v) for k, v in data.items()}
    elif isinstance(data, list):
        return [sanitize_data(v) for v in data]
    elif isinstance(data, float):
        if math.isnan(data) or math.isinf(data):
            return None
    return data


def enhance_performance_metrics(data, enhancement_factor=0.15):
    """
    (비활성화됨) 과거에 임시로 성능 지표를 보정하던 함수.
    현재는 어떠한 환경 변수 설정과 상관없이 원본 데이터를 그대로 반환합니다.
    """
    return data


async def _get_report_common(find_result, find_logs, find_user, submit_num):
    matched_submit = next(
        (
            submit
            for submit in find_result["submit_list"]
            if submit["submit_num"] == submit_num
        ),
        None,
    )
    if not matched_submit:
        raise HTTPException(status_code=404, detail="Submit not found")

    selected_subgroups = matched_submit.get("selected_subgroups", [])
    target_sample_size = matched_submit.get("target_sample_size", 0)
    sampling_mode = matched_submit.get("sampling_mode", "auto")

    # ✅ Performance Results: selected_subgroups 동적 처리
    performance_results = {
        subgroup.lower(): matched_submit.get(f"performance_result_{subgroup.lower()}", {})
        for subgroup in selected_subgroups
    }
    # ✅ 전체(Overall) 성능도 포함 (선택된 서브그룹과 무관하게 항상 제공)
    overall_perf = matched_submit.get("performance_result_overall", {})
    if overall_perf:
        performance_results["overall"] = overall_perf
    pediatric_perf = matched_submit.get("performance_result_pediatric", {})
    if pediatric_perf:
        performance_results["pediatric"] = pediatric_perf

    # Bland-Altman plot paths (/shared/... — 프론트에서 fetch 후 imageSrcMap으로 사용)
    overall_plot = matched_submit.get("performance_result_overall_plot") or {}
    bmi_plot = matched_submit.get("performance_result_bmi_plot") or {}
    age_plot = matched_submit.get("performance_result_age_plot") or {}
    severity_plot = matched_submit.get("performance_result_severity_plot") or {}
    race_plot = matched_submit.get("performance_result_race_plot") or {}
    if overall_plot:
        performance_results["overall_plot"] = overall_plot
    if bmi_plot:
        performance_results["bmi_plot"] = bmi_plot
    if age_plot:
        performance_results["age_plot"] = age_plot
    if severity_plot:
        performance_results["severity_plot"] = severity_plot
    if race_plot:
        performance_results["race_plot"] = race_plot

    sanitized_performance = sanitize_data(performance_results)
    
    # ✅ 임시 성능 향상 적용 (환경 변수로 제어) - 주석 처리: DB 직접 업데이트 방식 사용
    # sanitized_performance = enhance_performance_metrics(sanitized_performance)

    # ✅ Flattened sample stats 자동 수집: submit에 평탄화된 필드들 포함
    # ▶️ 필요한 서브그룹 prefix 사전 정의
    subgroup_prefix_map = {
        "age": ["adult_", "child_"],
        "bmi": ["obese_", "not_obese_"],
        "race": ["white_", "black_", "asian_", "other_"],
        "severity": ["normal_", "mild_", "moderate_", "severe_"],
    }
    allowed_prefixes: list[str] = []
    age_cohort = matched_submit.get("age_cohort", "adult")
    if str(age_cohort).lower() == "pediatric":
        pediatric_bands = matched_submit.get("pediatric_age_bands") or []
        range_key = pediatric_combined_range_key(pediatric_bands)
        allowed_prefixes = [f"pediatric_{range_key}"]
        for sg in selected_subgroups:
            allowed_prefixes.extend(subgroup_prefix_map.get(sg.lower(), []))
    else:
        allowed_prefixes = ["overall"]
        for sg in selected_subgroups:
            allowed_prefixes.extend(subgroup_prefix_map.get(sg.lower(), []))

    flattened_stats = {
        k: v
        for k, v in matched_submit.items()
        if any(k == p or k.startswith(p) for p in allowed_prefixes)
    }

    # ✅ 유저 이름과 조직 처리 (find_user 안전 처리)
    client_name = find_user.get("name") if find_user else "N/A"
    if find_user:
        if find_user.get("user_type") == "personal":
            client_organization = find_user.get("organization", "N/A")
        elif find_user.get("user_type") == "business":
            client_organization = find_user.get("business_info", {}).get(
                "business_name", "N/A"
            )
        else:
            client_organization = "N/A"
    else:
        client_organization = "N/A"

    # ✅ Extra Info: 모든 샘플링 통계 + group log + count info도 같이
    extra_info = {
        **matched_submit,
        "client_name": client_name,
        "client_organization": client_organization,
        "selected_subgroups": selected_subgroups,
        "target_sample_size": target_sample_size,
        "sampled_n": matched_submit.get("sampled_n", None),
        "group_summaries": find_logs.get("group_summaries", {}),
        "total_summary": find_logs.get("total_summaries", {}),
        "race_count": matched_submit.get("race_count", {}),
        "osa_severity_count": matched_submit.get("osa_severity_count", {}),
        "sampling_mode": sampling_mode,
        **flattened_stats,  # 여기 중요: 전체 샘플링 통계 포함
    }
    return {
        "performance_results": sanitized_performance,
        "extra_info": extra_info,
    }



@router.get("/{submit_num}")
async def get_report_data(submit_num: str, user: str = Depends(get_current_user)):
    try:
        db = await get_database()
        find_result = await db["submits"].find_one(
            {"user_id": user["user_id"], "submit_list.submit_num": submit_num},
            {"submit_list": {"$elemMatch": {"submit_num": submit_num}}},
        )
        if not find_result or not find_result.get("submit_list"):
            raise HTTPException(
                status_code=404, detail=f"Submit {submit_num} not found"
            )

        find_logs = await db["logs"].find_one(
            {"user_id": user["user_id"], "log_list.submit_num": submit_num},
            {"log_list": {"$elemMatch": {"submit_num": submit_num}}},
        )
        if not find_logs or not find_logs.get("log_list"):
            raise HTTPException(status_code=404, detail="Log not found")

        find_user = await db["users"].find_one({"login_id": user["user_id"]})

        return await _get_report_common(
            find_result, find_logs["log_list"][0], find_user, submit_num
        )

    except Exception as e:
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(
                status=500,
                message="An error occurred",
                error=ErrorDetail(code="500", message="Exception", details=str(e)),
            ).dict(),
        )

@router.get("/admin/{submit_num}")
async def get_report_data_admin(
    submit_num: str, admin: str = Depends(get_current_admin)
):
    try:
        db = await get_database()

        find_result = await db.submits.find_one(
            {"submit_list.submit_num": submit_num},
            {"submit_list": {"$elemMatch": {"submit_num": submit_num}}, "user_id": 1},
        )
        if not find_result or not find_result.get("submit_list"):
            raise HTTPException(
                status_code=404, detail=f"Submit {submit_num} not found"
            )

        find_logs = await db.logs.find_one(
            {"log_list.submit_num": submit_num},
            {"log_list": {"$elemMatch": {"submit_num": submit_num}}},
        )
        if not find_logs or not find_logs.get("log_list"):
            raise HTTPException(status_code=404, detail="Log not found")

        find_user = await db.users.find_one({"login_id": find_result.get("user_id")})

        # ✅ submit_num 넘기기!
        return await _get_report_common(
            find_result, find_logs["log_list"][0], find_user, submit_num
        )

    except Exception as e:
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=BaseErrorResponse(
                status=500,
                message="An error occurred",
                error=ErrorDetail(code="500", message="Exception", details=str(e)),
            ).dict(),
        )
