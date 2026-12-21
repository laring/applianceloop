FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 python3-venv git curl ca-certificates zip unzip gcc \
    kicad kicad-symbols kicad-footprints openjdk-21-jre-headless \
    gcc-arm-none-eabi libnewlib-arm-none-eabi \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY . /app
RUN python3 -m venv --system-site-packages /opt/iiinnow-venv \
    && /opt/iiinnow-venv/bin/python -m pip install --no-cache-dir -r server/requirements.txt \
    && useradd --system --create-home --user-group platform \
    && install -d -o platform -g platform /data
ENV PLATFORM_DATA=/data PATH=/opt/iiinnow-venv/bin:$PATH
VOLUME /data
USER platform
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "server.app:app", "--host", "0.0.0.0", "--port", "8000"]
