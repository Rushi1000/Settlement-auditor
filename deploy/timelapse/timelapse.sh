#!/bin/sh
# Runs inside the grafana container (202). Replays one market day from the
# data already stored and writes a timelapse video. Nothing is faked: each
# frame is the live dashboard redrawn "as of" that moment.
#
#   sh timelapse.sh 2026-12-16                 New York, 5-minute steps
#   sh timelapse.sh 2026-12-18 KXHIGHCHI 10    Chicago, 10-minute steps
#   sh timelapse.sh 2026-12-18 KXHIGHNY 5 test one frame only, to check it renders
#   VIEW=chart sh timelapse.sh 2025-06-02     only the temperature chart, full screen
#                                              at 1.5x so labels read on a phone
#
# Output: /root/timelapse-<date>-<city>[-chart].mp4. The last frame is held 3 s.
set -eu

DAY=${1:?usage: timelapse.sh YYYY-MM-DD [KXHIGHNY|KXHIGHCHI] [step minutes] [test]}
CITY=${2:-KXHIGHNY}
STEP=${3:-5}
MODE=${4:-full}
FPS=30
VIEW=${VIEW:-dashboard}
if [ "$VIEW" = chart ]; then
  EXTRA="&viewPanel=7"; WINDOW=1280,720; SCALE=1.5; SUFFIX=-chart
else
  EXTRA=""; WINDOW=1920,1080; SCALE=1; SUFFIX=""
fi
case $CITY in
  KXHIGHCHI) TZNAME=America/Chicago ;;
  *)         TZNAME=America/New_York ;;
esac

command -v chromium >/dev/null && command -v ffmpeg >/dev/null || {
  apt-get update -q && apt-get install -y -q chromium ffmpeg fonts-dejavu-core
}

# Markets open the morning before and settle the next morning: 10:00 the day before to 12:00 the day after.
START=$(TZ=$TZNAME date -d "$DAY - 1 day 10:00" +%s)
END=$(TZ=$TZNAME date -d "$DAY + 1 day 12:00" +%s)
NOW=$(date +%s)
[ "$END" -gt "$NOW" ] && END=$NOW

OUT=/root/timelapse-$DAY-$CITY$SUFFIX.mp4
# Frames are kept until the video is made, so a stopped run resumes here.
if [ "$MODE" = test ]; then
  WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
else
  WORK=/root/timelapse-frames-$DAY-$CITY$SUFFIX; mkdir -p "$WORK"
fi

# Stop rather than record live data if Grafana serves a dashboard without the
# replay variables (it once rewrote the provisioned file mid-run).
check_dashboard() {
  curl -fs http://localhost:3000/api/dashboards/uid/settlement-live | grep -q '"asof"' || {
    echo "Grafana's dashboard has no replay variables; stopping. Re-push dashboards/live.json." >&2
    exit 1
  }
}
check_dashboard

i=0
t=$START
[ "$MODE" = test ] && t=$END
while [ "$t" -le "$END" ]; do
  check_dashboard
  ASOF=$(date -u -d "@$t" +%Y-%m-%dT%H:%M:%SZ)
  URL="http://localhost:3000/d/settlement-live?orgId=1&kiosk&var-city=$CITY&var-day=$DAY&var-asof=$ASOF&from=${START}000&to=${END}000$EXTRA"
  FRAME="$WORK/$(printf %05d $i).png"
  if [ ! -s "$FRAME" ]; then
    # A screenshot can hang; give each try 90 s and retry twice.
    for try in 1 2 3; do
      # Fresh throwaway profile, cache and HOME each time: Chromium's cache in
      # /tmp/.cache once grew to 4.8 GB and filled the container's disk.
      PROFILE=$(mktemp -d /tmp/timelapse-chrome.XXXXXX)
      TZ=$TZNAME XDG_CACHE_HOME="$PROFILE" HOME="$PROFILE" timeout -k 10 90 chromium --headless=new \
        --no-sandbox --disable-gpu --hide-scrollbars --user-data-dir="$PROFILE" \
        --disk-cache-dir="$PROFILE/cache" --window-size=$WINDOW --force-device-scale-factor=$SCALE --virtual-time-budget=20000 \
        --screenshot="$FRAME" "$URL" >/dev/null 2>&1 || true
      rm -rf "$PROFILE"
      if [ -s "$FRAME" ] && [ -n "${PREV_SIZE:-}" ] && [ "$try" -lt 3 ] \
         && [ "$(stat -c %s "$FRAME")" -lt $((PREV_SIZE * 7 / 10)) ]; then
        echo "frame $i: charts not drawn yet, retaking (as of $ASOF)" >&2
        rm -f "$FRAME"; continue
      fi
      [ -s "$FRAME" ] && break
      echo "frame $i: screenshot try $try failed (as of $ASOF)" >&2
    done
    [ -s "$FRAME" ] || { echo "frame $i failed 3 times; stopping. Re-run to resume." >&2; exit 1; }
  fi
  PREV_SIZE=$(stat -c %s "$FRAME")
  i=$((i + 1))
  [ "$MODE" = test ] && break
  [ $((i % 20)) -eq 0 ] && echo "$i frames (as of $ASOF)"
  t=$((t + STEP * 60))
done

if [ "$MODE" = test ]; then
  cp "$WORK/00000.png" /root/timelapse-test.png
  echo "Test frame: /root/timelapse-test.png ($(stat -c %s /root/timelapse-test.png) bytes)"
  exit 0
fi

ffmpeg -loglevel error -y -framerate $FPS -i "$WORK/%05d.png" -vf "tpad=stop_mode=clone:stop_duration=3" \
  -c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p "$OUT"
rm -rf "$WORK"
echo "Done: $OUT ($i frames, $((i / FPS)) s)"
