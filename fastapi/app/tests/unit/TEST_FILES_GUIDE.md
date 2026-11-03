# 유닛 테스트 파일 구성 가이드

---

## 파일 구조

```
Z:/fastapi/
├── pytest.ini                          ← asyncio_mode = auto 설정
├── requirements.txt                    ← pytest-asyncio 추가됨
├── run_unit_tests.sh                   ← 실행 스크립트
└── app/tests/unit/
    ├── conftest.py
    ├── test_utils_date.py
    ├── test_utils_password.py
    ├── test_utils_jwt.py
    ├── test_utils_data.py
    ├── test_performance_metrics.py
    ├── test_data_processing.py
    ├── test_utils_tasks.py
    └── test_core_auth.py
```

---

## 실행 방법

```bash
# 컨테이너 실행 후
docker-compose up -d

# 전체 실행
bash run_unit_tests.sh

# 모듈별 실행
bash run_unit_tests.sh performance   # 지표 함수만
bash run_unit_tests.sh processing    # 데이터 처리만
bash run_unit_tests.sh auth          # 인증만
bash run_unit_tests.sh date          # 날짜 유틸만
bash run_unit_tests.sh password      # 비밀번호 유틸만
bash run_unit_tests.sh jwt           # JWT 유틸만
bash run_unit_tests.sh data          # data_utils만
bash run_unit_tests.sh tasks         # utils_tasks만

# 컨테이너 안에서 직접 실행
docker-compose exec fastapi python -m pytest app/tests/unit/ -v --tb=short
```

---

## conftest.py — 공통 fixtures

| fixture | 내용 |
|---------|------|
| `perfect_5` | 5클래스(0~4) 완벽 예측 데이터 (각 클래스 2개씩) |
| `noisy_5` | 5클래스 50% 오분류 데이터 |
| `reg_perfect` | 회귀용 완벽 선형 (y=x) numpy 배열 |
| `reg_noisy` | 노이즈 있는 회귀 데이터 (seed=42) |
| `sample_docs` | 샘플링 테스트용 60개 도큐먼트 (age/bmi/sex/race/severity 포함) |

---

## test_utils_date.py
**대상:** `app/utils/date_utils.validate_date_format`
**외부 의존성:** 없음

| 케이스 | 테스트 내용 |
|--------|------------|
| 정상 | 유효한 날짜, 연초/연말, 윤년(20240229) |
| 형식 오류 | 7자/9자, 구분자(`-`, `/`) 포함, 빈 문자열, 문자열 |
| 논리 오류 | 월 00/13, 일 00/32, 평년 2월 29일, 4월 31일 |

---

## test_utils_password.py
**대상:** `app/utils/password_utils`
**외부 의존성:** `bcrypt`

| 함수 | 테스트 내용 |
|------|------------|
| `validate_password` | 정상(8자/16자), 7자/17자 탈락, 대문자/소문자/숫자/특수문자 각각 없을 때 |
| `hash_password` | 문자열 반환, bcrypt prefix(`$2b$`) 확인, 같은 입력에 매번 다른 해시(salt) |
| `check_password` | 일치/불일치, 대소문자 구별, hash→check 순환 검증 |

---

## test_utils_jwt.py
**대상:** `app/utils/jwt_utils`
**외부 의존성:** `pyjwt`, `fastapi`

| 함수 | 테스트 내용 |
|------|------------|
| `create_access_token` | 문자열 반환, user_id/admin_id payload 보존, exp 필드 존재, 커스텀 만료 시간 |
| `verify_token` | 유효 토큰 정상 반환, 잘못된 토큰 401, 변조 토큰 401, 만료 토큰 401, 빈 문자열 401 |

---

## test_utils_data.py
**대상:** `app/utils/data_utils.clean_data`
**외부 의존성:** 없음

| 케이스 | 테스트 내용 |
|--------|------------|
| 정상 JSON | object, array, nested, number |
| 브래킷 제거 후 파싱 | 앞 `{` 중복, 뒤 `]` 중복, 양쪽 감싸인 경우 |
| 복구 불가 → None | 완전히 잘못된 문자열, 부분 JSON, 빈 문자열 |

---

## test_performance_metrics.py ⭐
**대상:** `app/api/v2/submit/tasks/performance.py`
**외부 의존성:** `numpy`, `scipy`, `scikit-learn`

> **플랫폼 검증의 핵심.** 수면 알고리즘 평가 지표 함수들을 수치 정확도 기준으로 검증한다.

**주의사항**
- `accuracy`, `sensitivity`, `specificity`는 입력값이 0~4 범위이면 labels를 `[0,1,2,3,4]`로 강제 → 5×5 confusion matrix 생성
- 완벽 예측 테스트는 반드시 **5클래스 모두 포함**해야 sensitivity/specificity = 1.0 보장
- `deming_regression_coef`는 Python list가 아닌 **numpy 배열** 입력 필요
- `bootstrap_confidence_intervals`는 dict가 아닌 **(lower, upper) 스칼라 튜플** 반환

| 함수 | 테스트 내용 |
|------|------------|
| `ttest` | 동일 배열 → p=1.0, 차이 큰 배열 → p<0.05, 빈 입력 → 1.0, 길이 불일치 시 min_length truncate |
| `r2` | 완벽 예측 → 1.0, 노이즈 데이터 → 0~1 사이, 빈 입력 → 0 |
| `rmse` | 완벽 예측 → 0.0, 알려진 오차(1.0) 수동 계산 일치, 음수 불가, 빈 입력 → 0 |
| `calculate_confusion_matrix` | 완벽 예측 대각선 합=전체, list of lists 반환, 0~4 입력 시 5×5 강제, 합계=샘플수, 명시적 labels |
| `accuracy` | 전체/클래스별 완벽 → 1.0, 오류 있을 때 0~1, 빈 입력 → 0, 범위 초과 class_idx → 0 |
| `sensitivity` | 5클래스 완벽 → 1.0, 클래스별 완벽 → 1.0, 빈 입력 → 0, float 반환 확인 |
| `specificity` | 5클래스 완벽 → 1.0, 클래스별 완벽 → 1.0, 빈 입력 → 0 |
| `balanced_accuracy` | 완벽 → 1.0, `(sensitivity + specificity) / 2` 와 일치 검증, 빈 입력 → 0 |
| `kappa` | 완벽 → 1.0, -1~1 범위, 빈 입력 → 0, **sklearn `cohen_kappa_score` 결과와 일치** 검증 |
| `deming_regression_coef` | 완벽 선형 slope≈1/intercept≈0, 반환값 6개, CI lower<upper, 데이터 1개 → ValueError |
| `bootstrap_confidence_intervals` | (lower, upper) 반환, lower<upper, 완벽 데이터 CI가 1.0 포함, float 타입 |

---

## test_data_processing.py
**대상:** `app/api/v2/submit/tasks/data_processing.py`
**외부 의존성:** `numpy`, `scipy`

| 함수 | 테스트 내용 |
|------|------------|
| `map_race` | white/black(African American 포함)/asian → 각각 매핑, hispanic/None/빈 문자열/unknown → other, 앞뒤 공백 처리 |
| `compute_sample_size` | 양수 정수 반환, delta 클수록 샘플 작음, power 클수록 샘플 큼, alpha/sigma/delta 0 또는 음수 → None |
| `balanced_stratified_sampling` | 서브그룹 없으면 랜덤 샘플, 데이터보다 많이 요청 시 len(docs)로 제한, 결과 dict 목록, 중복 edf_path 없음 |
| `generate_overall_statistics` | 필수 키 모두 존재, total/age_mean/성별 카운트/비율 계산, male_ratio+female_ratio=1.0, 빈 records |
| `generate_subgroup_reports` | age child(< 18)/adult 분리 정확성, report 필드 구조(n/age_mean/bmi_mean/sex_counts/sample_ratio), race/severity count_info 키 |
| `check_elements` | 모두 정의됨 → [], 미정의 요소 반환, 빈 user_list → [], 전부 미정의 → 전체 반환 |
| `aggregate_cross_results` | dict 반환, subgroup 키(age/bmi 등) 존재, 집계값 구조 검증 |

---

## test_utils_tasks.py
**대상:** `app/api/v2/submit/tasks/utils_tasks.py` 순수 함수
**외부 의존성:** 없음 (stdlib: `ast`, `gzip`, `io`)

| 함수 | 테스트 내용 |
|------|------------|
| `normalize_code` | 공백/개행/탭 제거, 빈 문자열, 멀티라인 코드 |
| `contains_code` | 포함/미포함, 공백 차이 무시하고 동일 코드 인식, 빈 required → 항상 True |
| `get_return_variables` | 단일 변수 반환, tuple return, Return 아닌 노드 → [], `return None` → [] |
| `parse_function` | args+return 파싱, 인수 없음, tuple return, main 없으면 `{}`, 빈 코드, 다른 함수 무시 |
| `decompress_if_needed` | gzip 압축 해제 정상 동작, 비gzip 원본 반환, 매직 넘버(`\x1f\x8b`) 검증, 빈 bytes |

---

## test_core_auth.py
**대상:** `app/core/auth.py`
**외부 의존성:** `fastapi`, `pyjwt` / Redis는 `unittest.mock.patch`로 대체

| 함수 | 테스트 내용 |
|------|------------|
| `get_current_user` | 유효 토큰 → payload 반환, 토큰 없음(None) → 401, 빈 문자열 → 401, 잘못된 토큰 → 401, admin 토큰(user_id 없음) → 400 |
| `get_current_admin` | 유효 admin 토큰 → payload 반환, 토큰 없음 → 401, user 토큰(admin_id 없음) → 400, 잘못된 토큰 → 401 |
| `store_user_session` | `redis.setex("user_session:{id}", 86400, token)` 호출 여부, 키 형식 검증 |
| `logout_user` | `redis.delete("user_session:{id}")` 호출 여부 |

---

## 총 테스트 수

| 파일 | 테스트 수 |
|------|----------|
| test_utils_date.py | 15 |
| test_utils_password.py | 16 |
| test_utils_jwt.py | 11 |
| test_utils_data.py | 9 |
| test_performance_metrics.py | 43 |
| test_data_processing.py | 30 |
| test_utils_tasks.py | 24 |
| test_core_auth.py | 11 |
| **합계** | **159** |
