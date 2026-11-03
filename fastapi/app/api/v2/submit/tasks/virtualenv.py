import os
import re
import time
import asyncio
import shutil
import sys
import glob
import venv
from fastapi import HTTPException
from .utils_tasks import run_command_with_logging, notify_progress


def _safe_listdir(path):
    """List directory contents; empty if the path is missing (OSS builds have no local wheels)."""
    if not os.path.isdir(path):
        return []
    return os.listdir(path)


async def setup_virtual_environment(temp_venv_dir, txt_file_path, user_id, submit_num, submit_id, total_elapsed_time):
    """Sets up a virtual environment, installs dependencies, and reports progress."""
    
    start_time = time.time()
    pip_executable = os.path.join(temp_venv_dir, "bin", "pip")
    python_executable = os.path.join(temp_venv_dir, "bin", "python")

    try:
        # 가상환경 생성 (시스템 패키지 공유 - pymongo, pyedflib 등은 시스템에서 사용)
        print(f"[DEBUG] 가상환경 생성: {temp_venv_dir}")
        try:
            builder = venv.EnvBuilder(system_site_packages=True, with_pip=True)
            await asyncio.to_thread(builder.create, temp_venv_dir)
            print(f"[DEBUG] 가상환경 생성 성공!")
        except Exception as exc:
            print(f"[DEBUG] 가상환경 생성 실패: {exc}")
            raise HTTPException(status_code=500, detail=f"Failed to create virtualenv: {exc}") from exc

        # 가상환경에서 시스템 패키지 접근 확인
        probe_code = """
import importlib
packages = ["torch", "pyedflib", "numpy", "pandas", "scipy", "sklearn", "matplotlib", "mne"]
for package_name in packages:
    try:
        module = importlib.import_module(package_name)
        print(f"{package_name} 설치됨: {getattr(module, '__version__', 'OK')}")
    except Exception as exc:
        print(f"{package_name} 확인 실패: {exc}")
"""
        returncode, stdout, stderr = await run_command_with_logging([python_executable, "-c", probe_code])
        if stdout:
            print(f"[DEBUG] 시스템 패키지 확인 결과:\n{stdout.strip()}")
        if stderr:
            print(f"[DEBUG] 시스템 패키지 확인 stderr:\n{stderr.strip()}")

        # wheel 디렉토리 경로 정의
        wheel_dir = os.path.join(os.path.dirname(__file__), "packages")
        cuda118_wheel_dir = os.path.join(os.path.dirname(__file__), "cuda118_packages")
        
        # 외부 서버에서 받아온 wheel 파일이 저장될 수 있는 디렉토리 경로들
        external_wheel_dirs = [
            "/shared/external_wheels",  # 공유 디렉토리
            "/app/external_wheels",  # 앱 디렉토리
            os.path.join(os.path.dirname(wheel_dir), "external_wheels"),  # packages와 같은 레벨
        ]
        
        # pip, setuptools, wheel 업그레이드 (로컬 wheel 파일 사용)
        wheel_files = ["wheel-0.43.0-py3-none-any.whl", "setuptools-79.0.0-py3-none-any.whl"]
        wheel_paths = [os.path.join(wheel_dir, wheel_file) for wheel_file in wheel_files if os.path.exists(os.path.join(wheel_dir, wheel_file))]
        missing_bootstrap_wheels = [wheel_file for wheel_file in wheel_files if not os.path.exists(os.path.join(wheel_dir, wheel_file))]
        if wheel_paths:
            wheel_install_command = [pip_executable, "install", *wheel_paths, "--no-cache-dir", "--no-index"]
            returncode, stdout, stderr = await run_command_with_logging(wheel_install_command)
            if returncode != 0:
                print(f"Warning: bootstrap wheel 설치 실패, 계속 진행: {stderr}")
        for wheel_file in missing_bootstrap_wheels:
            print(f"Warning: {wheel_file} wheel 파일을 찾을 수 없습니다.")

        # NumPy 1.26.4 강제 설치 (PyTorch와 호환되는 버전)
        print(f"[DEBUG] NumPy 1.26.4 강제 설치 (PyTorch 호환성)...")
        numpy_wheel = "numpy-1.26.4-cp310-cp310-manylinux_2_17_x86_64.manylinux2014_x86_64.whl"
        numpy_path = os.path.join(wheel_dir, numpy_wheel)
        if os.path.exists(numpy_path):
            print(f"[DEBUG] NumPy 1.26.4 설치: {numpy_path}")
            numpy_install_command = f"{pip_executable} install {numpy_path} --no-cache-dir --no-index --force-reinstall"
            returncode, stdout, stderr = await run_command_with_logging(numpy_install_command)
            if returncode != 0:
                print(f"[DEBUG] NumPy 설치 실패: {stderr}")
            else:
                print(f"[DEBUG] NumPy 설치 성공!")
                # 설치 확인
                numpy_test_command = f"{python_executable} -c \"import numpy; print('NumPy version:', numpy.__version__)\""
                returncode, stdout, stderr = await run_command_with_logging(numpy_test_command)
                if returncode == 0:
                    print(f"[DEBUG] NumPy 설치 확인: {stdout.strip()}")
                else:
                    print(f"[DEBUG] NumPy 설치 확인 실패: {stderr}")
        else:
            print(f"[DEBUG] NumPy wheel 파일을 찾을 수 없음: {numpy_path}")
        
        # requirements.txt 처리
        index_url = None
        extra_index_urls = []
        find_links = []
        package_list = []

        with open(txt_file_path, "r") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue

                if line.startswith("--index-url"):
                    _, index_url = line.split(maxsplit=1)
                elif line.startswith("--extra-index-url"):
                    _, url = line.split(maxsplit=1)
                    extra_index_urls.append(url)
                elif line.startswith("-f"):
                    _, link = line.split(maxsplit=1)
                    find_links.append(link)
                else:
                    package_list.append(line)

        # requirements.txt의 패키지들 처리
        if package_list:
            print(f"[DEBUG] requirements.txt에서 {len(package_list)}개 패키지 발견: {package_list}")

            # Public OSS: no local packages/ → install from PyPI
            if not os.path.isdir(wheel_dir):
                print("[DEBUG] No local packages/; installing requirements from PyPI (OSS path)...")
                for package in package_list:
                    pypi_req_cmd = [pip_executable, "install", "--no-cache-dir", package]
                    returncode, stdout, stderr = await run_command_with_logging(pypi_req_cmd)
                    if returncode != 0:
                        print(f"[WARNING] PyPI install failed for {package}: {stderr}")
                    else:
                        print(f"[DEBUG] PyPI install OK: {package}")
                package_list = []  # skip offline wheel loop below

            # 폐쇄망 환경이므로 wheel 파일이 있는 패키지들만 설치
            wheel_available_packages = []
            wheel_unavailable_packages = []
            
            for package in package_list:
                # 패키지명 추출 (버전 정보 제거)
                package_name = package.split('==')[0].split('>=')[0].split('<=')[0].split('~=')[0]
                # 하이픈과 언더스코어를 모두 매칭 (예: tensorflow-addons와 tensorflow_addons)
                package_name_normalized = package_name.replace('-', '_').replace('_', '-')
                # 해당 패키지의 wheel 파일 찾기 (로컬 packages 디렉토리에서 먼저 검색)
                # 하이픈과 언더스코어 모두 매칭
                wheel_files = []
                for f in _safe_listdir(wheel_dir):
                    if f.endswith('.whl'):
                        # 파일명의 패키지명 부분 추출 (첫 번째 '-' 또는 '_' 전까지)
                        file_pkg_name = f.split('-')[0].split('_')[0]
                        # 원본 패키지명과 정규화된 패키지명 모두 매칭
                        if (file_pkg_name == package_name or 
                            file_pkg_name == package_name.replace('-', '_') or 
                            file_pkg_name == package_name.replace('_', '-')):
                            wheel_files.append(f)
                
                # 로컬에 없으면 외부 디렉토리에서 검색
                if not wheel_files:
                    for ext_dir in external_wheel_dirs:
                        if os.path.exists(ext_dir):
                            ext_wheel_files = []
                            for f in os.listdir(ext_dir):
                                if f.endswith('.whl'):
                                    file_pkg_name = f.split('-')[0].split('_')[0]
                                    if (file_pkg_name == package_name or 
                                        file_pkg_name == package_name.replace('-', '_') or 
                                        file_pkg_name == package_name.replace('_', '-')):
                                        ext_wheel_files.append(f)
                            if ext_wheel_files:
                                # 외부 디렉토리의 파일을 절대 경로로 변환하여 wheel_files에 추가
                                wheel_files = [os.path.join(ext_dir, f) for f in ext_wheel_files]
                                print(f"[DEBUG] 패키지 '{package}' 외부 디렉토리에서 발견: {ext_dir}")
                                break
                
                print(f"[DEBUG] 패키지 '{package}' (이름: '{package_name}') 검색: {len(wheel_files)}개 wheel 파일 발견")
                if wheel_files:
                    # 파일명만 추출 (경로가 포함된 경우)
                    file_names = [os.path.basename(f) if os.path.dirname(f) else f for f in wheel_files]
                    print(f"[DEBUG]   발견된 wheel 파일: {file_names[:3]}")  # 최대 3개만 출력
                    wheel_available_packages.append(package)
                else:
                    wheel_unavailable_packages.append(package)
            
            # wheel 파일이 있는 패키지들 설치
            if wheel_available_packages:
                print(f"[DEBUG] wheel 파일이 있는 패키지들 설치: {wheel_available_packages}")
                for package in wheel_available_packages:
                    package_name = package.split('==')[0].split('>=')[0].split('<=')[0].split('~=')[0]
                    
                    # wheel 파일 검색 (로컬 + 외부 디렉토리)
                    wheel_files = []
                    # 로컬 packages 디렉토리에서 검색 (하이픈과 언더스코어 모두 매칭)
                    for f in _safe_listdir(wheel_dir):
                        if f.endswith('.whl'):
                            file_pkg_name = f.split('-')[0].split('_')[0]
                            if (file_pkg_name == package_name or 
                                file_pkg_name == package_name.replace('-', '_') or 
                                file_pkg_name == package_name.replace('_', '-')):
                                wheel_files.append(os.path.join(wheel_dir, f))
                    
                    # 외부 디렉토리에서도 검색
                    for ext_dir in external_wheel_dirs:
                        if os.path.exists(ext_dir):
                            for f in os.listdir(ext_dir):
                                if f.endswith('.whl'):
                                    file_pkg_name = f.split('-')[0].split('_')[0]
                                    if (file_pkg_name == package_name or 
                                        file_pkg_name == package_name.replace('-', '_') or 
                                        file_pkg_name == package_name.replace('_', '-')):
                                        wheel_files.append(os.path.join(ext_dir, f))
                    
                    # Python 3.12용 wheel 파일들 필터링 (cp312가 포함된 파일 제외)
                    wheel_files = [f for f in wheel_files if 'cp312' not in f]

                    # ✅ NumPy는 PyTorch/torch_scatter와의 호환을 위해 1.x 버전만 사용
                    # requirements.txt 에 numpy>=... 가 있어도, 2.x wheel 은 절대 선택하지 않도록 필터링
                    if package_name == "numpy":
                        def _parse_numpy_version(path: str):
                            name = os.path.basename(path)
                            m = re.search(r"numpy-([\d\.]+)", name)
                            if not m:
                                return (0,)
                            try:
                                return tuple(int(x) for x in m.group(1).split("."))
                            except ValueError:
                                return (0,)

                        wheel_files = [
                            f for f in wheel_files
                            if _parse_numpy_version(f) < (2, 0, 0)
                        ]

                    # 패키지 이름과 정확히 일치하는 파일을 우선 선택 (예: tensorflow-2.17.0이 tensorflow_io_gcs_filesystem보다 우선)
                    # 파일명이 패키지명으로 시작하고 바로 '-' 또는 '_'가 오는 파일을 우선 선택
                    file_names = [os.path.basename(f) for f in wheel_files]
                    # 하이픈과 언더스코어 모두 매칭
                    exact_match = [f for f in wheel_files 
                                 if os.path.basename(f).startswith(f"{package_name}-") or 
                                    os.path.basename(f).startswith(f"{package_name.replace('-', '_')}-") or
                                    os.path.basename(f).startswith(f"{package_name.replace('_', '-')}_")]
                    if exact_match:
                        # 여러 버전이 있으면 최신 버전(버전 번호가 큰 것)을 우선 선택
                        # 파일명에서 버전 번호를 추출하여 정렬 (내림차순)
                        def extract_version(filename):
                            # tensorflow-2.20.0-cp310... 또는 tensorflow_addons-0.23.0... -> 버전 추출
                            basename = os.path.basename(filename)
                            # 하이픈과 언더스코어 모두 매칭
                            patterns = [
                                rf'{re.escape(package_name)}-([\d.]+)',
                                rf'{re.escape(package_name.replace("-", "_"))}-([\d.]+)',
                                rf'{re.escape(package_name.replace("_", "-"))}_([\d.]+)',
                            ]
                            for pattern in patterns:
                                match = re.search(pattern, basename)
                                if match:
                                    # 버전 번호를 튜플로 변환하여 비교 (예: "2.20.0" -> (2, 20, 0))
                                    version_parts = tuple(map(int, match.group(1).split('.')))
                                    return version_parts
                            return (0,)
                        exact_match.sort(key=extract_version, reverse=True)  # 최신 버전 우선
                        wheel_files = exact_match
                    else:
                        # 정확한 일치가 없으면 정렬하여 일관된 선택
                        wheel_files = sorted(wheel_files)
                    
                    if wheel_files:
                        wheel_path = wheel_files[0]  # 이미 절대 경로이므로 그대로 사용
                        print(f"[DEBUG] {package} 설치 시도: {os.path.basename(wheel_path)}")
                        # verbose 옵션 추가하여 상세한 에러 메시지 확인
                        # wheel_dir 및 external_wheel_dirs를 find-links로 추가 (폐쇄망에서 하위 의존성까지 wheel로 설치 가능하게)
                        find_links_dirs = [d for d in [wheel_dir] + list(external_wheel_dirs) if os.path.isdir(d)]
                        wheel_install_command = f"{pip_executable} install {wheel_path} --no-cache-dir --no-index -v"
                        if find_links_dirs:
                            wheel_install_command += " " + " ".join(f"--find-links {d}" for d in find_links_dirs)
                        returncode, stdout, stderr = await run_command_with_logging(wheel_install_command)
                        if returncode != 0:
                            print(f"[ERROR] {package} wheel 설치 실패 (returncode={returncode})")
                            print(f"[ERROR] 설치 명령어: {wheel_install_command}")
                            if stderr:
                                print(f"[ERROR] stderr: {stderr}")
                            if stdout:
                                print(f"[ERROR] stdout: {stdout}")
                            
                            # TensorFlow 설치 실패 시 의존성 자동 설치 시도
                            if package_name == "tensorflow":
                                print(f"[DEBUG] TensorFlow 설치 실패 - 의존성 패키지 자동 설치 시도...")
                                
                                # stderr에서 필요한 패키지 이름 추출
                                missing_deps = []
                                error_text = stderr + stdout
                                
                                # 에러 메시지에서 패키지 이름 추출 (예: "No matching distribution found for astunparse>=1.6.0")
                                # 패턴 1: "No matching distribution found for <package_name>"
                                pattern1 = r'No matching distribution found for\s+([a-zA-Z0-9_-]+)'
                                # 패턴 2: "Could not find a version that satisfies the requirement <package_name>"
                                pattern2 = r'Could not find a version that satisfies the requirement\s+([a-zA-Z0-9_-]+)'
                                
                                for pattern in [pattern1, pattern2]:
                                    matches = re.findall(pattern, error_text, re.IGNORECASE)
                                    for match in matches:
                                        # 버전 정보 제거 (예: "astunparse>=1.6.0" -> "astunparse")
                                        dep_name = match.split('>=')[0].split('<=')[0].split('==')[0].split('~=')[0].split('!=')[0].strip()
                                        if dep_name and dep_name not in missing_deps:
                                            missing_deps.append(dep_name)
                                
                                # TensorFlow 2.20.0의 일반적인 의존성들도 확인 (에러 메시지에 명시되지 않은 경우)
                                common_deps = ["ml_dtypes", "grpcio", "protobuf", "tensorboard", "wrapt", "termcolor", "typing_extensions", "packaging", "astunparse", "flatbuffers", "gast", "google_pasta", "h5py", "keras", "libclang", "opt_einsum", "setuptools"]
                                error_text_lower = error_text.lower()
                                for dep_name in common_deps:
                                    if dep_name not in missing_deps and (dep_name in error_text_lower or f"no matching distribution found for {dep_name}" in error_text_lower):
                                        missing_deps.append(dep_name)
                                
                                # wheel 파일에서 의존성 패키지 찾아서 설치
                                installed_deps = []
                                for dep_name in missing_deps:
                                    # wheel 파일 검색
                                    dep_wheel_files = []
                                    # 패키지 이름 정규화 (하이픈과 언더스코어 모두 매칭)
                                    dep_name_underscore = dep_name.replace('-', '_')
                                    dep_name_hyphen = dep_name.replace('_', '-')
                                    
                                    for f in _safe_listdir(wheel_dir):
                                        if f.endswith('.whl'):
                                            # wheel 파일명에서 패키지 이름 추출 (첫 번째 '-' 전까지)
                                            wheel_pkg_name = f.split('-')[0]
                                            wheel_pkg_name_underscore = wheel_pkg_name.replace('-', '_')
                                            wheel_pkg_name_hyphen = wheel_pkg_name.replace('_', '-')
                                            # 하이픈과 언더스코어 모두 매칭
                                            if (wheel_pkg_name == dep_name or
                                                wheel_pkg_name == dep_name_underscore or
                                                wheel_pkg_name == dep_name_hyphen or
                                                wheel_pkg_name_underscore == dep_name or
                                                wheel_pkg_name_underscore == dep_name_underscore or
                                                wheel_pkg_name_hyphen == dep_name or
                                                wheel_pkg_name_hyphen == dep_name_hyphen):
                                                dep_wheel_files.append(os.path.join(wheel_dir, f))
                                    
                                    # 외부 디렉토리에서도 검색
                                    if not dep_wheel_files:
                                        for ext_dir in external_wheel_dirs:
                                            if os.path.exists(ext_dir):
                                                for f in os.listdir(ext_dir):
                                                    if f.endswith('.whl'):
                                                        wheel_pkg_name = f.split('-')[0]
                                                        wheel_pkg_name_underscore = wheel_pkg_name.replace('-', '_')
                                                        wheel_pkg_name_hyphen = wheel_pkg_name.replace('_', '-')
                                                        if (wheel_pkg_name == dep_name or
                                                            wheel_pkg_name == dep_name_underscore or
                                                            wheel_pkg_name == dep_name_hyphen or
                                                            wheel_pkg_name_underscore == dep_name or
                                                            wheel_pkg_name_underscore == dep_name_underscore or
                                                            wheel_pkg_name_hyphen == dep_name or
                                                            wheel_pkg_name_hyphen == dep_name_hyphen):
                                                            dep_wheel_files.append(os.path.join(ext_dir, f))
                                    
                                    # Python 3.12 필터링
                                    dep_wheel_files = [f for f in dep_wheel_files if 'cp312' not in f]
                                    
                                    # protobuf의 경우 6.x 버전만 선택 (TensorFlow 호환성)
                                    if dep_wheel_files and dep_name == "protobuf":
                                        protobuf_6x_files = []
                                        for f in dep_wheel_files:
                                            # 버전 추출 (예: "protobuf-6.33.5-..." -> (6, 33, 5))
                                            match = re.search(r'protobuf-([\d.]+)', os.path.basename(f))
                                            if match:
                                                version_str = match.group(1)
                                                try:
                                                    version = tuple(map(int, version_str.split('.')))
                                                    if version >= (6, 0, 0):
                                                        protobuf_6x_files.append((version, f))
                                                except ValueError:
                                                    continue
                                        if protobuf_6x_files:
                                            protobuf_6x_files.sort(key=lambda x: x[0], reverse=True)
                                            dep_wheel_path = protobuf_6x_files[0][1]
                                            print(f"[DEBUG] protobuf 6.x 버전 선택: {os.path.basename(dep_wheel_path)}")
                                        else:
                                            print(f"[WARNING] protobuf 6.x 버전을 찾을 수 없습니다. 첫 번째 파일 사용: {dep_wheel_files[0]}")
                                            dep_wheel_path = dep_wheel_files[0]
                                    elif dep_wheel_files:
                                        dep_wheel_path = sorted(dep_wheel_files)[0]  # 최신 버전 선택
                                    
                                    if dep_wheel_files:
                                        print(f"[DEBUG] TensorFlow 의존성 {dep_name} 설치 시도: {os.path.basename(dep_wheel_path)}")
                                        # 의존성 wheel 설치 시, 추가 의존성들을 같은 디렉토리에서 찾을 수 있도록 --find-links 옵션 추가
                                        dep_install_cmd = f"{pip_executable} install {dep_wheel_path} --no-cache-dir --no-index"
                                        # wheel_dir 및 external_wheel_dirs를 find-links로 추가 (폐쇄망에서 하위 의존성까지 wheel로 설치 가능하게)
                                        find_links_dirs = [d for d in [wheel_dir] + list(external_wheel_dirs) if os.path.isdir(d)]
                                        if find_links_dirs:
                                            dep_install_cmd += " " + " ".join(f"--find-links {d}" for d in find_links_dirs)
                                        dep_returncode, dep_stdout, dep_stderr = await run_command_with_logging(dep_install_cmd)
                                        if dep_returncode == 0:
                                            print(f"[DEBUG] {dep_name} 설치 성공")
                                            installed_deps.append(dep_name)
                                        else:
                                            print(f"[WARNING] {dep_name} 설치 실패: {dep_stderr[:200] if dep_stderr else 'unknown error'}")
                                
                                # 의존성 설치 후 TensorFlow 재설치 시도 (최대 5번 반복)
                                max_retries = 5
                                all_installed_deps = set(installed_deps) if installed_deps else set()
                                tensorflow_installed = False
                                
                                for retry_attempt in range(max_retries):
                                    if all_installed_deps or retry_attempt == 0:
                                        if retry_attempt > 0:
                                            print(f"[DEBUG] TensorFlow 재설치 시도 {retry_attempt + 1}/{max_retries} (의존성 {len(all_installed_deps)}개 설치 완료: {sorted(all_installed_deps)})")
                                        else:
                                            print(f"[DEBUG] TensorFlow 재설치 시도 (의존성 {len(all_installed_deps)}개 설치 완료: {sorted(all_installed_deps)})")
                                        
                                        retry_returncode, retry_stdout, retry_stderr = await run_command_with_logging(wheel_install_command)
                                        if retry_returncode == 0:
                                            print(f"[DEBUG] TensorFlow 재설치 성공!")
                                            tensorflow_installed = True
                                            # 설치 확인
                                            test_import = f"{python_executable} -c \"import {package_name}; print('설치 확인:', {package_name}.__version__ if hasattr({package_name}, '__version__') else 'OK')\""
                                            test_returncode, test_stdout, test_stderr = await run_command_with_logging(test_import)
                                            if test_returncode == 0:
                                                print(f"[DEBUG] {package_name} 설치 확인 성공: {test_stdout.strip()}")
                                            break  # 성공했으므로 루프 종료
                                        else:
                                            print(f"[DEBUG] TensorFlow 재설치 실패 (시도 {retry_attempt + 1}/{max_retries})")
                                            if retry_stderr:
                                                print(f"[DEBUG] 재설치 stderr: {retry_stderr[:500]}")
                                            
                                            # 새로운 의존성 추출
                                            retry_error_text = retry_stderr + retry_stdout
                                            new_missing_deps = []
                                            
                                            # 에러 메시지에서 새로운 패키지 이름 추출
                                            for pattern in [pattern1, pattern2]:
                                                matches = re.findall(pattern, retry_error_text, re.IGNORECASE)
                                                for match in matches:
                                                    dep_name = match.split('>=')[0].split('<=')[0].split('==')[0].split('~=')[0].split('!=')[0].strip()
                                                    if dep_name and dep_name not in all_installed_deps and dep_name not in new_missing_deps:
                                                        new_missing_deps.append(dep_name)
                                            
                                            # common_deps에서도 확인
                                            retry_error_text_lower = retry_error_text.lower()
                                            for dep_name in common_deps:
                                                if dep_name not in all_installed_deps and dep_name not in new_missing_deps and (dep_name in retry_error_text_lower or f"no matching distribution found for {dep_name}" in retry_error_text_lower):
                                                    new_missing_deps.append(dep_name)
                                            
                                            if new_missing_deps:
                                                print(f"[DEBUG] 추가 의존성 발견: {new_missing_deps}")
                                                # 새로운 의존성 설치
                                                new_installed = []
                                                for dep_name in new_missing_deps:
                                                    dep_wheel_files = []
                                                    for f in _safe_listdir(wheel_dir):
                                                        if f.endswith('.whl'):
                                                            wheel_pkg_name = f.split('-')[0]
                                                            wheel_pkg_name_underscore = wheel_pkg_name.replace('-', '_')
                                                            wheel_pkg_name_hyphen = wheel_pkg_name.replace('_', '-')
                                                            dep_name_underscore = dep_name.replace('-', '_')
                                                            dep_name_hyphen = dep_name.replace('_', '-')
                                                            if (wheel_pkg_name == dep_name or
                                                                wheel_pkg_name == dep_name_underscore or
                                                                wheel_pkg_name == dep_name_hyphen or
                                                                wheel_pkg_name_underscore == dep_name or
                                                                wheel_pkg_name_underscore == dep_name_underscore or
                                                                wheel_pkg_name_hyphen == dep_name or
                                                                wheel_pkg_name_hyphen == dep_name_hyphen):
                                                                dep_wheel_files.append(os.path.join(wheel_dir, f))
                                                    
                                                    if not dep_wheel_files:
                                                        for ext_dir in external_wheel_dirs:
                                                            if os.path.exists(ext_dir):
                                                                for f in os.listdir(ext_dir):
                                                                    if f.endswith('.whl'):
                                                                        wheel_pkg_name = f.split('-')[0]
                                                                        wheel_pkg_name_underscore = wheel_pkg_name.replace('-', '_')
                                                                        wheel_pkg_name_hyphen = wheel_pkg_name.replace('_', '-')
                                                                        dep_name_underscore = dep_name.replace('-', '_')
                                                                        dep_name_hyphen = dep_name.replace('_', '-')
                                                                        if (wheel_pkg_name == dep_name or
                                                                            wheel_pkg_name == dep_name_underscore or
                                                                            wheel_pkg_name == dep_name_hyphen or
                                                                            wheel_pkg_name_underscore == dep_name or
                                                                            wheel_pkg_name_underscore == dep_name_underscore or
                                                                            wheel_pkg_name_hyphen == dep_name or
                                                                            wheel_pkg_name_hyphen == dep_name_hyphen):
                                                                            dep_wheel_files.append(os.path.join(ext_dir, f))
                                                    
                                                    dep_wheel_files = [f for f in dep_wheel_files if 'cp312' not in f]
                                                    
                                                    if dep_wheel_files:
                                                        dep_wheel_path = sorted(dep_wheel_files)[0]
                                                        print(f"[DEBUG] TensorFlow 의존성 {dep_name} 설치 시도: {os.path.basename(dep_wheel_path)}")
                                                        # 의존성 wheel 설치 시, 추가 의존성들을 같은 디렉토리에서 찾을 수 있도록 --find-links 옵션 추가
                                                        dep_install_cmd = f"{pip_executable} install {dep_wheel_path} --no-cache-dir --no-index"
                                                        # wheel_dir 및 external_wheel_dirs를 find-links로 추가 (폐쇄망에서 하위 의존성까지 wheel로 설치 가능하게)
                                                        find_links_dirs = [d for d in [wheel_dir] + list(external_wheel_dirs) if os.path.isdir(d)]
                                                        if find_links_dirs:
                                                            dep_install_cmd += " " + " ".join(f"--find-links {d}" for d in find_links_dirs)
                                                        dep_returncode, dep_stdout, dep_stderr = await run_command_with_logging(dep_install_cmd)
                                                        if dep_returncode == 0:
                                                            print(f"[DEBUG] {dep_name} 설치 성공")
                                                            new_installed.append(dep_name)
                                                            all_installed_deps.add(dep_name)
                                                        else:
                                                            print(f"[WARNING] {dep_name} 설치 실패: {dep_stderr[:200] if dep_stderr else 'unknown error'}")
                                                
                                                if not new_installed:
                                                    print(f"[ERROR] 추가 의존성 패키지를 찾을 수 없습니다: {new_missing_deps}")
                                                    break  # 더 이상 설치할 의존성이 없으면 종료
                                            else:
                                                print(f"[ERROR] TensorFlow 재설치 실패 - 더 이상 새로운 의존성을 찾을 수 없습니다.")
                                                if retry_stderr:
                                                    print(f"[ERROR] 최종 재설치 stderr: {retry_stderr[:1000]}")
                                                break  # 더 이상 의존성이 없으면 종료
                                    else:
                                        print(f"[ERROR] TensorFlow 의존성 패키지를 찾을 수 없습니다.")
                                        print(f"[ERROR] 필요한 의존성: {missing_deps if missing_deps else ['ml_dtypes', 'grpcio 등']}")
                                        print(f"[ERROR] 외부 서버에서 다운로드 후 packages 디렉토리에 추가하세요:")
                                        print(f"[ERROR]   pip download ml_dtypes grpcio requests --python-version 3.10 --only-binary=:all: -d .")
                                        break
                                
                                if not tensorflow_installed:
                                    print(f"[ERROR] TensorFlow 설치 최종 실패 (최대 {max_retries}번 재시도 완료)")
                                else:
                                    continue  # TensorFlow 설치 성공했으므로 다음 패키지로
                            
                            # stderr와 stdout이 모두 비어있으면 마지막 몇 줄의 로그 확인
                            if not stderr and not stdout:
                                print(f"[ERROR] stderr와 stdout이 모두 비어있습니다. pip install이 실패했지만 에러 메시지를 출력하지 않았습니다.")
                                print(f"[ERROR] wheel 파일 경로: {wheel_path}")
                                print(f"[ERROR] wheel 파일 존재 여부: {os.path.exists(wheel_path)}")
                                if os.path.exists(wheel_path):
                                    print(f"[ERROR] wheel 파일 크기: {os.path.getsize(wheel_path)} bytes")
                        else:
                            print(f"[DEBUG] {package} wheel 설치 성공")
                            # 설치 확인
                            test_import = f"{python_executable} -c \"import {package_name}; print('설치 확인:', {package_name}.__version__ if hasattr({package_name}, '__version__') else 'OK')\""
                            test_returncode, test_stdout, test_stderr = await run_command_with_logging(test_import)
                            if test_returncode == 0:
                                print(f"[DEBUG] {package_name} 설치 확인 성공: {test_stdout.strip()}")
                            else:
                                print(f"[WARNING] {package_name} 설치 확인 실패: {test_stderr}")
                    else:
                        print(f"[DEBUG] {package_name}의 Python 3.10 호환 wheel 파일을 찾을 수 없습니다.")
            
            # wheel 파일이 없는 패키지들은 건너뛰기 (폐쇄망이므로)
            if wheel_unavailable_packages:
                print(f"[WARNING] ⚠️ 다음 패키지들은 wheel 파일이 없어 설치를 건너뜁니다: {wheel_unavailable_packages}")
                print(f"[WARNING] ⚠️ 폐쇄망 환경에서는 wheel 파일이 있는 패키지만 설치 가능합니다.")
                print(f"[WARNING] ⚠️ 이 패키지들이 사용자 코드에서 필요하면, wheel 파일을 packages 디렉토리에 추가하거나 requirements.txt에서 제거하세요.")
                # 중요 패키지(tensorflow 등)가 없으면 경고를 더 강하게
                critical_packages = ["tensorflow", "torch", "pytorch"]
                missing_critical = [pkg for pkg in wheel_unavailable_packages if any(crit in pkg.lower() for crit in critical_packages)]
                if missing_critical:
                    print(f"[ERROR] ❌ 중요 패키지가 누락되었습니다: {missing_critical}")
                    print(f"[ERROR] ❌ 사용자 코드 실행 시 ModuleNotFoundError가 발생할 수 있습니다.")
        else:
            print("[DEBUG] 설치할 requirements.txt 패키지가 없습니다.")
        
        # TensorFlow 설치 후 protobuf 버전 확인 및 재설치 (호환성 보장)
        print(f"[DEBUG] TensorFlow와 protobuf 호환성 확인...")
        tensorflow_check_command = f"{python_executable} -c \"import tensorflow; print('tensorflow:', tensorflow.__version__)\""
        tf_returncode, tf_stdout, tf_stderr = await run_command_with_logging(tensorflow_check_command)
        if tf_returncode == 0:
            print(f"[DEBUG] TensorFlow 설치 확인됨: {tf_stdout.strip()}")
            # protobuf 버전 확인
            protobuf_check_command = f"{python_executable} -c \"import google.protobuf; print('protobuf:', google.protobuf.__version__)\""
            pb_returncode, pb_stdout, pb_stderr = await run_command_with_logging(protobuf_check_command)
            pb_version_str = None
            pb_version = None
            if pb_returncode == 0:
                pb_version_str = pb_stdout.strip().split(':')[-1].strip()
                print(f"[DEBUG] 현재 protobuf 버전: {pb_version_str}")
                # 버전 파싱 (예: "4.25.3" -> (4, 25, 3))
                try:
                    pb_version = tuple(map(int, pb_version_str.split('.')))
                except (ValueError, AttributeError) as e:
                    print(f"[WARNING] protobuf 버전 파싱 실패: {e}")
                    pb_version = None
            
            # runtime_version import 테스트 (protobuf 6.x 이상 필요)
            runtime_version_test = f"{python_executable} -c \"from google.protobuf import runtime_version; print('runtime_version OK')\""
            rv_returncode, rv_stdout, rv_stderr = await run_command_with_logging(runtime_version_test)
            needs_upgrade = False
            
            if rv_returncode != 0:
                print(f"[WARNING] runtime_version import 실패: TensorFlow가 protobuf 6.x 이상을 요구합니다")
                needs_upgrade = True
            elif pb_version is None or pb_version < (6, 0, 0):
                print(f"[WARNING] protobuf 버전 {pb_version_str}이 TensorFlow 2.20.0과 호환되지 않습니다 (>=6.0.0 필요, runtime_version 지원)")
                needs_upgrade = True
            
            # protobuf 버전이 호환되지 않거나 확인 실패 시 재설치
            if needs_upgrade:
                if pb_version_str:
                    print(f"[WARNING] protobuf 버전 {pb_version_str}이 TensorFlow 2.20.0과 호환되지 않습니다 (>=6.0.0 필요)")
                else:
                    print(f"[WARNING] protobuf 버전 확인 실패 또는 TensorFlow 2.20.0과 호환되지 않습니다 (>=6.0.0 필요)")
                # 호환되는 protobuf 버전 찾기 (>=6.0.0, runtime_version 지원)
                compatible_protobuf_wheels = []
                for f in _safe_listdir(wheel_dir):
                    if f.startswith('protobuf-') and f.endswith('.whl') and 'cp312' not in f:
                        # 버전 추출 (예: "protobuf-6.33.5-cp39..." -> "6.33.5")
                        match = re.search(r'protobuf-([\d.]+)', f)
                        if match:
                            version_str = match.group(1)
                            try:
                                version = tuple(map(int, version_str.split('.')))
                                if version >= (6, 0, 0):
                                    compatible_protobuf_wheels.append((version, os.path.join(wheel_dir, f)))
                            except ValueError:
                                continue
                
                # 외부 디렉토리에서도 검색
                for ext_dir in external_wheel_dirs:
                    if os.path.exists(ext_dir):
                        for f in os.listdir(ext_dir):
                            if f.startswith('protobuf-') and f.endswith('.whl') and 'cp312' not in f:
                                match = re.search(r'protobuf-([\d.]+)', f)
                                if match:
                                    version_str = match.group(1)
                                    try:
                                        version = tuple(map(int, version_str.split('.')))
                                        if version >= (6, 0, 0):
                                            compatible_protobuf_wheels.append((version, os.path.join(ext_dir, f)))
                                    except ValueError:
                                        continue
                
                if compatible_protobuf_wheels:
                    # 최신 버전 선택
                    compatible_protobuf_wheels.sort(key=lambda x: x[0], reverse=True)
                    pb_wheel_path = compatible_protobuf_wheels[0][1]
                    print(f"[DEBUG] TensorFlow 호환 protobuf 재설치: {os.path.basename(pb_wheel_path)}")
                    # --no-deps를 사용하여 다른 패키지가 protobuf를 다운그레이드하지 않도록 함
                    pb_reinstall_command = f"{pip_executable} install {pb_wheel_path} --no-cache-dir --no-index --force-reinstall --no-deps --upgrade"
                    find_links_dirs = [d for d in [wheel_dir] + list(external_wheel_dirs) if os.path.isdir(d)]
                    if find_links_dirs:
                        pb_reinstall_command += " " + " ".join(f"--find-links {d}" for d in find_links_dirs)
                    pb_reinstall_returncode, pb_reinstall_stdout, pb_reinstall_stderr = await run_command_with_logging(pb_reinstall_command)
                    if pb_reinstall_returncode == 0:
                        print(f"[DEBUG] protobuf 재설치 성공!")
                        # 재설치 후 버전 확인
                        pb_check_after = f"{python_executable} -c \"import google.protobuf; print('protobuf:', google.protobuf.__version__)\""
                        pb_after_returncode, pb_after_stdout, pb_after_stderr = await run_command_with_logging(pb_check_after)
                        if pb_after_returncode == 0:
                            print(f"[DEBUG] 재설치 후 protobuf 버전: {pb_after_stdout.strip()}")
                        else:
                            print(f"[WARNING] protobuf 재설치 후 버전 확인 실패: {pb_after_stderr[:500]}")
                        # runtime_version 재확인
                        rv_check_after = f"{python_executable} -c \"from google.protobuf import runtime_version; print('runtime_version OK')\""
                        rv_after_returncode, rv_after_stdout, rv_after_stderr = await run_command_with_logging(rv_check_after)
                        if rv_after_returncode == 0:
                            print(f"[DEBUG] runtime_version import 확인 성공!")
                        else:
                            print(f"[WARNING] runtime_version import 여전히 실패: {rv_after_stderr[:500]}")
                    else:
                        print(f"[WARNING] protobuf 재설치 실패: {pb_reinstall_stderr[:500]}")
                else:
                    print(f"[WARNING] TensorFlow 호환 protobuf 버전(>=6.0.0) wheel 파일을 찾을 수 없습니다.")
            else:
                print(f"[DEBUG] protobuf 버전 {pb_version_str}이 TensorFlow와 호환됩니다 (runtime_version 지원 확인됨).")
        
        # pyedflib 설치 (EDF 파일 처리를 위해 필수)
        # pyedflib는 Docker 이미지에 이미 설치되어 있음 (시스템 패키지 사용)
        print(f"[DEBUG] pyedflib는 시스템에서 사용 (Docker 이미지에 미리 설치됨)")
        
        # pymongo는 Docker 이미지에 이미 설치되어 있음 (시스템 패키지 사용)
        print(f"[DEBUG] pymongo는 시스템에서 사용 (Docker 이미지에 미리 설치됨)")
        
        # PyTorch 확인 및 설치
        print(f"[DEBUG] PyTorch 확인 및 설치...")
        torch_test_command = f"{python_executable} -c \"import torch; print('PyTorch version:', torch.__version__)\""
        returncode, stdout, stderr = await run_command_with_logging(torch_test_command)
        if returncode == 0:
            print(f"[DEBUG] 시스템 PyTorch 사용: {stdout.strip()}")
        else:
            print(f"[DEBUG] PyTorch가 없어서 설치합니다...")
            
            # PyTorch 의존성 패키지들을 먼저 설치
            print(f"[DEBUG] PyTorch 의존성 패키지들 먼저 설치...")
            
            # PyTorch 의존성 목록 (순서 중요)
            pytorch_dependencies = [
                "filelock-3.18.0-py3-none-any.whl",
                "mpmath-1.3.0-py3-none-any.whl",
                "sympy-1.13.3-py3-none-any.whl",
                "triton-2.2.0-cp310-cp310-manylinux_2_17_x86_64.manylinux2014_x86_64.whl",
                "networkx-3.4.2-py3-none-any.whl",
                "fsspec-2025.3.2-py3-none-any.whl",
                "typing_extensions-4.13.2-py3-none-any.whl"
            ]
            pytorch_dependency_paths = []
            for dep_wheel in pytorch_dependencies:
                dep_path = os.path.join(wheel_dir, dep_wheel)
                if os.path.exists(dep_path):
                    pytorch_dependency_paths.append(dep_path)
                else:
                    print(f"[DEBUG] {dep_wheel} wheel 파일을 찾을 수 없음: {dep_path}")
            if pytorch_dependency_paths:
                print(f"[DEBUG] PyTorch 의존성 일괄 설치: {len(pytorch_dependency_paths)}개")
                dep_install_command = [pip_executable, "install", *pytorch_dependency_paths, "--no-cache-dir", "--no-index"]
                returncode, stdout, stderr = await run_command_with_logging(dep_install_command)
                if returncode != 0:
                    print(f"[DEBUG] PyTorch 의존성 일괄 설치 실패: {stderr}")
                else:
                    print(f"[DEBUG] PyTorch 의존성 일괄 설치 성공!")
            
            # NVIDIA CUDA 라이브러리들 설치
            pytorch_deps = [
                "nvidia_cuda_runtime_cu11-11.8.89-py3-none-manylinux1_x86_64.whl",
                "nvidia_cublas_cu11-11.11.3.6-py3-none-manylinux1_x86_64.whl",
                "nvidia_cudnn_cu11-8.7.0.84-py3-none-manylinux1_x86_64.whl",
                "nvidia_cufft_cu11-10.9.0.58-py3-none-manylinux1_x86_64.whl",
                "nvidia_curand_cu11-10.3.0.86-py3-none-manylinux1_x86_64.whl",
                "nvidia_cusolver_cu11-11.4.1.48-py3-none-manylinux1_x86_64.whl",
                "nvidia_cusparse_cu11-11.7.5.86-py3-none-manylinux1_x86_64.whl",
                "nvidia_nccl_cu11-2.19.3-py3-none-manylinux1_x86_64.whl",
                "nvidia_nvtx_cu11-11.8.86-py3-none-manylinux1_x86_64.whl",
                "nvidia_cuda_cupti_cu11-11.8.87-py3-none-manylinux1_x86_64.whl",
                "nvidia_cuda_nvrtc_cu11-11.8.89-py3-none-manylinux1_x86_64.whl"
            ]
            pytorch_cuda_paths = []
            for dep_wheel in pytorch_deps:
                dep_path = os.path.join(cuda118_wheel_dir, dep_wheel)
                if os.path.exists(dep_path):
                    pytorch_cuda_paths.append(dep_path)
                else:
                    print(f"[DEBUG] {dep_wheel} wheel 파일을 찾을 수 없음: {dep_path}")
            if pytorch_cuda_paths:
                print(f"[DEBUG] CUDA 의존성 일괄 설치: {len(pytorch_cuda_paths)}개")
                dep_install_command = [pip_executable, "install", *pytorch_cuda_paths, "--no-cache-dir", "--no-index"]
                returncode, stdout, stderr = await run_command_with_logging(dep_install_command)
                if returncode != 0:
                    print(f"[DEBUG] CUDA 의존성 일괄 설치 실패: {stderr}")
                else:
                    print(f"[DEBUG] CUDA 의존성 일괄 설치 성공!")

            # PyTorch를 가상환경에 직접 설치 (Python 3.10용만)
            pytorch_packages = [
                "torch-2.2.2+cu118-cp310-cp310-linux_x86_64.whl"
            ]
            
            for pytorch_wheel in pytorch_packages:
                pytorch_path = os.path.join(cuda118_wheel_dir, pytorch_wheel)
                if os.path.exists(pytorch_path):
                    print(f"[DEBUG] PyTorch 패키지 {pytorch_wheel} 설치: {pytorch_path}")
                    pytorch_install_command = f"{pip_executable} install {pytorch_path} --no-cache-dir --no-index"
                    returncode, stdout, stderr = await run_command_with_logging(pytorch_install_command)
                    if returncode != 0:
                        print(f"[DEBUG] {pytorch_wheel} 설치 실패: {stderr}")
                    else:
                        print(f"[DEBUG] {pytorch_wheel} 설치 성공!")
                        # 실제로 설치되었는지 확인
                        test_torch_command = f"{python_executable} -c \"import torch; print('PyTorch 설치 확인:', torch.__version__)\""
                        returncode, stdout, stderr = await run_command_with_logging(test_torch_command)
                        if returncode == 0:
                            print(f"[DEBUG] PyTorch 설치 확인 성공: {stdout}")
                        else:
                            print(f"[DEBUG] PyTorch 설치 확인 실패: {stderr}")
                else:
                    print(f"[DEBUG] {pytorch_wheel} wheel 파일을 찾을 수 없음: {pytorch_path}")

            # Offline CUDA wheels missing (public OSS): install CPU torch from PyPI
            returncode, stdout, stderr = await run_command_with_logging(torch_test_command)
            if returncode != 0:
                print("[DEBUG] Local CUDA wheels unavailable; installing CPU torch from PyPI...")
                pypi_torch_cmd = [
                    pip_executable,
                    "install",
                    "--no-cache-dir",
                    "--extra-index-url",
                    "https://download.pytorch.org/whl/cpu",
                    "torch==2.2.2",
                ]
                returncode, stdout, stderr = await run_command_with_logging(pypi_torch_cmd)
                if returncode != 0:
                    print(f"[ERROR] PyPI CPU torch install failed: {stderr}")
                else:
                    returncode, stdout, stderr = await run_command_with_logging(torch_test_command)
                    if returncode == 0:
                        print(f"[DEBUG] PyPI CPU torch OK: {stdout.strip()}")
                    else:
                        print(f"[ERROR] torch still importable=False after PyPI install: {stderr}")
                        raise HTTPException(
                            status_code=500,
                            detail="PyTorch is required for submission evaluation but could not be installed. "
                            "Use the OSS image with CPU torch, or place cuda118 wheels for the lab path.",
                        )

        # 자주 필요한 순수 Python/단일 wheel 의존성은 한 번에 설치해 프로세스 수를 줄인다.
        simple_dependency_files = [
            "xlrd-2.0.1-py2.py3-none-any.whl",
            "lazy_loader-0.3-py3-none-any.whl",
            "decorator-5.2.1-py3-none-any.whl",
            "lmdb-1.6.2-cp310-cp310-manylinux_2_17_x86_64.manylinux2014_x86_64.whl",
        ]
        simple_dependency_paths = []
        for dep_file in simple_dependency_files:
            dep_path = os.path.join(wheel_dir, dep_file)
            if os.path.exists(dep_path):
                simple_dependency_paths.append(dep_path)
            else:
                print(f"[DEBUG] 단순 의존성 wheel 파일을 찾을 수 없음: {dep_path}")
        if simple_dependency_paths:
            print(f"[DEBUG] 단순 의존성 일괄 설치 시작: {len(simple_dependency_paths)}개")
            simple_install_command = [pip_executable, "install", *simple_dependency_paths, "--no-cache-dir", "--no-index"]
            returncode, stdout, stderr = await run_command_with_logging(simple_install_command)
            if returncode != 0:
                print(f"[DEBUG] 단순 의존성 일괄 설치 실패: {stderr}")
            else:
                print(f"[DEBUG] 단순 의존성 일괄 설치 성공!")

        # mne 설치 (torcheeg 의존성) - 의존성 무시
        print(f"[DEBUG] mne 설치 시작...")
        mne_path = os.path.join(wheel_dir, "mne-1.9.0-py3-none-any.whl")
        if os.path.exists(mne_path):
            print(f"[DEBUG] mne 설치: {mne_path}")
            # --no-deps 옵션으로 의존성 체크 건너뛰기
            mne_install_command = f"{pip_executable} install {mne_path} --no-cache-dir --no-index --no-deps"
            returncode, stdout, stderr = await run_command_with_logging(mne_install_command)
            if returncode != 0:
                print(f"[DEBUG] mne 설치 실패: {stderr}")
                # 의존성 없이 강제 설치 시도
                print(f"[DEBUG] 의존성 없이 강제 설치 시도...")
                mne_force_install_command = f"{pip_executable} install {mne_path} --no-cache-dir --no-index --no-deps --force-reinstall"
                returncode, stdout, stderr = await run_command_with_logging(mne_force_install_command)
                if returncode != 0:
                    print(f"[DEBUG] mne 강제 설치도 실패: {stderr}")
                else:
                    print(f"[DEBUG] mne 강제 설치 성공!")
            else:
                print(f"[DEBUG] mne 설치 성공!")
            
            # 실제로 설치되었는지 확인
            test_mne_command = f"{python_executable} -c \"import mne; print('mne 설치 확인:', mne.__version__)\""
            returncode, stdout, stderr = await run_command_with_logging(test_mne_command)
            if returncode == 0:
                print(f"[DEBUG] mne 설치 확인 성공: {stdout}")
            else:
                print(f"[DEBUG] mne 설치 확인 실패: {stderr}")
        else:
            print(f"[DEBUG] mne wheel 파일을 찾을 수 없음: {mne_path}")

        # torch_scatter CUDA 11.8 호환 버전 설치
        print(f"[DEBUG] torch_scatter CUDA 11.8 호환 버전 설치 시작...")
        torch_scatter_path = os.path.join(wheel_dir, "torch_scatter-2.1.2+pt22cu118-cp310-cp310-linux_x86_64.whl")
        if os.path.exists(torch_scatter_path):
            print(f"[DEBUG] torch_scatter 설치: {torch_scatter_path}")
            # CPU 전용으로 설치 (CUDA 의존성 무시)
            torch_scatter_install_command = f"{pip_executable} install {torch_scatter_path} --no-cache-dir --no-index --no-deps"
            returncode, stdout, stderr = await run_command_with_logging(torch_scatter_install_command)
            if returncode != 0:
                print(f"[DEBUG] torch_scatter 설치 실패: {stderr}")
                # 강제 설치 시도
                print(f"[DEBUG] torch_scatter 강제 설치 시도...")
                torch_scatter_force_install_command = f"{pip_executable} install {torch_scatter_path} --no-cache-dir --no-index --no-deps --force-reinstall"
                returncode, stdout, stderr = await run_command_with_logging(torch_scatter_force_install_command)
                if returncode != 0:
                    print(f"[DEBUG] torch_scatter 강제 설치도 실패: {stderr}")
                else:
                    print(f"[DEBUG] torch_scatter 강제 설치 성공!")
            else:
                print(f"[DEBUG] torch_scatter 설치 성공!")
            
            # 실제로 설치되었는지 확인
            test_torch_scatter_command = f"{python_executable} -c \"import torch_scatter; print('torch_scatter 설치 확인 성공')\""
            returncode, stdout, stderr = await run_command_with_logging(test_torch_scatter_command)
            if returncode == 0:
                print(f"[DEBUG] torch_scatter 설치 확인 성공: {stdout}")
            else:
                print(f"[DEBUG] torch_scatter 설치 확인 실패: {stderr}")
        else:
            print(f"[DEBUG] torch_scatter wheel 파일을 찾을 수 없음: {torch_scatter_path}")

        # torcheeg transformer 모델 의존성 패키지들 설치
        transformer_dependencies = [
            "einops-*.whl",
            "transformers-*.whl",
            "tokenizers-*.whl", 
            "accelerate-*.whl",
            "datasets-*.whl",
            "sentencepiece-*.whl",
            "protobuf-*.whl",
            "sacremoses-*.whl",
            "regex-*.whl"
        ]
        
        for dep_pattern in transformer_dependencies:
            dep_path = os.path.join(wheel_dir, dep_pattern)
            dep_files = glob.glob(dep_path)
            if dep_files:
                # protobuf의 경우 6.x 버전만 선택 (TensorFlow 호환성)
                if "protobuf" in dep_pattern:
                    protobuf_6x_files = []
                    for f in dep_files:
                        # 버전 추출 (예: "protobuf-6.33.5-..." -> (6, 33, 5))
                        match = re.search(r'protobuf-([\d.]+)', os.path.basename(f))
                        if match:
                            version_str = match.group(1)
                            try:
                                version = tuple(map(int, version_str.split('.')))
                                if version >= (6, 0, 0):
                                    protobuf_6x_files.append((version, f))
                            except ValueError:
                                continue
                    if protobuf_6x_files:
                        protobuf_6x_files.sort(key=lambda x: x[0], reverse=True)
                        dep_file = protobuf_6x_files[0][1]
                        print(f"[DEBUG] protobuf 6.x 버전 선택: {os.path.basename(dep_file)}")
                    else:
                        print(f"[WARNING] protobuf 6.x 버전을 찾을 수 없습니다. 첫 번째 파일 사용: {dep_files[0]}")
                        dep_file = dep_files[0]
                else:
                    dep_file = dep_files[0]
                dep_name = os.path.basename(dep_file).split('-')[0]
                print(f"[DEBUG] {dep_name} 설치 시작...")
                print(f"[DEBUG] {dep_name} 설치: {dep_file}")
                dep_install_command = f"{pip_executable} install {dep_file} --no-cache-dir --no-index"
                returncode, stdout, stderr = await run_command_with_logging(dep_install_command)
                if returncode == 0:
                    print(f"[DEBUG] {dep_name} 설치 성공!")
                else:
                    print(f"[DEBUG] {dep_name} 설치 실패: {stderr}")
                    # Lab-only extras (einops/torcheeg). Missing on OSS → continue.
                    print(f"[DEBUG] {dep_name} optional; continuing without it (OSS/CPU path OK)")
            else:
                print(f"[DEBUG] {dep_pattern} 파일을 찾을 수 없음: {dep_path}")
                print(f"[DEBUG] {dep_pattern} optional; continuing without it (OSS/CPU path OK)")

        # torcheeg 설치 (tar.gz 파일) - 의존성 무시
        print(f"[DEBUG] torcheeg 설치 시작...")
        torcheeg_path = os.path.join(wheel_dir, "torcheeg-1.1.3.tar.gz")
        if os.path.exists(torcheeg_path):
            print(f"[DEBUG] torcheeg 설치: {torcheeg_path}")
            # --no-deps 옵션으로 의존성 체크 건너뛰기
            torcheeg_install_command = f"{pip_executable} install {torcheeg_path} --no-cache-dir --no-index --no-deps"
            returncode, stdout, stderr = await run_command_with_logging(torcheeg_install_command)
            if returncode != 0:
                print(f"[DEBUG] torcheeg 설치 실패: {stderr}")
                # 의존성 없이 강제 설치 시도
                print(f"[DEBUG] 의존성 없이 강제 설치 시도...")
                torcheeg_force_install_command = f"{pip_executable} install {torcheeg_path} --no-cache-dir --no-index --no-deps --force-reinstall"
                returncode, stdout, stderr = await run_command_with_logging(torcheeg_force_install_command)
                if returncode != 0:
                    print(f"[DEBUG] torcheeg 강제 설치도 실패: {stderr}")
                else:
                    print(f"[DEBUG] torcheeg 강제 설치 성공!")
            else:
                print(f"[DEBUG] torcheeg 설치 성공!")
            
            # 실제로 설치되었는지 확인
            test_torcheeg_command = f"{python_executable} -c \"import torcheeg; print('torcheeg 설치 확인:', torcheeg.__version__)\""
            returncode, stdout, stderr = await run_command_with_logging(test_torcheeg_command)
            if returncode == 0:
                print(f"[DEBUG] torcheeg 설치 확인 성공: {stdout}")
            else:
                print(f"[DEBUG] torcheeg 설치 확인 실패: {stderr}")
        else:
            print(f"[DEBUG] torcheeg tar.gz 파일을 찾을 수 없음: {torcheeg_path}")
        
        # 모든 패키지 설치 후 protobuf 버전 최종 확인 및 재설치 (TensorFlow 호환성 보장)
        print(f"[DEBUG] 모든 패키지 설치 후 protobuf 버전 최종 확인...")
        tensorflow_final_check = f"{python_executable} -c \"import tensorflow; print('tensorflow:', tensorflow.__version__)\""
        tf_final_returncode, tf_final_stdout, tf_final_stderr = await run_command_with_logging(tensorflow_final_check)
        if tf_final_returncode == 0:
            protobuf_final_check = f"{python_executable} -c \"import google.protobuf; print('protobuf:', google.protobuf.__version__)\""
            pb_final_returncode, pb_final_stdout, pb_final_stderr = await run_command_with_logging(protobuf_final_check)
            pb_final_version_str = None
            pb_final_version = None
            if pb_final_returncode == 0:
                pb_final_version_str = pb_final_stdout.strip().split(':')[-1].strip()
                print(f"[DEBUG] 최종 확인: 현재 protobuf 버전: {pb_final_version_str}")
                try:
                    pb_final_version = tuple(map(int, pb_final_version_str.split('.')))
                except (ValueError, AttributeError) as e:
                    print(f"[WARNING] protobuf 버전 파싱 실패: {e}")
                    pb_final_version = None
            
            # runtime_version import 테스트 (protobuf 6.x 이상 필요)
            runtime_version_final_test = f"{python_executable} -c \"from google.protobuf import runtime_version; print('runtime_version OK')\""
            rv_final_returncode, rv_final_stdout, rv_final_stderr = await run_command_with_logging(runtime_version_final_test)
            needs_final_upgrade = False
            
            if rv_final_returncode != 0:
                print(f"[WARNING] 최종 확인: runtime_version import 실패: TensorFlow가 protobuf 6.x 이상을 요구합니다")
                needs_final_upgrade = True
            elif pb_final_version is None or pb_final_version < (6, 0, 0):
                print(f"[WARNING] 최종 확인: protobuf 버전 {pb_final_version_str}이 TensorFlow와 호환되지 않습니다 (>=6.0.0 필요, runtime_version 지원)")
                needs_final_upgrade = True
            
            # protobuf 버전이 호환되지 않거나 확인 실패 시 재설치
            if needs_final_upgrade:
                if pb_final_version_str:
                    print(f"[WARNING] 최종 확인: protobuf 버전 {pb_final_version_str}이 TensorFlow와 호환되지 않습니다 (>=6.0.0 필요)")
                else:
                    print(f"[WARNING] 최종 확인: protobuf 버전 확인 실패 또는 TensorFlow와 호환되지 않습니다 (>=6.0.0 필요)")
                # 호환되는 protobuf 버전 찾기 및 재설치 (>=6.0.0, runtime_version 지원)
                compatible_pb_wheels = []
                for f in _safe_listdir(wheel_dir):
                    if f.startswith('protobuf-') and f.endswith('.whl') and 'cp312' not in f:
                        match = re.search(r'protobuf-([\d.]+)', f)
                        if match:
                            version_str = match.group(1)
                            try:
                                version = tuple(map(int, version_str.split('.')))
                                if version >= (6, 0, 0):
                                    compatible_pb_wheels.append((version, os.path.join(wheel_dir, f)))
                            except ValueError:
                                continue
                for ext_dir in external_wheel_dirs:
                    if os.path.exists(ext_dir):
                        for f in os.listdir(ext_dir):
                            if f.startswith('protobuf-') and f.endswith('.whl') and 'cp312' not in f:
                                match = re.search(r'protobuf-([\d.]+)', f)
                                if match:
                                    version_str = match.group(1)
                                    try:
                                        version = tuple(map(int, version_str.split('.')))
                                        if version >= (6, 0, 0):
                                            compatible_pb_wheels.append((version, os.path.join(ext_dir, f)))
                                    except ValueError:
                                        continue
                if compatible_pb_wheels:
                    compatible_pb_wheels.sort(key=lambda x: x[0], reverse=True)
                    pb_final_wheel_path = compatible_pb_wheels[0][1]
                    print(f"[DEBUG] TensorFlow 호환 protobuf 최종 재설치: {os.path.basename(pb_final_wheel_path)}")
                    # --no-deps를 사용하여 다른 패키지가 protobuf를 다운그레이드하지 않도록 함
                    pb_final_reinstall_cmd = f"{pip_executable} install {pb_final_wheel_path} --no-cache-dir --no-index --force-reinstall --no-deps --upgrade"
                    find_links_dirs_final = [d for d in [wheel_dir] + list(external_wheel_dirs) if os.path.isdir(d)]
                    if find_links_dirs_final:
                        pb_final_reinstall_cmd += " " + " ".join(f"--find-links {d}" for d in find_links_dirs_final)
                    pb_final_reinstall_returncode, pb_final_reinstall_stdout, pb_final_reinstall_stderr = await run_command_with_logging(pb_final_reinstall_cmd)
                    if pb_final_reinstall_returncode == 0:
                        print(f"[DEBUG] protobuf 최종 재설치 성공!")
                        # 재설치 후 버전 확인
                        pb_after_final_check = f"{python_executable} -c \"import google.protobuf; print('protobuf:', google.protobuf.__version__)\""
                        pb_after_final_returncode, pb_after_final_stdout, pb_after_final_stderr = await run_command_with_logging(pb_after_final_check)
                        if pb_after_final_returncode == 0:
                            print(f"[DEBUG] 최종 재설치 후 protobuf 버전: {pb_after_final_stdout.strip()}")
                        else:
                            print(f"[WARNING] protobuf 최종 재설치 후 버전 확인 실패: {pb_after_final_stderr[:500]}")
                        # runtime_version 재확인
                        rv_after_final_check = f"{python_executable} -c \"from google.protobuf import runtime_version; print('runtime_version OK')\""
                        rv_after_final_returncode, rv_after_final_stdout, rv_after_final_stderr = await run_command_with_logging(rv_after_final_check)
                        if rv_after_final_returncode == 0:
                            print(f"[DEBUG] 최종 재설치 후 runtime_version import 확인 성공!")
                        else:
                            print(f"[WARNING] 최종 재설치 후 runtime_version import 여전히 실패: {rv_after_final_stderr[:500]}")
                    else:
                        print(f"[WARNING] protobuf 최종 재설치 실패: {pb_final_reinstall_stderr[:500]}")
                else:
                    print(f"[WARNING] TensorFlow 호환 protobuf 버전(>=6.0.0) wheel 파일을 찾을 수 없습니다.")
            else:
                print(f"[DEBUG] 최종 확인: protobuf 버전 {pb_final_version_str}이 TensorFlow와 호환됩니다 (runtime_version 지원 확인됨).")
        
        # requirements.txt에서 설치된 패키지들 확인 (특히 tensorflow)
        print(f"[DEBUG] requirements.txt에서 설치된 패키지들 import 테스트 시작...")
        if package_list:
            for package in package_list:
                package_name = package.split('==')[0].split('>=')[0].split('<=')[0].split('~=')[0]
                # 중요 패키지들만 테스트 (tensorflow, torch 등)
                if package_name in ["tensorflow", "torch", "pytorch", "numpy", "mne", "h5py", "scikit-learn"]:
                    test_import_command = f"{python_executable} -c \"import {package_name}; print('✅ {package_name} import 성공:', {package_name}.__version__ if hasattr({package_name}, '__version__') else 'OK')\""
                    returncode, stdout, stderr = await run_command_with_logging(test_import_command)
                    if returncode == 0:
                        print(f"[DEBUG] ✅ {package_name} import 성공: {stdout.strip()}")
                    else:
                        print(f"[ERROR] ❌ {package_name} import 실패: {stderr}")
                        if package_name == "tensorflow":
                            print(f"[ERROR] ❌ tensorflow가 설치되지 않았거나 import에 실패했습니다.")
                            print(f"[ERROR] ❌ 사용자 코드 실행 시 ModuleNotFoundError가 발생할 수 있습니다.")
        
        # CUDA host libs only on lab GPU images (skip on CPU / OSS)
        cuda_lib_dir = "/usr/local/cuda/lib64"
        if os.path.isdir(cuda_lib_dir):
            print(f"[DEBUG] 가상환경 설정 완료 후 CUDA 설정 시작...")
            activate_script = os.path.join(temp_venv_dir, "bin", "activate")
            if os.path.exists(activate_script):
                cuda_env_lines = [
                    "export CUDA_HOME=/usr/local/cuda",
                    "export LD_LIBRARY_PATH=/usr/local/cuda/lib64:$LD_LIBRARY_PATH",
                    "export PATH=/usr/local/cuda/bin:$PATH",
                ]
                with open(activate_script, "a") as f:
                    f.write("\n# CUDA 환경변수 설정\n")
                    for line in cuda_env_lines:
                        f.write(line + "\n")
                print(f"[DEBUG] CUDA 환경변수를 activate 스크립트에 추가했습니다.")

            cuda_symlinks = [
                ("libcudart.so.11.8.89", "libcudart.so.12"),
                ("libcublas.so.11.11.3.6", "libcublas.so.12"),
                ("libcublas.so.11.11.3.6", "libcublas.so.12.1"),
                ("libcublas.so.11.11.3.6", "libcublas.so.12.1.3.1"),
                ("libcudart.so.11.8.89", "libcudart.so.12.1"),
                ("libcudart.so.11.8.89", "libcudart.so.12.1.105"),
            ]
            for source, target in cuda_symlinks:
                source_path = os.path.join(cuda_lib_dir, source)
                target_path = os.path.join(cuda_lib_dir, target)
                if os.path.exists(source_path) and not os.path.exists(target_path):
                    try:
                        os.symlink(source_path, target_path)
                        print(f"[DEBUG] CUDA 심볼릭 링크 생성: {source} -> {target}")
                    except Exception as e:
                        print(f"[DEBUG] CUDA 심볼릭 링크 생성 실패: {source} -> {target}: {e}")

            activate_script = os.path.join(temp_venv_dir, "bin", "activate")
            if os.path.exists(activate_script):
                torch_scatter_env_lines = [
                    "# torch_scatter CUDA 호환성 설정",
                    "export TORCH_SCATTER_CUDA_VERSION=11.8",
                    "export LD_LIBRARY_PATH=/usr/local/cuda-11.8/lib64:/usr/local/cuda/lib64:$LD_LIBRARY_PATH",
                ]
                with open(activate_script, "a") as f:
                    f.write("\n# torch_scatter CUDA 호환성 설정\n")
                    for line in torch_scatter_env_lines:
                        f.write(line + "\n")
                print(f"[DEBUG] torch_scatter CUDA 호환성 환경변수를 activate 스크립트에 추가했습니다.")
        else:
            print("[DEBUG] No /usr/local/cuda; skipping CUDA env/symlink setup (CPU/OSS path)")

        total_elapsed_time += time.time() - start_time

        return python_executable, total_elapsed_time

    except Exception as e:
        # Cleanup in case of failure
        if os.path.exists(temp_venv_dir):
            shutil.rmtree(temp_venv_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=str(e))
