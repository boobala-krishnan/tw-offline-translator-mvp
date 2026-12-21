FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    LINGUATW_HOST=0.0.0.0 \
    LINGUATW_PORT=8000 \
    LINGUATW_MODEL_CACHE_DIR=/models \
    LINGUATW_DEVICE=cpu

# PyTorch's CPU wheel needs libgomp at runtime. No ffmpeg/libsndfile is needed:
# the backend decodes WAV with the Python standard library.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt requirements-models.txt ./
# Install the CPU-only PyTorch wheel explicitly so the image does not pull
# multi-gigabyte CUDA libraries. The remaining model requirements are pinned
# in requirements-models.txt; installing them after torch keeps the CPU build.
RUN pip install --upgrade pip \
    && pip install -r requirements.txt \
    && pip install --index-url https://download.pytorch.org/whl/cpu torch==2.16.0 \
    && pip install transformers==5.27.1 sentencepiece==0.2.3 opencc==1.4.2

COPY app.py ./
COPY linguatw ./linguatw

EXPOSE 8000

# Serving stays offline-locked by default; the `linguatw-models` named volume is
# mounted read-only at /models (see docker-compose.yml and README).
CMD ["python", "app.py"]
