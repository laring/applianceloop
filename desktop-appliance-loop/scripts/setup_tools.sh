#!/bin/sh
# 下载流水线需要的外部工具（沙箱/CI/服务通用；并行安全：先下载到临时位置再原子改名）
#   Unity（固件主机单元测试）、Freerouting v2.1.0（可在 Java 21 上运行；v2.5.0 需要更新的 Java）
set -e
mkdir -p /tmp/frt
if [ ! -d /tmp/Unity ]; then
  t="/tmp/.Unity.$$"; git clone --depth 1 -q https://github.com/ThrowTheSwitch/Unity.git "$t" && { mv -T "$t" /tmp/Unity 2>/dev/null || rm -rf "$t"; }
fi
if [ ! -s /tmp/frt/fr_v2.1.0.jar ]; then
  t="/tmp/frt/.fr.$$"; curl -sL -o "$t" https://github.com/freerouting/freerouting/releases/download/v2.1.0/freerouting-2.1.0.jar && mv -f "$t" /tmp/frt/fr_v2.1.0.jar
fi
echo "Unity: $( [ -d /tmp/Unity ] && echo OK )  Freerouting: $( [ -s /tmp/frt/fr_v2.1.0.jar ] && echo OK )"
