#!/usr/bin/env bash
#
# deployment/deploy.sh — run colruyt-intel and keep it on the latest main.
#
# Starts the app (python -m colruyt_intel.main, via uv), then every DEPLOY_POLL_SECONDS:
#   - restarts the app if it has died;
#   - asks GitHub whether main has moved; if it has: pulls it, syncs (uv sync), builds
#     the web UI (bun), runs the Python and web tests, restarts the app on the new code
#     and checks /healthz.
# A commit that fails to sync, build or pass its tests is rolled back and skipped; the
# app keeps running the last good version. A commit that starts but does not answer
# /healthz is rolled back, and the previous version is started again.
#
# Runs in the foreground until stopped (Ctrl-C / SIGTERM stops the app too).
# See deployment/README.md.

# Everything lives in main() so bash has read the whole file before running any of
# it — the script may be replaced on disk by the very pull it performs.
main() {
    set -uo pipefail
    # Nothing here reads the keyboard (keeps `nohup … &` from being suspended).
    exec </dev/null

    REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
    SELF="$REPO_DIR/deployment/deploy.sh"
    REMOTE="${DEPLOY_REMOTE:-origin}"
    BRANCH="${DEPLOY_BRANCH:-main}"
    POLL_SECONDS="${DEPLOY_POLL_SECONDS:-60}"
    RUN_TESTS="${DEPLOY_RUN_TESTS:-true}"
    STOP_TIMEOUT="${DEPLOY_STOP_TIMEOUT:-20}"
    HEALTH_TIMEOUT="${DEPLOY_HEALTH_TIMEOUT:-30}"
    RUN_DIR="$REPO_DIR/deployment/.run"
    LOG_DIR="$REPO_DIR/deployment/.logs"
    PID_FILE="$RUN_DIR/app.pid"
    WEB_STAMP="$RUN_DIR/web-built"   # git tree id of web/ that web/dist was built from

    # where the uv and bun installers put uv and bun
    export PATH="$HOME/.local/bin:$HOME/.bun/bin:$PATH"

    cd "$REPO_DIR" || exit 1
    mkdir -p "$RUN_DIR" "$LOG_DIR"

    # The app reads COLRUYT_HOST/COLRUYT_PORT itself (environment first, then .env);
    # read them the same way so the health check asks the right address.
    HOST="$(setting COLRUYT_HOST 127.0.0.1)"
    PORT="$(setting COLRUYT_PORT 8097)"
    case "$HOST" in 0.0.0.0 | "::" | "") CHECK_HOST=127.0.0.1 ;; *) CHECK_HOST="$HOST" ;; esac
    HEALTH_URL="http://$CHECK_HOST:$PORT/healthz"

    preflight
    trap 'log "stopping"; stop; exit 0' INT TERM

    if checkout_ok >/dev/null && fetch && behind; then
        log "checkout is behind $REMOTE/$BRANCH — updating before the first start"
        pull || die "could not fast-forward to $REMOTE/$BRANCH (see above)"
    fi
    sync || die "uv sync failed"
    build_web || log "WARNING: the web UI did not build — the API still starts (see deployment/.logs/web-build.log)"
    # After a deploy this script exec's itself with the new version already running.
    is_running || start
    healthy || log "WARNING: app does not answer $HEALTH_URL — see deployment/.logs/app.log"
    local deployed   # the commit the app is running
    deployed="$(git rev-parse HEAD)"
    log "running $(git rev-parse --short HEAD) on $HOST:$PORT; checking $REMOTE/$BRANCH every ${POLL_SECONDS}s"

    local skipped=""   # a commit that could not be deployed — not retried until main moves again
    local paused=""    # why the checkout can't be updated right now (logged once)
    while true; do
        sleep "$POLL_SECONDS" &
        wait $!        # an interruptible sleep: the trap runs at once
        if ! is_running; then
            log "app is not running — restarting (its last output: deployment/.logs/app.log)"
            start
        fi
        fetch || continue
        local target previous why
        target="$(git rev-parse "$REMOTE/$BRANCH")"
        [ "$target" = "$deployed" ] && continue
        [ "$target" = "$skipped" ] && continue
        if ! why="$(checkout_ok)"; then
            [ "$why" != "$paused" ] && log "NOT deploying yet — $why"
            paused="$why"
            continue
        fi
        paused=""
        previous="$(git rev-parse HEAD)"
        log "new commit on $BRANCH: $(git log -1 --format='%h %s' "$target")"
        if [ "$previous" != "$target" ] && ! behind; then
            log "NOT deployed — this checkout has commits that $REMOTE/$BRANCH doesn't"
            skipped="$target"
            continue
        fi
        if pull && sync && build_web && run_tests; then
            log "deploying $(git rev-parse --short HEAD)"
            stop
            start
            if healthy; then
                log "deployed $(git rev-parse --short HEAD)"
                exec "$SELF"   # carry on as the new version of this script
            fi
            log "new version does not answer /healthz — rolling back (see deployment/.logs/app.log)"
            git reset --quiet --keep "$previous"
            sync
            build_web
            stop
            start
            healthy || log "WARNING: the previous version does not answer /healthz either"
        else
            git reset --quiet --keep "$previous" && sync && build_web
        fi
        log "NOT deployed — staying on $(git rev-parse --short "$previous")"
        skipped="$target"
    done
}

log() { printf '%s [deploy] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }
die() { log "ERROR: $*"; exit 1; }

# setting NAME DEFAULT — the environment's value, else the last NAME=… line in .env,
# else DEFAULT (the same order the app uses: python-dotenv does not override).
setting() {
    local value="${!1:-}"
    if [ -z "$value" ] && [ -f "$REPO_DIR/.env" ]; then
        value="$(sed -n "s/^[[:space:]]*\(export[[:space:]]\{1,\}\)\{0,1\}$1[[:space:]]*=[[:space:]]*//p" \
            "$REPO_DIR/.env" | tail -n 1 | sed 's/[[:space:]]*#.*$//; s/^["'\'']//; s/["'\'']$//')"
    fi
    echo "${value:-$2}"
}

preflight() {
    command -v git >/dev/null || die "git is not installed"
    command -v uv >/dev/null || die "uv is not installed (https://docs.astral.sh/uv/)"
    command -v curl >/dev/null || die "curl is not installed"
    has_web && { command -v bun >/dev/null || die "bun is not installed (https://bun.sh)"; }
    command -v tesseract >/dev/null ||
        log "WARNING: tesseract is not installed — photo receipts can't be read (sudo apt install tesseract-ocr tesseract-ocr-fra tesseract-ocr-nld)"
    return 0
}

# This folder is also where the app is worked on, so only update it when it is on the
# branch and has no uncommitted changes to tracked files. Prints the reason otherwise.
checkout_ok() {
    local current
    current="$(git rev-parse --abbrev-ref HEAD)"
    [ "$current" = "$BRANCH" ] || { echo "checkout is on '$current', not '$BRANCH'"; return 1; }
    [ -z "$(git status --porcelain --untracked-files=no)" ] ||
        { echo "checkout has uncommitted changes"; return 1; }
}

# A failed fetch (GitHub or the network is down) just means "nothing new right now".
fetch() {
    git fetch --quiet "$REMOTE" "+refs/heads/$BRANCH:refs/remotes/$REMOTE/$BRANCH" 2>/dev/null ||
        { log "fetch failed — will retry"; return 1; }
}

# True when the remote branch has commits this checkout doesn't, and nothing the other way.
behind() {
    [ "$(git rev-parse HEAD)" != "$(git rev-parse "$REMOTE/$BRANCH")" ] &&
        git merge-base --is-ancestor HEAD "$REMOTE/$BRANCH"
}

pull() { git merge --quiet --ff-only "$REMOTE/$BRANCH"; }

sync() { uv sync --locked --quiet || { log "uv sync failed"; return 1; }; }

has_web() { [ -f "$REPO_DIR/web/package.json" ]; }

# Builds web/ into web/dist, unless web/dist was already built from this exact web/ tree.
build_web() {
    has_web || return 0
    local tree
    tree="$(git rev-parse HEAD:web)"
    [ -f "$REPO_DIR/web/dist/index.html" ] && [ "$(cat "$WEB_STAMP" 2>/dev/null)" = "$tree" ] && return 0
    rm -f "$WEB_STAMP"
    log "building the web UI"
    if (cd web && bun install --frozen-lockfile && bun run build) >"$LOG_DIR/web-build.log" 2>&1; then
        echo "$tree" >"$WEB_STAMP"
        return 0
    fi
    log "web build failed — see deployment/.logs/web-build.log"
    return 1
}

run_tests() {
    [ "$RUN_TESTS" = "true" ] || return 0
    log "running tests"
    {
        echo "== uv run --no-sync python -m pytest -q"
        uv run --no-sync python -m pytest -q &&
            if has_web; then
                echo "== cd web && bun run test"
                (cd web && CI=true bun run test)   # CI=true: run once, never watch
            fi
    } >"$LOG_DIR/tests.log" 2>&1 && return 0
    log "tests failed — see deployment/.logs/tests.log"
    return 1
}

is_running() {
    local pid
    pid="$(cat "$PID_FILE" 2>/dev/null)"
    [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null
}

start() {
    : >"$LOG_DIR/app.log"   # output of the current run only
    set -m   # its own process group, so stopping it stops uv's child too
    uv run --no-sync python -m colruyt_intel.main >>"$LOG_DIR/app.log" 2>&1 &
    set +m
    echo $! >"$PID_FILE"
    log "started app (pid $!)"
}

stop() {
    local pid waited=0
    pid="$(cat "$PID_FILE" 2>/dev/null)"
    rm -f "$PID_FILE"
    [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null || return 0
    kill -TERM -- "-$pid" 2>/dev/null
    while kill -0 "$pid" 2>/dev/null && [ "$waited" -lt "$STOP_TIMEOUT" ]; do
        sleep 1
        waited=$((waited + 1))
    done
    kill -KILL -- "-$pid" 2>/dev/null
    log "stopped app"
}

# Waits up to HEALTH_TIMEOUT seconds for the app to answer /healthz.
healthy() {
    local waited=0
    while [ "$waited" -lt "$HEALTH_TIMEOUT" ]; do
        curl -fsS -o /dev/null --max-time 2 "$HEALTH_URL" 2>/dev/null && return 0
        is_running || return 1
        sleep 1
        waited=$((waited + 1))
    done
    return 1
}

main "$@"
exit
