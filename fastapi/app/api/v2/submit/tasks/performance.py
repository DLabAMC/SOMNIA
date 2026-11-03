import os
from sklearn.metrics import confusion_matrix, cohen_kappa_score, r2_score
import numpy as np
from scipy import stats
from scipy.stats import ttest_rel
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

from app.core.database.db_manager import get_database
from app.api.v2.submit.tasks.data_processing import (
    map_race,
    subgroup_age_label,
    subgroup_bmi_label,
)
import logging

logger = logging.getLogger(__name__)

UPLOAD_DIRECTORY = "/shared/user_submit"  # Ensure this matches the one in your FastAPI setup


def get_save_directory(submit_id, submit_num):
    save_dir = os.path.join(UPLOAD_DIRECTORY, str(submit_id), str(submit_num))
    if not os.path.exists(save_dir):
        raise FileNotFoundError(f"Directory {save_dir} does not exist.")
    return save_dir

def get_current_parameter_name():
    return os.getenv("CURRENT_PARAMETER_NAME")

def get_current_subgroup_name():
    return os.getenv("CURRENT_SUBGROUP_NAME")

async def get_evaluation_function(output_var_list):
    db = await get_database()
    query = {"parameter_name": {"$in": output_var_list}}
    projection = {"_id": 0, "parameter_name": 1, "evaluation_function": 1}
    results = await db.metrics.find(query, projection).to_list(None)
    
    parameter_evalfunc_dict = {}
    for result in results:
        try:
            parameter_name = result["parameter_name"]
            evaluation_function = result["evaluation_function"]
            parameter_evalfunc_dict[parameter_name] = evaluation_function
        except KeyError as e:
            logger.error(f"Key error: {e}")

    return parameter_evalfunc_dict


def sanitize_sleep_stage_labels(output_answer, output_pred):
    """
    sklearn·max/min 비교 전에 None/NaN을 제거하고 정수 레이블만 남김.
    (merge_data 이후에도 일부 경로에서 None이 남으면 class_idx >= len(cm) 에서 TypeError)
    """
    if not output_answer or not output_pred:
        return [], []
    oa, op = [], []
    for a, p in zip(output_answer, output_pred):
        if a is None or p is None:
            continue
        try:
            fa = float(a)
            fp = float(p)
        except (TypeError, ValueError):
            continue
        if not np.isfinite(fa) or not np.isfinite(fp):
            continue
        oa.append(int(fa))
        op.append(int(fp))
    return oa, op


def filter_indices_by_subgroup(metadata, subgroup_name, value):
    subgroup_name = subgroup_name.lower()
    indices = []
    for i, rec in enumerate(metadata):
        if subgroup_name == "age":
            key = subgroup_age_label(rec)
        elif subgroup_name == "bmi":
            key = subgroup_bmi_label(rec)
        elif subgroup_name == "severity":
            raw = rec.get("osa_severity")
            if raw is None or (isinstance(raw, str) and not str(raw).strip()):
                key = "unknown"
            else:
                key = str(raw).lower()
        elif subgroup_name == "race":
            raw = rec.get("race")
            key = map_race(raw) if raw else None
        elif subgroup_name == "sex":
            sex_val = rec.get("sex", "unknown")
            key = sex_val.lower() if isinstance(sex_val, str) and sex_val.strip() else "unknown"
        elif subgroup_name in ("bmi_group",):
            key = subgroup_bmi_label(rec)
        elif subgroup_name in ("age_group",):
            key = subgroup_age_label(rec)
        elif subgroup_name in ("ahi_group",):
            raw = rec.get("osa_severity")
            key = str(raw).lower() if raw and str(raw).strip() else "unknown"
        else:
            key = "unknown"
        if key == value:
            indices.append(i)
    return indices

async def calculate_performance(parameter_evalfunc_dict, merged_data, selected_subgroups, db, user_id, submit_num, all_metadata=None):
    """
    parameter_evalfunc_dict: {param: [evalfuncs]}
    merged_data: 전체 샘플 merged
    selected_subgroups: ['BMI', 'Severity', 'Race']
    db: DB 커넥션 (미리 get_database() 해서 전달!)
    user_id, submit_num: update에 필요
    all_metadata: tasks.py에서 전달받은 flatten된 메타데이터
    """

    logger.info(f"Start performance calculation for: {selected_subgroups}")

    # tasks.py와 일치하도록 메타데이터 처리
    if all_metadata is not None:
        metadata = all_metadata
    else:
        metadata = merged_data.get("metadata", None)
    
    if not merged_data or metadata is None:
        logger.warning(f"merged_data is empty or missing metadata → skip")
        return {}
    
    logger.debug(f"Metadata count: {len(metadata)}")
    
    # 실제 데이터 개수 확인
    data_keys = [k for k in merged_data if k != "metadata"]
    if not data_keys:
        logger.warning(f"No data keys found in merged_data, returning empty results")
        return {}
    
    if data_keys:
        # 안전한 첫 번째 키 접근
        actual_data_len = 0
        if len(data_keys) > 0:
            first_key = data_keys[0]
            if first_key in merged_data:
                actual_data_len = len(merged_data[first_key]["actual_values"])
        metadata_len = len(metadata)
        logger.debug(f"Data count: actual_data={actual_data_len}, metadata={metadata_len}")
        
        # 더 작은 개수로 제한
        max_idx = min(actual_data_len, metadata_len)
        if max_idx < len(metadata):
            metadata = metadata[:max_idx]

    final_results = {}

    # 중복 제거 및 소문자 통일
    normalized_subgroups = sorted({sg.lower() for sg in selected_subgroups})

    for subgroup in normalized_subgroups:
        # subgroup == "overall" 인 경우: 전체 샘플을 하나의 그룹("all")으로 취급
        if subgroup == "overall":
            unique_values = {"all"}
        else:
            unique_values = set()
            for rec in metadata:
                if subgroup == "age":
                    key = subgroup_age_label(rec)
                elif subgroup == "bmi":
                    key = subgroup_bmi_label(rec)
                elif subgroup == "severity":
                    raw = rec.get("osa_severity")
                    if raw is None or (isinstance(raw, str) and not str(raw).strip()):
                        key = "unknown"
                    else:
                        key = str(raw).lower()
                elif subgroup == "race":
                    raw = rec.get("race")
                    key = map_race(raw) if raw else None
                elif subgroup == "sex":
                    sex_val = rec.get("sex", "unknown")
                    key = sex_val.lower() if isinstance(sex_val, str) and sex_val.strip() else "unknown"
                elif subgroup in ("bmi_group",):
                    key = subgroup_bmi_label(rec)
                elif subgroup in ("age_group",):
                    key = subgroup_age_label(rec)
                elif subgroup in ("ahi_group",):
                    raw = rec.get("osa_severity")
                    key = str(raw).lower() if raw and str(raw).strip() else "unknown"
                else:
                    key = "unknown"
                unique_values.add(key)

        logger.debug(f"Subgroup '{subgroup}' unique values: {unique_values}")

        subgroup_performance = {}

        for value in unique_values:
            # overall인 경우에는 전체 인덱스를 사용
            if subgroup == "overall":
                indices = list(range(len(metadata)))
            else:
                indices = filter_indices_by_subgroup(metadata, subgroup, value)
            logger.debug(f"Subgroup={subgroup}, Value={value} → matched {len(indices)} samples")

            performance_dict = {}

            if not indices:
                logger.warning(f"No samples for {subgroup} = {value} → Saving zeros")
                # 샘플 없으면 모든 파라미터에 대해 0으로 넣어줌
                for param in parameter_evalfunc_dict.keys():
                    performance_dict[param] = {}
                    for evalfunc in parameter_evalfunc_dict[param]:
                        performance_dict[param][evalfunc] = 0
            else:
                # 샘플 있으면 정상계산 (안전한 인덱싱)
                sub_merged = {}
                for key in data_keys:
                    if key not in merged_data:
                        logger.warning(f"Key {key} not in merged_data")
                        continue
                    
                    safe_indices = []
                    for i in indices:
                        if i < len(merged_data[key]["actual_values"]) and i < len(merged_data[key]["predicted_values"]):
                            safe_indices.append(i)
                        else:
                            logger.warning(f"Index {i} out of range for {key}")
                    
                    if safe_indices:
                        sub_merged[key] = {
                            "actual_values": [merged_data[key]["actual_values"][i] for i in safe_indices],
                            "predicted_values": [merged_data[key]["predicted_values"][i] for i in safe_indices],
                        }
                    else:
                        logger.warning(f"No safe indices for {key}")
                        sub_merged[key] = {"actual_values": [], "predicted_values": []}

                for param, evalfuncs in parameter_evalfunc_dict.items():
                    if param not in sub_merged:
                        logger.warning(f"Param {param} not in sub_merged")
                        continue

                    parameter_data = await db.metrics.find_one(
                        {"parameter_name": param}, {"_id": 0, "parameter_type": 1}
                    )
                    if not parameter_data:
                        logger.warning(f"Param type not found for {param}")
                        continue

                    param_type = parameter_data["parameter_type"]
                    os.environ["CURRENT_PARAMETER_NAME"] = param
                    os.environ["CURRENT_SUBGROUP_NAME"] = f"{subgroup}_{value}"

                    y_true = sub_merged[param]['actual_values']
                    y_pred = sub_merged[param]['predicted_values']

                    for evalfunc in evalfuncs:
                        func = globals().get(evalfunc)
                        if not func:
                            continue
                        try:
                            if param_type == "class":
                                if evalfunc in ["accuracy", "sensitivity", "specificity"]:
                                    yt_clean, yp_clean = sanitize_sleep_stage_labels(y_true, y_pred)
                                    performance_dict[f"{param}_overall_{evalfunc}"] = func(
                                        yt_clean, yp_clean
                                    )
                                    for class_idx in np.unique(yt_clean) if len(yt_clean) else []:
                                        performance_dict[f"{param}_class_{int(class_idx)}_{evalfunc}"] = func(
                                            yt_clean, yp_clean, int(class_idx)
                                        )
                                elif evalfunc == "kappa":
                                    performance_dict[f"{param}_{evalfunc}"] = func(y_true, y_pred)
                                elif evalfunc == "calculate_confusion_matrix":
                                    performance_dict[f"{param}_{evalfunc}"] = func(y_true, y_pred)
                            else:
                                if evalfunc in ["calculate_confusion_matrix", "accuracy", "sensitivity", "specificity", "kappa"]:
                                    continue
                                performance_dict[f"{param}_{evalfunc}"] = func(y_true, y_pred)
                        except Exception as e:
                            logger.error(f"Error: {param} - {evalfunc} → {e}")

            logger.debug(f"{subgroup}-{value} Performance Dict: {performance_dict}")

            await compare_with_db(performance_dict)

            subgroup_performance[value] = performance_dict

        final_results[subgroup] = subgroup_performance

        # 실제 DB update
        update_field_name = f"performance_result_{subgroup}"
        update_result = await db.submits.update_one(
            {"user_id": user_id, "submit_list.submit_num": submit_num},
            {"$set": {f"submit_list.$.{update_field_name}": subgroup_performance}}
        )
        logger.debug(
            f"DB update for submit_list.$.{update_field_name} "
            f"→ matched={update_result.matched_count} modified={update_result.modified_count}"
        )

    return final_results



async def compare_with_db(performance_dict):
    db = await get_database()
    for key, computed_value in performance_dict.items():
        try:
            if '_' not in key:
                logger.warning(f"Key '{key}' does not contain underscore, skipping comparison")
                continue
            parameter_name, eval_func = key.split('_', 1)
            db_value = await db.metrics.find_one({"parameter_name": parameter_name, "evaluation_function": eval_func}, {"_id": 0, "expected_value": 1})
            if db_value:
                expected_value = db_value.get("expected_value")
                if expected_value != computed_value:
                    logger.warning(f"Discrepancy found for {key}: computed={computed_value}, expected={expected_value}")
                else:
                    logger.debug(f"Value match for {key}: {computed_value}")
        except ValueError as e:
            logger.warning(f"Error parsing key '{key}': {e}, skipping comparison")
        except Exception as e:
            logger.error(f"Error comparing {key} with DB: {e}")

# Functions for evaluation
def ttest(output_answer, output_pred):
    if not output_answer or not output_pred:
        logger.warning("Empty data for t-test calculation")
        return 1.0  # p-value 1.0 means no significant difference
    
    min_length = min(len(output_answer), len(output_pred))
    if min_length == 0:
        logger.warning("No valid data for t-test calculation")
        return 1.0
    
    output_answer = output_answer[:min_length]
    output_pred = output_pred[:min_length]
    t_stat, p_value = ttest_rel(output_answer, output_pred)
    if p_value != p_value:  # NaN check (분산=0인 경우: 차이 없음 → p=1.0)
        return 1.0
    return p_value

def r2(output_answer, output_pred):
    if not output_answer or not output_pred:
        logger.warning("Empty data for R2 calculation")
        return 0
    
    min_length = min(len(output_answer), len(output_pred))
    if min_length == 0:
        logger.warning("No valid data for R2 calculation")
        return 0
    
    output_answer = output_answer[:min_length]
    output_pred = output_pred[:min_length]
    r2_value = r2_score(output_answer, output_pred)
    return r2_value

def rmse(output_answer, output_pred):
    if not output_answer or not output_pred:
        logger.warning("Empty data for RMSE calculation")
        return 0
    
    min_length = min(len(output_answer), len(output_pred))
    if min_length == 0:
        logger.warning("No valid data for RMSE calculation")
        return 0
    
    output_answer = output_answer[:min_length]
    output_pred = output_pred[:min_length]
    return np.sqrt(np.mean((np.array(output_answer) - np.array(output_pred)) ** 2))

def calculate_confusion_matrix(output_answer, output_pred, labels=None):
    """
    다중 클래스에 대한 confusion matrix 계산
    
    Args:
        output_answer: 실제 레이블 리스트
        output_pred: 예측 레이블 리스트
        labels: 클래스 레이블 리스트 (None이면 자동 결정, sleep_stage_5는 [0,1,2,3,4] 권장)
    """
    output_answer, output_pred = sanitize_sleep_stage_labels(output_answer, output_pred)
    if not output_answer or not output_pred:
        logger.warning("Empty data for confusion matrix calculation after sanitizing labels")
        return []
    
    # 레이블 검증 및 로깅
    answer_unique = sorted(set(output_answer))
    pred_unique = sorted(set(output_pred))
    logger.debug(f"Confusion matrix - answer labels: {answer_unique}, predicted labels: {pred_unique}")
    
    # sleep_stage_5인 경우 labels=[0,1,2,3,4] 강제
    if labels is None:
        all_labels = sorted(set(answer_unique + pred_unique))
        # sleep_stage_5는 0-4 범위여야 함
        if all_labels and max(all_labels) <= 4 and min(all_labels) >= 0:
            labels = [0, 1, 2, 3, 4]  # 5개 클래스 모두 포함
            logger.debug(f"Using sleep_stage_5 labels: {labels}")
        else:
            labels = all_labels
            logger.debug(f"Using auto-detected labels: {labels}")
    
    # 레이블 범위 검증
    answer_out_of_range = [x for x in output_answer if x not in labels]
    pred_out_of_range = [x for x in output_pred if x not in labels]
    if answer_out_of_range:
        logger.warning(f"Answer labels out of range: {set(answer_out_of_range)}, valid labels: {labels}")
    if pred_out_of_range:
        logger.warning(f"Predicted labels out of range: {set(pred_out_of_range)}, valid labels: {labels}")
    
    cm = confusion_matrix(output_answer, output_pred, labels=labels)
    logger.debug(f"Confusion matrix shape: {cm.shape}, sum: {np.sum(cm)}")
    return cm.tolist()  # JSON 직렬화가 가능하도록 리스트로 변환

def accuracy(output_answer, output_pred, class_idx=None):
    """
    정확도 계산.
    class_idx가 None이면 전체 정확도(Overall Accuracy) 계산.
    class_idx가 주어지면 해당 클래스의 정확도 계산.
    """
    output_answer, output_pred = sanitize_sleep_stage_labels(output_answer, output_pred)
    if not output_answer or not output_pred:
        logger.warning("Empty data for accuracy calculation after sanitizing labels")
        return 0
    
    # 레이블 범위 확인 및 labels 설정
    all_labels = sorted(set(output_answer + output_pred))
    if all_labels and max(all_labels) <= 4 and min(all_labels) >= 0:
        labels = [0, 1, 2, 3, 4]  # sleep_stage_5
    else:
        labels = all_labels
    
    cm = confusion_matrix(output_answer, output_pred, labels=labels)
    if class_idx is None:
        # 전체 정확도
        correct_predictions = np.trace(cm)  # 대각선 합계 (정확히 예측한 샘플)
        total_predictions = np.sum(cm)  # 전체 샘플 수
        return correct_predictions / total_predictions if total_predictions > 0 else 0
    else:
        # 특정 클래스의 정확도
        if class_idx >= len(cm):
            logger.warning(f"Class index {class_idx} out of range for confusion matrix of size {len(cm)}")
            return 0
        TP = cm[class_idx, class_idx]  # 해당 클래스의 True Positive
        total_class = np.sum(cm[class_idx, :])  # 해당 클래스의 총 샘플 수 (TP + FN)
        return TP / total_class if total_class > 0 else 0


def sensitivity(output_answer, output_pred, class_idx=None):
    """
    다중 클래스에 대한 민감도 계산.
    class_idx가 None이면 전체 평균 민감도 계산.
    """
    output_answer, output_pred = sanitize_sleep_stage_labels(output_answer, output_pred)
    if not output_answer or not output_pred:
        logger.warning("Empty data for sensitivity calculation after sanitizing labels")
        return 0
    
    # 레이블 범위 확인 및 labels 설정
    all_labels = sorted(set(output_answer + output_pred))
    if all_labels and max(all_labels) <= 4 and min(all_labels) >= 0:
        labels = [0, 1, 2, 3, 4]  # sleep_stage_5
    else:
        labels = all_labels
    
    cm = confusion_matrix(output_answer, output_pred, labels=labels)
    if class_idx is None:
        sensitivities = []
        for i in range(len(cm)):
            TP = cm[i, i]
            FN = np.sum(cm[i, :]) - TP
            sensitivities.append(TP / (TP + FN) if (TP + FN) > 0 else 0)
        return np.mean(sensitivities) if sensitivities else 0
    else:
        if class_idx >= len(cm):
            logger.warning(f"Class index {class_idx} out of range for confusion matrix of size {len(cm)}")
            return 0
        TP = cm[class_idx, class_idx]
        FN = np.sum(cm[class_idx, :]) - TP
        return TP / (TP + FN) if (TP + FN) > 0 else 0

def specificity(output_answer, output_pred, class_idx=None):
    """
    다중 클래스에 대한 특이도 계산.
    class_idx가 None이면 전체 평균 특이도 계산.
    """
    output_answer, output_pred = sanitize_sleep_stage_labels(output_answer, output_pred)
    if not output_answer or not output_pred:
        logger.warning("Empty data for specificity calculation after sanitizing labels")
        return 0
    
    # 레이블 범위 확인 및 labels 설정
    all_labels = sorted(set(output_answer + output_pred))
    if all_labels and max(all_labels) <= 4 and min(all_labels) >= 0:
        labels = [0, 1, 2, 3, 4]  # sleep_stage_5
    else:
        labels = all_labels
    
    cm = confusion_matrix(output_answer, output_pred, labels=labels)
    if class_idx is None:
        specificities = []
        for i in range(len(cm)):
            TN = np.sum(cm) - (np.sum(cm[i, :]) + np.sum(cm[:, i]) - cm[i, i])
            FP = np.sum(cm[:, i]) - cm[i, i]
            specificities.append(TN / (TN + FP) if (TN + FP) > 0 else 0)
        return np.mean(specificities) if specificities else 0
    else:
        if class_idx >= len(cm):
            logger.warning(f"Class index {class_idx} out of range for confusion matrix of size {len(cm)}")
            return 0
        TN = np.sum(cm) - (np.sum(cm[class_idx, :]) + np.sum(cm[:, class_idx]) - cm[class_idx, class_idx])
        FP = np.sum(cm[:, class_idx]) - cm[class_idx, class_idx]
        return TN / (TN + FP) if (TN + FP) > 0 else 0


# def ppv(output_answer, output_pred):
#     TP, TN, FP, FN = calculate_confusion_matrix(output_answer, output_pred)
#     return TP / (TP + FP)

# def npv(output_answer, output_pred):
#     TP, TN, FP, FN = calculate_confusion_matrix(output_answer, output_pred)
#     return TN / (TN + FN)

def balanced_accuracy(output_answer, output_pred):
    if not output_answer or not output_pred:
        logger.warning("Empty data for balanced accuracy calculation")
        return 0
    
    return (sensitivity(output_answer, output_pred) + specificity(output_answer, output_pred)) / 2

def kappa(output_answer, output_pred):
    """
    Cohen's Kappa 점수 계산
    """
    output_answer, output_pred = sanitize_sleep_stage_labels(output_answer, output_pred)
    if not output_answer or not output_pred:
        logger.warning("Empty data for kappa calculation after sanitizing labels")
        return 0
    return cohen_kappa_score(output_answer, output_pred)

# Deming regression functions
def deming_regression_coef(output_answer, output_pred, delta=1):
    x_mean = np.mean(output_answer)
    y_mean = np.mean(output_pred)
    
    n = len(output_answer)
    if n < 2:
        raise ValueError("Need at least 2 data points for Deming regression")
    
    Sxy = np.sum((output_answer - x_mean) * (output_pred - y_mean)) / (n - 1)
    Sxx = np.sum((output_answer - x_mean) ** 2) / (n - 1)
    Syy = np.sum((output_pred - y_mean) ** 2) / (n - 1)
    
    # Division by zero check
    if abs(Sxy) < 1e-10:
        logger.warning("Sxy is too small, using fallback calculation")
        # Fallback: use simple linear regression slope
        beta = Syy / Sxx if Sxx > 1e-10 else 1.0
    else:
        discriminant = (Syy - Sxx)**2 + 4 * delta * Sxy**2
        if discriminant < 0:
            logger.warning("Negative discriminant in Deming regression, using fallback")
            beta = Syy / Sxx if Sxx > 1e-10 else 1.0
        else:
            beta = (Syy - Sxx + np.sqrt(discriminant)) / (2 * Sxy)
    
    alpha = y_mean - beta * x_mean
    
    # Residual standard error
    residuals = output_pred - (alpha + beta * output_answer)
    rss = np.sum(residuals ** 2)
    df = n - 2  # degrees of freedom
    if df <= 0:
        raise ValueError("Not enough degrees of freedom for Deming regression")
    
    mse = rss / df
    if Sxx < 1e-10:
        logger.warning("Sxx is too small, setting se_beta and se_alpha to large values")
        se_beta = 1e10
        se_alpha = 1e10
    else:
        se_beta = np.sqrt(mse / Sxx)
        se_alpha = np.sqrt(mse * (1 / n + x_mean**2 / Sxx))
    
    # t-statistics
    t_beta = beta / se_beta
    t_alpha = alpha / se_alpha
    
    # p-values
    p_beta = 2 * (1 - stats.t.cdf(np.abs(t_beta), df))
    p_alpha = 2 * (1 - stats.t.cdf(np.abs(t_alpha), df))
    
    # Confidence intervals
    ci_beta = [beta - stats.t.ppf(1 - 0.05 / 2, df) * se_beta, beta + stats.t.ppf(1 - 0.05 / 2, df) * se_beta]
    ci_alpha = [alpha - stats.t.ppf(1 - 0.05 / 2, df) * se_alpha, alpha + stats.t.ppf(1 - 0.05 / 2, df) * se_alpha]
    
    return alpha, beta, p_alpha, p_beta, ci_alpha, ci_beta

def bootstrap_confidence_intervals(output_answer, output_pred, num_bootstrap=1000, alpha=0.05):
    n = len(output_answer)
    indices = np.arange(n)
    bootstrap_betas = []
    
    for _ in range(num_bootstrap):
        sample_indices = np.random.choice(indices, n, replace=True)
        sample_x = output_answer[sample_indices]
        sample_y = output_pred[sample_indices]
        _, beta, _, _, _, _ = deming_regression_coef(sample_x, sample_y)
        bootstrap_betas.append(beta)
    
    bootstrap_betas = np.sort(bootstrap_betas)
    lower_bound = np.percentile(bootstrap_betas, 100 * (alpha / 2))
    upper_bound = np.percentile(bootstrap_betas, 100 * (1 - alpha / 2))
    
    return lower_bound, upper_bound

def deming_regression(output_answer, output_pred):
    parameter_name = get_current_parameter_name()  # Get the current parameter name

    if not output_answer or not output_pred:
        logger.warning(f"Empty data for Deming regression for parameter {parameter_name}")
        return {"intercept":"N/A", "slope":"N/A", "p_intercept":"N/A", "p_slope":"N/A", "ci_intercept":('None', 'None'), "ci_slope":('None', 'None')}

    # 짧은 쪽을 기준으로 맞춤
    min_length = min(len(output_answer), len(output_pred))
    if min_length < 2:
        logger.warning(f"Not enough data for meaningful Deming regression for parameter {parameter_name}. Need at least 2 points.")
        return {"intercept":"N/A", "slope":"N/A", "p_intercept":"N/A", "p_slope":"N/A", "ci_intercept":('None', 'None'), "ci_slope":('None', 'None')}

    output_answer = output_answer[:min_length]
    output_pred = output_pred[:min_length]

    # Ensure output_answer and output_pred are numpy arrays
    output_answer = np.array(output_answer)
    output_pred = np.array(output_pred)

    # Deming 회귀 수행
    try:
        alpha, beta, p_alpha, p_beta, ci_alpha, ci_beta = deming_regression_coef(output_answer, output_pred)
        return {"intercept":alpha, "slope":beta, "p_intercept":p_alpha, "p_slope":p_beta, "ci_intercept":ci_alpha, "ci_slope":ci_beta}
    except (ValueError, ZeroDivisionError) as e:
        logger.error(f"Error in Deming regression for parameter {parameter_name}: {e}")
        return {"intercept":"N/A", "slope":"N/A", "p_intercept":"N/A", "p_slope":"N/A", "ci_intercept":('None', 'None'), "ci_slope":('None', 'None')}

def bland_altman(group1_merged_data, group2_merged_data, grouping, submit_id, submit_num):
    
    if not group1_merged_data or not group2_merged_data:
        logger.warning("🚫 One or both group_merged_data is empty — skipping Bland-Altman plot")
        return {}
    
    # 데이터 구조 검증
    if not isinstance(group1_merged_data, dict) or not isinstance(group2_merged_data, dict):
        logger.error(f"Invalid data type: group1_merged_data={type(group1_merged_data)}, group2_merged_data={type(group2_merged_data)}")
        return {}
    
    # 키 검증
    if not group1_merged_data.keys() or not group2_merged_data.keys():
        logger.warning("🚫 One or both group_merged_data has no keys — skipping Bland-Altman plot")
        return {}
    
    file_path_dict = {}
    
    # 'grouping' 인자를 기반으로 그룹 레이블을 동적으로 설정
    if "bmi" in grouping.lower():
        group1_label = "Obese"
        group2_label = "Not Obese"
    elif "age" in grouping.lower():
        group1_label = "Adult"
        group2_label = "Child"
    else:
        # 기본 그룹 레이블 (매칭되지 않는 경우)
        group1_label = "Group 1"
        group2_label = "Group 2"
    
    for parameter_name in group1_merged_data.keys():

        # 정답값과 예측값 얻기 - 안전한 접근
        try:
            output_answer1 = group1_merged_data[parameter_name].get('actual_values', [])
            output_pred1 = group1_merged_data[parameter_name].get('predicted_values', [])
            output_answer2 = group2_merged_data[parameter_name].get('actual_values', [])
            output_pred2 = group2_merged_data[parameter_name].get('predicted_values', [])
            
            # 데이터 유효성 검사
            if not output_answer1 or not output_pred1 or not output_answer2 or not output_pred2:
                logger.warning(f"Empty data for parameter {parameter_name} - skipping Bland-Altman plot")
                continue
                
            if len(output_answer1) != len(output_pred1) or len(output_answer2) != len(output_pred2):
                logger.warning(f"Data length mismatch for parameter {parameter_name} - skipping Bland-Altman plot")
                continue
                
        except (KeyError, TypeError, AttributeError) as e:
            logger.error(f"Error accessing data for parameter {parameter_name}: {e}")
            continue

        # submit_id = os.getenv("SUBMIT_ID")  # 환경변수에서 submit_id 가져오기
        save_dir = get_save_directory(submit_id, submit_num)
        logger.debug(f"bland_altman save_dir~~: {save_dir}")

        # 정답값과 예측값을 numpy 배열로 변환
        output_answer1 = np.array(output_answer1)
        output_pred1 = np.array(output_pred1)
        output_answer2 = np.array(output_answer2)
        output_pred2 = np.array(output_pred2)

        # 빈 플롯을 그릴 조건 체크
        if (output_answer1.size < 2 and output_pred1.size < 2 and 
            output_answer2.size < 2 and output_pred2.size < 2): 
            logger.warning(f"Not enough data for meaningful Bland-Altman plot for parameter {parameter_name}. Plotting empty plot.")
            plt.figure()
            plt.scatter([], [])  # 빈 플롯
            plt.xlabel('Mean of Two Measurements')
            plt.ylabel('Difference Between Measurements')
            plt.title(f'Bland-Altman Plot for {parameter_name} (Not enough data)')
            file_path = os.path.join(save_dir, f'bland_altman_plot_{parameter_name}_{grouping}_not_enough_data.png')
            plt.savefig(file_path)
            plt.close()
            file_path_dict[parameter_name] = file_path
            continue

        # 각각의 경우에 대한 plot 그리기
        if (output_answer1.size < 2 or output_pred1.size < 2) and output_answer2.size >= 2 and output_pred2.size >= 2:
            logger.warning(f"Not enough data for Group 1 for parameter {parameter_name}. Plotting Bland-Altman plot for Group 2 only.")
            group2_diff = output_pred2 - output_answer2
            group2_mean = (output_answer2 + output_pred2) / 2

            plt.figure(figsize=(7, 7))
            plt.scatter(group2_mean, group2_diff, color='green', label='Group 2', alpha=0.5)

            mean_diff_group2 = np.mean(group2_diff)
            loa_group2 = 1.96 * np.std(group2_diff)

            # y축 범위를 가져오기
            y_min, y_max = plt.gca().get_ylim()

            # y축 범위의 1%를 아래쪽 위치 조정에 사용
            y_offset = 0.01 * (y_max - y_min)

            # x축 범위 가져오기
            x_min, x_max = plt.gca().get_xlim()

            # 10% 오프셋 계산
            x_offset_left = 0.1 * (x_max - x_min)  # 왼쪽 오프셋
            x_offset_right = 0.1 * (x_max - x_min)  # 오른쪽 오프셋

            # 그룹 2 텍스트 배치 조정 (해당 선 아래 오른쪽)
            mean_text2 = plt.text(x_max - x_offset_right, mean_diff_group2 - y_offset, f'Mean: {mean_diff_group2:.2f}', color='green', va='top', ha='right')
            upper_text2 = plt.text(x_max - x_offset_right, mean_diff_group2 + loa_group2 - y_offset, f'+1.96 SD: {mean_diff_group2 + loa_group2:.2f}', color='green', va='top', ha='right')
            lower_text2 = plt.text(x_max - x_offset_right, mean_diff_group2 - loa_group2 - y_offset, f'-1.96 SD: {mean_diff_group2 - loa_group2:.2f}', color='green', va='top', ha='right')

            plt.axhline(mean_diff_group2, color='green', linestyle='-', label=f'Mean Difference ({group2_label})')
            plt.axhline(mean_diff_group2 + loa_group2, color='green', linestyle=':')
            plt.axhline(mean_diff_group2 - loa_group2, color='green', linestyle=':')
            plt.axhline(0, color='black', linewidth=0.5)
            plt.xlabel('Mean of Two Measurements') 
            plt.ylabel('Difference Between Measurements')
            plt.title(f'Bland-Altman Plot for {grouping.upper()} (Group 2 Only)')

            # 범례 설정
            line4 = Line2D([0], [0], color='green', lw=2, linestyle='-')  # Group 2 Mean
            line5 = Line2D([0], [0], color='green', lw=2, linestyle='--')  # Group 2 +1.96 SD
            line6 = Line2D([0], [0], color='green', lw=2, linestyle='--')  # Group 2 -1.96 SD

            plt.legend(
                [
                    line4, line5, line6
                ],
                [
                    f'{group2_label}\nMean Difference: {mean_diff_group2:.2f}', 
                    f'+1.96 SD: {mean_diff_group2 + loa_group2:.2f}',
                    f'-1.96 SD: {mean_diff_group2 - loa_group2:.2f}'
                ],
                loc='upper left',
                bbox_to_anchor=(0, 1.4)  # 범례를 그래프 외부로 이동
            )

            file_path = os.path.join(save_dir, f'bland_altman_plot_{parameter_name}_{grouping}_group2_only.png')
            plt.savefig(file_path, bbox_inches='tight', bbox_extra_artists=[plt.gca().legend_, mean_text2, upper_text2, lower_text2])
            plt.close()
            file_path_dict[parameter_name] = file_path
            continue
        
        if (output_answer2.size < 2 or output_pred2.size < 2) and output_answer1.size >= 2 and output_pred1.size >= 2:
            logger.warning(f"Not enough data for Group 2 for parameter {parameter_name}. Plotting Bland-Altman plot for Group 1 only.")
            group1_diff = output_pred1 - output_answer1
            group1_mean = (output_answer1 + output_pred1) / 2

            plt.figure(figsize=(7, 7))
            plt.scatter(group1_mean, group1_diff, color='blue', label='Group 1', alpha=0.5)

            mean_diff_group1 = np.mean(group1_diff)
            loa_group1 = 1.96 * np.std(group1_diff)

            # y축 범위를 가져오기
            y_min, y_max = plt.gca().get_ylim()

            # y축 범위의 1%를 아래쪽 위치 조정에 사용
            y_offset = 0.01 * (y_max - y_min)

            # x축 범위 가져오기
            x_min, x_max = plt.gca().get_xlim()

            # 10% 오프셋 계산
            x_offset_left = 0.1 * (x_max - x_min)  # 왼쪽 오프셋
            x_offset_right = 0.1 * (x_max - x_min)  # 오른쪽 오프셋

            # 그룹 1 텍스트 배치 조정 (해당 선 아래 왼쪽)
            mean_text1 = plt.text(x_min + x_offset_left, mean_diff_group1 - y_offset, f'Mean: {mean_diff_group1:.2f}', color='blue', va='top', ha='left')
            upper_text1 = plt.text(x_min + x_offset_left, mean_diff_group1 + loa_group1 - y_offset, f'+1.96 SD: {mean_diff_group1 + loa_group1:.2f}', color='blue', va='top', ha='left')
            lower_text1 = plt.text(x_min + x_offset_left, mean_diff_group1 - loa_group1 - y_offset, f'-1.96 SD: {mean_diff_group1 - loa_group1:.2f}', color='blue', va='top', ha='left')

            plt.axhline(mean_diff_group1, color='blue', linestyle='-', label=f'Mean Difference ({group1_label})')
            plt.axhline(mean_diff_group1 + loa_group1, color='blue', linestyle=':')
            plt.axhline(mean_diff_group1 - loa_group1, color='blue', linestyle=':')
            plt.axhline(0, color='black', linewidth=0.5)
            plt.xlabel('Mean of Two Measurements') 
            plt.ylabel('Difference Between Measurements')
            plt.title(f'Bland-Altman Plot for {grouping.upper()} (Group 1 Only)')

            # 범례 설정
            line1 = Line2D([0], [0], color='blue', lw=2, linestyle='-')  # Group 1 Mean
            line2 = Line2D([0], [0], color='blue', lw=2, linestyle='--')  # Group 1 +1.96 SD
            line3 = Line2D([0], [0], color='blue', lw=2, linestyle='--')  # Group 1 -1.96 SD

            plt.legend(
                [
                    line1, line2, line3
                ],
                [
                    f'{group1_label}\nMean Difference: {mean_diff_group1:.2f}', 
                    f'+1.96 SD: {mean_diff_group1 + loa_group1:.2f}',
                    f'-1.96 SD: {mean_diff_group1 - loa_group1:.2f}'
                ],
                loc='upper left',
                bbox_to_anchor=(0, 1.4)  # 범례를 그래프 외부로 이동
            )

            file_path = os.path.join(save_dir, f'bland_altman_plot_{parameter_name}_{grouping}_group1_only.png')
            plt.savefig(file_path, bbox_inches='tight', bbox_extra_artists=[plt.gca().legend_, mean_text1, upper_text1, lower_text1])
            plt.close()
            file_path_dict[parameter_name] = file_path
            continue


        # 두 그룹의 차이 계산
        group1_diff = output_pred1 - output_answer1
        group2_diff = output_pred2 - output_answer2
        
        # 평균 계산
        group1_mean = (output_answer1 + output_pred1) / 2
        group2_mean = (output_answer2 + output_pred2) / 2

        # Bland-Altman plot 생성
        plt.figure(figsize=(7, 7))

        # 첫 번째 그룹 plot
        plt.scatter(group1_mean, group1_diff, color='blue', label='Group 1', alpha=0.5)
        # 두 번째 그룹 plot
        plt.scatter(group2_mean, group2_diff, color='green', label='Group 2', alpha=0.5)

        # 평균 차이와 ±1.96 SD 계산
        mean_diff_group1 = np.mean(group1_diff)
        loa_group1 = 1.96 * np.std(group1_diff)
        mean_diff_group2 = np.mean(group2_diff)
        loa_group2 = 1.96 * np.std(group2_diff)
        
        # y축 범위를 가져오기
        y_min, y_max = plt.gca().get_ylim()

        # y축 범위의 1%를 아래쪽 위치 조정에 사용
        y_offset = 0.01 * (y_max - y_min)

        # x축 범위 가져오기
        x_min, x_max = plt.gca().get_xlim()

        # 10% 오프셋 계산
        x_offset_left = 0.1 * (x_max - x_min)  # 왼쪽 오프셋
        x_offset_right = 0.1 * (x_max - x_min)  # 오른쪽 오프셋

        # 그룹 1 텍스트 배치 조정 (해당 선 아래 왼쪽)
        mean_text1 = plt.text(x_min + x_offset_left, mean_diff_group1 - y_offset, f'Mean: {mean_diff_group1:.2f}', color='blue', va='top', ha='left')
        upper_text1 = plt.text(x_min + x_offset_left, mean_diff_group1 + loa_group1 - y_offset, f'+1.96 SD: {mean_diff_group1 + loa_group1:.2f}', color='blue', va='top', ha='left')
        lower_text1 = plt.text(x_min + x_offset_left, mean_diff_group1 - loa_group1 - y_offset, f'-1.96 SD: {mean_diff_group1 - loa_group1:.2f}', color='blue', va='top', ha='left')

        # 그룹 2 텍스트 배치 조정 (해당 선 아래 오른쪽)
        mean_text2 = plt.text(x_max - x_offset_right, mean_diff_group2 - y_offset, f'Mean: {mean_diff_group2:.2f}', color='green', va='top', ha='right')
        upper_text2 = plt.text(x_max - x_offset_right, mean_diff_group2 + loa_group2 - y_offset, f'+1.96 SD: {mean_diff_group2 + loa_group2:.2f}', color='green', va='top', ha='right')
        lower_text2 = plt.text(x_max - x_offset_right, mean_diff_group2 - loa_group2 - y_offset, f'-1.96 SD: {mean_diff_group2 - loa_group2:.2f}', color='green', va='top', ha='right')


        # 그래프 선 및 텍스트
        plt.axhline(mean_diff_group1, color='blue', linestyle='-', label=f'Mean Difference ({group1_label})')
        plt.axhline(mean_diff_group1 + loa_group1, color='blue', linestyle=':')
        plt.axhline(mean_diff_group1 - loa_group1, color='blue', linestyle=':')

        plt.axhline(mean_diff_group2, color='green', linestyle='-', label=f'Mean Difference ({group2_label})')
        plt.axhline(mean_diff_group2 + loa_group2, color='green', linestyle=':')
        plt.axhline(mean_diff_group2 - loa_group2, color='green', linestyle=':')
        plt.axhline(0, color='black', linewidth=0.5)
        plt.xlabel('Mean of Two Measurements') 
        plt.ylabel('Difference Between Measurements')

        # 범례 설정
        line1 = Line2D([0], [0], color='blue', lw=2, linestyle='-')  # Group 1 Mean
        line2 = Line2D([0], [0], color='blue', lw=2, linestyle='--')  # Group 1 +1.96 SD
        line3 = Line2D([0], [0], color='blue', lw=2, linestyle='--')  # Group 1 -1.96 SD
        line4 = Line2D([0], [0], color='green', lw=2, linestyle='-')  # Group 2 Mean
        line5 = Line2D([0], [0], color='green', lw=2, linestyle='--')  # Group 2 +1.96 SD
        line6 = Line2D([0], [0], color='green', lw=2, linestyle='--')  # Group 2 -1.96 SD

        plt.legend(
            [
                line1, line2, line3,
                line4, line5, line6
            ],
            [
                f'{group1_label}\nMean Difference: {mean_diff_group1:.2f}', 
                f'+1.96 SD: {mean_diff_group1 + loa_group1:.2f}',
                f'-1.96 SD: {mean_diff_group1 - loa_group1:.2f}',
                f'{group2_label}\nMean Difference: {mean_diff_group2:.2f}', 
                f'+1.96 SD: {mean_diff_group2 + loa_group2:.2f}',
                f'-1.96 SD: {mean_diff_group2 - loa_group2:.2f}'
            ],
            loc='upper left',
            bbox_to_anchor=(0, 1.4)  # 범례를 그래프 외부로 이동
        )
        plt.title(f'Bland-Altman Plot for {grouping.upper()}')
        
        # 그래프 저장
        file_path = os.path.join(save_dir, f'bland_altman_plot_{parameter_name}_{grouping}.png')
        plt.savefig(file_path, bbox_inches='tight', bbox_extra_artists=[plt.gca().legend_, mean_text1, upper_text1, lower_text1, mean_text2, upper_text2, lower_text2])
        plt.close()

        file_path_dict[parameter_name] = file_path

    return file_path_dict


def bland_altman_overall(merged_data, submit_id, submit_num):
    """Full-cohort Bland-Altman for continuous outputs (e.g. AHI regression)."""
    if not merged_data or not isinstance(merged_data, dict):
        return {}

    save_dir = get_save_directory(submit_id, submit_num)
    file_path_dict = {}

    for parameter_name, data in merged_data.items():
        if not isinstance(data, dict):
            continue
        try:
            actual = np.asarray(data.get("actual_values", []), dtype=float)
            pred = np.asarray(data.get("predicted_values", []), dtype=float)
        except (TypeError, ValueError):
            continue

        min_len = min(len(actual), len(pred))
        if min_len < 2:
            logger.warning(
                f"Not enough data for overall Bland-Altman ({parameter_name})"
            )
            continue

        actual = actual[:min_len]
        pred = pred[:min_len]
        mask = np.isfinite(actual) & np.isfinite(pred)
        actual = actual[mask]
        pred = pred[mask]
        if len(actual) < 2:
            continue

        diff = pred - actual
        mean = (actual + pred) / 2.0
        mean_diff = float(np.mean(diff))
        loa = 1.96 * float(np.std(diff))

        plt.figure(figsize=(7, 7))
        plt.scatter(mean, diff, color="#0072B2", alpha=0.5, label="All subjects")

        y_min, y_max = plt.gca().get_ylim()
        y_offset = 0.01 * (y_max - y_min)
        x_min, x_max = plt.gca().get_xlim()
        x_offset_left = 0.1 * (x_max - x_min)

        mean_text = plt.text(
            x_min + x_offset_left,
            mean_diff - y_offset,
            f"Mean: {mean_diff:.2f}",
            color="#0072B2",
            va="top",
            ha="left",
        )
        upper_text = plt.text(
            x_min + x_offset_left,
            mean_diff + loa - y_offset,
            f"+1.96 SD: {mean_diff + loa:.2f}",
            color="#0072B2",
            va="top",
            ha="left",
        )
        lower_text = plt.text(
            x_min + x_offset_left,
            mean_diff - loa - y_offset,
            f"-1.96 SD: {mean_diff - loa:.2f}",
            color="#0072B2",
            va="top",
            ha="left",
        )

        plt.axhline(mean_diff, color="#0072B2", linestyle="-")
        plt.axhline(mean_diff + loa, color="#0072B2", linestyle=":")
        plt.axhline(mean_diff - loa, color="#0072B2", linestyle=":")
        plt.axhline(0, color="black", linewidth=0.5)
        plt.xlabel("Mean of Two Measurements")
        plt.ylabel("Difference Between Measurements")
        plt.title(f"Bland-Altman Plot — Overall ({parameter_name.upper()})")

        line1 = Line2D([0], [0], color="#0072B2", lw=2, linestyle="-")
        line2 = Line2D([0], [0], color="#0072B2", lw=2, linestyle="--")
        line3 = Line2D([0], [0], color="#0072B2", lw=2, linestyle="--")
        plt.legend(
            [line1, line2, line3],
            [
                f"Overall\nMean Difference: {mean_diff:.2f}",
                f"+1.96 SD: {mean_diff + loa:.2f}",
                f"-1.96 SD: {mean_diff - loa:.2f}",
            ],
            loc="upper left",
            bbox_to_anchor=(0, 1.35),
        )

        file_path = os.path.join(
            save_dir, f"bland_altman_plot_{parameter_name}_overall.png"
        )
        plt.savefig(
            file_path,
            bbox_inches="tight",
            bbox_extra_artists=[
                plt.gca().legend_,
                mean_text,
                upper_text,
                lower_text,
            ],
        )
        plt.close()
        file_path_dict[parameter_name] = file_path

    return file_path_dict


def _subset_pairs(actual, pred, idxs):
    if not idxs:
        return np.array([]), np.array([])
    try:
        a = np.asarray([actual[i] for i in idxs if i < len(actual)], dtype=float)
        p = np.asarray([pred[i] for i in idxs if i < len(pred)], dtype=float)
    except (TypeError, ValueError, IndexError):
        return np.array([]), np.array([])
    n = min(len(a), len(p))
    if n == 0:
        return np.array([]), np.array([])
    a, p = a[:n], p[:n]
    mask = np.isfinite(a) & np.isfinite(p)
    return a[mask], p[mask]


def _draw_bland_altman_on_ax(ax, actual, pred, title, color="#0072B2"):
    if len(actual) < 2:
        ax.text(
            0.5,
            0.5,
            f"{title}\nN={len(actual)} (insufficient)",
            ha="center",
            va="center",
            transform=ax.transAxes,
            fontsize=9,
        )
        ax.set_xticks([])
        ax.set_yticks([])
        return

    diff = pred - actual
    mean = (actual + pred) / 2.0
    mean_diff = float(np.mean(diff))
    loa = 1.96 * float(np.std(diff)) if len(diff) > 1 else 0.0

    ax.scatter(mean, diff, alpha=0.55, s=18, c=color)
    ax.axhline(mean_diff, color=color, linestyle="-", linewidth=1)
    ax.axhline(mean_diff + loa, color=color, linestyle=":", linewidth=0.9)
    ax.axhline(mean_diff - loa, color=color, linestyle=":", linewidth=0.9)
    ax.axhline(0, color="black", linewidth=0.4)
    ax.set_xlabel("Mean of Two Measurements", fontsize=8)
    ax.set_ylabel("Difference", fontsize=8)
    ax.set_title(f"{title}\nN={len(actual)}  bias={mean_diff:.1f}", fontsize=9)
    ax.tick_params(labelsize=7)


def bland_altman_strata_panels(
    merged_data,
    indices_by_level,
    level_labels,
    grouping,
    submit_id,
    submit_num,
):
    """Multi-panel Bland-Altman (one panel per stratum level)."""
    if not merged_data or not indices_by_level:
        return {}

    save_dir = get_save_directory(submit_id, submit_num)
    file_path_dict = {}
    palette = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00"]

    ordered_levels = [k for k in level_labels if k in indices_by_level]
    if not ordered_levels:
        return {}

    ncol = 2
    nrow = int(np.ceil(len(ordered_levels) / ncol))

    for parameter_name, data in merged_data.items():
        if not isinstance(data, dict):
            continue
        actual = data.get("actual_values", [])
        pred = data.get("predicted_values", [])

        fig, axes = plt.subplots(nrow, ncol, figsize=(10, 4.2 * nrow))
        axes_flat = np.atleast_1d(axes).flatten()

        for ax_idx, level in enumerate(ordered_levels):
            label = level_labels.get(level, level)
            idxs = indices_by_level.get(level) or []
            a, p = _subset_pairs(actual, pred, idxs)
            color = palette[ax_idx % len(palette)]
            _draw_bland_altman_on_ax(axes_flat[ax_idx], a, p, label, color=color)

        for ax_idx in range(len(ordered_levels), len(axes_flat)):
            axes_flat[ax_idx].axis("off")

        fig.suptitle(
            f"Bland-Altman by {grouping.upper()} — {parameter_name.upper()}",
            fontsize=11,
            y=1.02,
        )
        fig.tight_layout()
        file_path = os.path.join(
            save_dir, f"bland_altman_plot_{parameter_name}_{grouping}.png"
        )
        fig.savefig(file_path, bbox_inches="tight")
        plt.close(fig)
        file_path_dict[parameter_name] = file_path

    return file_path_dict