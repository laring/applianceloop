# 未在本环境构建验证；依赖与沙箱中已验证的一致
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 python3-pip git curl ca-certificates zip unzip gcc \
    kicad kicad-symbols kicad-footprints openjdk-21-jre-headless \
    gcc-arm-none-eabi libnewlib-arm-none-eabi && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY . /app
RUN pip3 install --break-system-packages -r server/requirements.txt
ENV PLATFORM_DATA=/data
VOLUME /data
EXPOSE 8000
CMD ["python3", "-m", "uvicorn", "server.app:app", "--host", "0.0.0.0", "--port", "8000"]
