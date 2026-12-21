#!/bin/sh
# Unity and Freerouting can share a cache across separate pipeline workspaces.
set -eu
unity="${UNITY_DIR:-/tmp/Unity}"
jar="${FREEROUTING_JAR:-/tmp/frt/fr_v2.1.0.jar}"
for parent in "$(dirname "$unity")" "$(dirname "$jar")"; do
    [ -d "$parent" ] || mkdir -p "$parent"
done
if [ ! -s "$unity/src/unity.c" ]; then
    staging=$(mktemp -d "$(dirname "$unity")/.unity.XXXXXX")
    trap 'rm -rf -- "$staging"' EXIT
    git clone --depth 1 --branch v2.6.1 -q https://github.com/ThrowTheSwitch/Unity.git "$staging/repo"
    mv -T "$staging/repo" "$unity" 2>/dev/null || test -s "$unity/src/unity.c"
    rm -rf -- "$staging"
    trap - EXIT
fi
if [ ! -s "$jar" ]; then
    staging=$(mktemp "$(dirname "$jar")/.freerouting.XXXXXX")
    trap 'rm -f -- "$staging"' EXIT
    curl --fail --show-error --silent --location --output "$staging" \
        https://github.com/freerouting/freerouting/releases/download/v2.1.0/freerouting-2.1.0.jar
    mv -f -- "$staging" "$jar"
    trap - EXIT
fi
echo 'Unity: OK  Freerouting: OK'
