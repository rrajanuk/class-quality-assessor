#!/usr/bin/env bash
# Deploy the Class Quality Assessor on a VPS. Safe to run by hand, as often as needed.
#   REPO_URL=https://github.com/<user>/<repo>.git bash scripts/deploy_vps.sh     (first time)
#   bash ~/class-assessor/scripts/deploy_vps.sh                                  (later: pulls and redeploys)
# Touches only ~/class-assessor, the class-assessor images (the new one, and its own old ones, which it
# removes after a healthy deploy) and the container named class-assessor.
# Needs ~/class-assessor/.env (LLM_API_KEY, LLM_MODEL, DEMO_AI_LIMIT), mode 600, created by you.
set -euo pipefail

APP_DIR="$HOME/class-assessor"
NAME="class-assessor"
PORT="127.0.0.1:3025"
THREADS="${WHISPER_THREADS:-3}"   # matches --cpus 3; try WHISPER_THREADS=2 bash ... if 3 turns out slower

if [ -d "$APP_DIR/.git" ]; then
  git -C "$APP_DIR" pull --ff-only
else
  : "${REPO_URL:?Set REPO_URL to the GitHub clone URL for the first run}"
  git clone "$REPO_URL" "$APP_DIR"
fi

if [ ! -f "$APP_DIR/.env" ]; then
  echo "Missing $APP_DIR/.env. Create it (LLM_API_KEY, LLM_MODEL, DEMO_AI_LIMIT), then run this again." >&2
  exit 1
fi
chmod 600 "$APP_DIR/.env"

# Remember the image we are about to replace, so it can be removed once the new one is healthy.
OLD_IMAGE="$(docker images -q "$NAME:latest" 2>/dev/null || true)"
docker build --label "app=$NAME" -t "$NAME:latest" "$APP_DIR"

# Replace only our own container, matched by exact name.
if [ -n "$(docker ps -aq --filter "name=^/${NAME}$")" ]; then
  docker rm -f "$NAME" >/dev/null
fi
# Locked down: the image is read-only; the app can write only to work/ (one recording of up to 600 MB
# plus what is derived from it), /tmp and Streamlit's own folder, all in memory and gone on restart.
# /tmp is 500 MB because the web server spools an upload there while it arrives (uploads are capped
# at 400 MB); the spooled file is removed when the upload request ends.
# No Linux capabilities, no way to gain privileges, a cap on processes, and the same memory and CPU caps.
docker run -d --name "$NAME" --restart unless-stopped \
  -p "$PORT:8501" --memory 3g --memory-swap 3g --cpus 3 --pids-limit 256 \
  --read-only --cap-drop ALL --security-opt no-new-privileges \
  --tmpfs "/home/user/app/work:rw,noexec,nosuid,nodev,size=1500m,uid=1000,gid=1000,mode=700" \
  --tmpfs "/tmp:rw,noexec,nosuid,nodev,size=500m" \
  --tmpfs "/home/user/.streamlit:rw,noexec,nosuid,nodev,size=1m,uid=1000,gid=1000,mode=700" \
  --log-opt max-size=10m --log-opt max-file=3 \
  --env-file "$APP_DIR/.env" -e "WHISPER_THREADS=$THREADS" -e "RUN_HARD_STOP=1" "$NAME:latest"

# Free disk space: remove only this app's own superseded images, one by one, by image ID.
# Never a prune: other containers and images on this server are not ours to touch.
# docker rmi without -f refuses an image that any container still uses, so this cannot break one.
remove_old_images() {
  local new_image id
  new_image="$(docker images -q "$NAME:latest")"
  for id in $OLD_IMAGE $(docker images -q --filter "dangling=true" --filter "label=app=$NAME"); do
    if [ -n "$id" ] && [ "$id" != "$new_image" ]; then
      docker rmi "$id" >/dev/null 2>&1 && echo "Removed old $NAME image $id" || true
    fi
  done
}

echo "Waiting for the app to answer..."
for _ in $(seq 1 30); do
  if curl -fsS "http://$PORT/_stcore/health" >/dev/null 2>&1; then
    echo "Healthy: http://$PORT/_stcore/health"
    # The app must be able to write to work/, hold a large upload in /tmp, and write nowhere in the image.
    if docker exec "$NAME" python -c "
import pathlib, sys, tempfile
pathlib.Path('work/.write_check').write_text('ok'); pathlib.Path('work/.write_check').unlink()
with tempfile.TemporaryFile() as f:      # about 100 MB, as an upload being spooled; deleted on close
    for _ in range(100):
        f.write(b'0' * 1024 * 1024)
try:
    pathlib.Path('write_check').write_text('no')
except OSError:
    sys.exit(0)
sys.exit(1)"; then
      echo "Write check passed: work/ is writable, /tmp holds 100 MB, the image is read-only."
    else
      echo "Write check FAILED. Logs: docker logs --tail 50 $NAME" >&2
      exit 1
    fi
    remove_old_images
    exit 0
  fi
  sleep 2
done
echo "No health answer after 60 s. Logs: docker logs --tail 50 $NAME" >&2
exit 1
