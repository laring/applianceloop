FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl git gcc python3 python3-venv \
    kicad kicad-symbols kicad-footprints openjdk-21-jre-headless \
    gcc-arm-none-eabi libnewlib-arm-none-eabi zip unzip \
    && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv --system-site-packages /opt/iiinnow-venv
ENV PATH=/opt/iiinnow-venv/bin:$PATH
COPY desktop-appliance-loop/server/requirements.txt /tmp/hardware-requirements.txt
RUN python -m pip install --no-cache-dir -r /tmp/hardware-requirements.txt
