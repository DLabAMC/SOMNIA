#!/bin/bash
# ============================================================
# 유닛 테스트 실행 스크립트
# 사용법:
#   bash run_unit_tests.sh              # 전체 실행
#   bash run_unit_tests.sh performance  # 특정 모듈만
# ============================================================

set -e

UNIT_DIR="app/tests/unit"

# 모듈 이름 → 파일명 매핑
declare -A TEST_MAP=(
    ["date"]="test_utils_date.py"
    ["password"]="test_utils_password.py"
    ["jwt"]="test_utils_jwt.py"
    ["data"]="test_utils_data.py"
    ["performance"]="test_performance_metrics.py"
    ["processing"]="test_data_processing.py"
    ["tasks"]="test_utils_tasks.py"
    ["auth"]="test_core_auth.py"
)

run_in_docker() {
    local target="$1"
    echo "========================================"
    echo "  Running: $target"
    echo "========================================"
    docker-compose exec -T fastapi \
        python -m pytest "$target" \
        -v \
        --tb=short \
        --no-header \
        -p no:warnings
}

# 컨테이너가 실행 중인지 확인
if ! docker-compose ps | grep -q "fastapi.*Up"; then
    echo "[ERROR] fastapi 컨테이너가 실행 중이지 않습니다."
    echo "먼저 'docker-compose up -d' 를 실행해주세요."
    exit 1
fi

if [ -z "$1" ]; then
    # 전체 실행
    run_in_docker "$UNIT_DIR"
else
    # 특정 모듈 실행
    if [ -n "${TEST_MAP[$1]}" ]; then
        run_in_docker "$UNIT_DIR/${TEST_MAP[$1]}"
    else
        echo "[ERROR] 알 수 없는 모듈: $1"
        echo "사용 가능한 모듈: ${!TEST_MAP[@]}"
        exit 1
    fi
fi
