# Air-gapped / lab image: installs from local wheel directories (not in git).
# For public/online builds use fastapi.dockerfile.oss + docker-compose.oss.yml.
FROM python:3.10
WORKDIR /app

# Optional system packages (air-gapped hosts usually skip this)
# RUN apt-get update && apt-get install -y \
#     wget \
#     curl \
#     && rm -rf /var/lib/apt/lists/*

# Install PyTorch-related packages from local wheels
COPY fastapi/app/api/v2/submit/tasks/packages /tmp/packages

# Base packaging tools
RUN pip install --no-cache-dir --no-index /tmp/packages/wheel-0.43.0-py3-none-any.whl \
    && pip install --no-cache-dir --no-index /tmp/packages/setuptools-79.0.0-py3-none-any.whl

# PyTorch dependencies
RUN pip install --no-cache-dir --no-index /tmp/packages/numpy-1.26.4-cp310-cp310-manylinux_2_17_x86_64.manylinux2014_x86_64.whl \
    && pip install --no-cache-dir --no-index /tmp/packages/typing_extensions-4.13.2-py3-none-any.whl \
    && pip install --no-cache-dir --no-index /tmp/packages/sympy-1.13.3-py3-none-any.whl \
    && pip install --no-cache-dir --no-index /tmp/packages/networkx-3.4.2-py3-none-any.whl \
    && pip install --no-cache-dir --no-index /tmp/packages/fsspec-2025.3.2-py3-none-any.whl \
    && pip install --no-cache-dir --no-index /tmp/packages/jinja2-3.1.6-py3-none-any.whl \
    && pip install --no-cache-dir --no-index /tmp/packages/tqdm-4.67.1-py3-none-any.whl \
    && pip install --no-cache-dir --no-index /tmp/packages/packaging-25.0-py3-none-any.whl

# CUDA 11.8 PyTorch wheels
COPY fastapi/app/api/v2/submit/tasks/cuda118_packages /tmp/cuda118_packages

# CUDA 11.8 PyTorch dependencies
RUN pip install --no-cache-dir --no-index /tmp/cuda118_packages/typing_extensions-4.12.2-py3-none-any.whl \
    && pip install --no-cache-dir --no-index /tmp/cuda118_packages/mpmath-1.3.0-py3-none-any.whl \
    && pip install --no-cache-dir --no-index /tmp/cuda118_packages/sympy-1.13.3-py3-none-any.whl \
    && pip install --no-cache-dir --no-index /tmp/cuda118_packages/networkx-3.3-py3-none-any.whl \
    && pip install --no-cache-dir --no-index /tmp/cuda118_packages/fsspec-2024.6.1-py3-none-any.whl \
    && pip install --no-cache-dir --no-index /tmp/cuda118_packages/filelock-3.13.1-py3-none-any.whl

# CUDA 11.8 NVIDIA libraries
RUN pip install --no-cache-dir --no-index /tmp/cuda118_packages/nvidia_cuda_runtime_cu11-11.8.89-py3-none-manylinux1_x86_64.whl \
    && pip install --no-cache-dir --no-index /tmp/cuda118_packages/nvidia_cublas_cu11-11.11.3.6-py3-none-manylinux1_x86_64.whl \
    && pip install --no-cache-dir --no-index /tmp/cuda118_packages/nvidia_cudnn_cu11-8.7.0.84-py3-none-manylinux1_x86_64.whl \
    && pip install --no-cache-dir --no-index /tmp/cuda118_packages/nvidia_cufft_cu11-10.9.0.58-py3-none-manylinux1_x86_64.whl \
    && pip install --no-cache-dir --no-index /tmp/cuda118_packages/nvidia_curand_cu11-10.3.0.86-py3-none-manylinux1_x86_64.whl \
    && pip install --no-cache-dir --no-index /tmp/cuda118_packages/nvidia_cusolver_cu11-11.4.1.48-py3-none-manylinux1_x86_64.whl \
    && pip install --no-cache-dir --no-index /tmp/cuda118_packages/nvidia_cusparse_cu11-11.7.5.86-py3-none-manylinux1_x86_64.whl \
    && pip install --no-cache-dir --no-index /tmp/cuda118_packages/nvidia_nccl_cu11-2.19.3-py3-none-manylinux1_x86_64.whl \
    && pip install --no-cache-dir --no-index /tmp/cuda118_packages/nvidia_nvtx_cu11-11.8.86-py3-none-manylinux1_x86_64.whl \
    && pip install --no-cache-dir --no-index /tmp/cuda118_packages/nvidia_cuda_cupti_cu11-11.8.87-py3-none-manylinux1_x86_64.whl \
    && pip install --no-cache-dir --no-index /tmp/cuda118_packages/nvidia_cuda_nvrtc_cu11-11.8.89-py3-none-manylinux1_x86_64.whl

# CUDA 11.8 PyTorch
RUN pip install --no-cache-dir --no-index /tmp/cuda118_packages/torch-2.2.2+cu118-cp310-cp310-linux_x86_64.whl \
    && pip install --no-cache-dir --no-index /tmp/cuda118_packages/torchvision-0.17.2+cu118-cp310-cp310-linux_x86_64.whl \
    && pip install --no-cache-dir --no-index /tmp/cuda118_packages/torchaudio-2.2.2+cu118-cp310-cp310-linux_x86_64.whl

# Other runtime wheels
RUN pip install --no-cache-dir --no-index /tmp/packages/dnspython-2.6.1-py3-none-any.whl \
    && pip install --no-cache-dir --no-index /tmp/packages/pyEDFlib-0.1.38-cp310-cp310-manylinux_2_17_x86_64.manylinux2014_x86_64.whl \
    && pip install --no-cache-dir --no-index /tmp/packages/pymongo-4.8.0-cp310-cp310-manylinux_2_17_x86_64.manylinux2014_x86_64.whl \
    && pip install --no-cache-dir --no-index /tmp/packages/motor-3.4.0-py3-none-any.whl \
    && pip install --no-cache-dir --no-index /tmp/packages/pandas-2.2.3-cp310-cp310-manylinux_2_17_x86_64.manylinux2014_x86_64.whl \
    && pip install --no-cache-dir --no-index /tmp/packages/scipy-1.10.1-cp310-cp310-manylinux_2_17_x86_64.manylinux2014_x86_64.whl \
    && pip install --no-cache-dir --no-index /tmp/packages/scikit_learn-1.6.1-cp310-cp310-manylinux_2_17_x86_64.manylinux2014_x86_64.whl \
    && pip install --no-cache-dir --no-index /tmp/packages/matplotlib-3.10.1-cp310-cp310-manylinux_2_17_x86_64.manylinux2014_x86_64.whl \
    && pip install --no-cache-dir --no-index /tmp/packages/platformdirs-4.3.7-py3-none-any.whl \
    && pip install --no-cache-dir --no-index /tmp/packages/pooch-1.8.2-py3-none-any.whl \
    && pip install --no-cache-dir --no-index /tmp/packages/mne-1.9.0-py3-none-any.whl

# FastAPI application requirements
COPY fastapi/requirements.txt /app/requirements.txt
RUN pip install -r requirements.txt

# Application code
COPY fastapi /app

# Cleanup temporary wheel copies
RUN rm -rf /tmp/packages

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--log-level", "debug", "--no-access-log"]
