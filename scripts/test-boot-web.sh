#!/usr/bin/env bash
set -euo pipefail
archive=${1:?Specify egovframe-boot-web.zip}
boot=${2:?Specify the Spring Boot version}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
python3 scripts/boot-web.py "$archive" "$work/web" "$boot"
(
  cd "$work/web"
  mvn -B -ntp clean verify
  jar=target/boot-web-1.0.0.jar
  unzip -Z1 "$jar" > entries
  grep -Fx "BOOT-INF/lib/spring-boot-$boot.jar" entries
  grep -E '^BOOT-INF/lib/spring-core-7\.' entries
  if grep -E '^BOOT-INF/lib/spring-[a-z-]+-[56]\.' entries; then exit 1; fi
  javap -verbose target/classes/egovframework/example/EgovBootApplication.class | grep 'major version: 61'
  java -jar "$jar" --server.address=127.0.0.1 --server.port=0 > server.log 2>&1 &
  pid=$!
  trap 'status=$?; kill "$pid" 2>/dev/null || :; wait "$pid" || :; if ((status)); then cat server.log; fi' EXIT
  for ((i=0; i<90; i++)); do
    kill -0 "$pid"
    port=$(sed -nE 's/.*Tomcat started on port ([0-9]+).*/\1/p' server.log)
    [[ -n $port ]] && break
    sleep 1
  done
  base=http://127.0.0.1:${port:?Missing Tomcat port}
  # Tomcat can accept connections before Spring publishes ApplicationReadyEvent.
  curl -fsS --retry 5 --retry-delay 1 --max-time 10 "$base/actuator/health/readiness" -o readiness.json
  grep -F '"status":"UP"' readiness.json
  curl -fsS --max-time 15 "$base/actuator/health" | grep -F '"status":"UP"'
  curl -fsS --max-time 15 "$base/" | grep -E 'SAMPLE-[0-9]{5}' > first
  curl -fsS --max-time 15 -d 'pageIndex=2' "$base/egovSampleList.do" | grep -E 'SAMPLE-[0-9]{5}' > second
  if cmp -s first second; then exit 1; fi
  echo "Boot Web $boot HTTP checks passed"
)
