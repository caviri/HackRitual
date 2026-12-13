#!/bin/bash
#===============================================================================
#
#  FILE: dev.sh
#
#  USAGE: ./dev.sh [start|stop|restart|status]
#
#  DESCRIPTION:
#    Manages the HackRitual API server in development mode.
#    Runs on 127.0.0.1:8888 with hot-reload. Applies migrations before
#    first start, logs to data/dev.log.
#
#    Features:
#      - Controls only the server launched from this checkout
#      - Runs Alembic migrations automatically before start
#      - Hot-reload via uvicorn --reload
#      - Logs all output to data/dev.log
#      - Provides start/stop/restart/status commands
#      - Safe to run multiple times (idempotent)
#
#  OPTIONS:
#    start   - Start the dev server (keeps a running server)
#    stop    - Stop the dev server
#    restart - Restart the dev server
#    status  - Check if server is running and show recent logs
#    (none)  - Default: restart (stop + start)
#
#  REQUIREMENTS:
#    - uv (https://docs.astral.sh/uv/)
#    - Backend dependencies installed (uv sync --extra dev)
#    - Access to port 8888
#
#  ENVIRONMENT:
#    Reads from .env if present. Falls back to dev defaults for all
#    required vars. Use a private local administrator key for shared development.
#
#  LOG FILE:
#    data/dev.log - Contains all server output and errors
#
#  EXAMPLES:
#    ./dev.sh start    # Start the server
#    ./dev.sh stop     # Stop the server
#    ./dev.sh restart  # Restart the server
#    ./dev.sh status   # Check server status + recent logs
#    ./dev.sh          # Default: restart
#
#  AUTHOR: HackRitual Team
#  VERSION: 1.0.0
#  CREATED: 2026-03-07
#
#===============================================================================

set -euo pipefail

#-------------------------------------------------------------------------------
# Configuration
#-------------------------------------------------------------------------------
readonly PORT=8888
readonly HOST="127.0.0.1"
readonly BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly BACKEND_DIR="${BASE_DIR}/src/backend"
readonly DATA_DIR="${BASE_DIR}/data"
readonly LOG_FILE="${DATA_DIR}/dev.log"
readonly PID_FILE="${DATA_DIR}/dev.pid"
readonly SCRIPT_NAME=$(basename "$0")
readonly CLI="${BACKEND_DIR}/.venv/bin/hackritual"

#-------------------------------------------------------------------------------
# Dev defaults — used when a var is not set in the environment or .env
#-------------------------------------------------------------------------------
_apply_dev_defaults() {
    export APP_BASE_URL="${APP_BASE_URL:-http://localhost:${PORT}}"
    export LOG_LEVEL="${LOG_LEVEL:-INFO}"
    export DB_PATH="${DB_PATH:-${DATA_DIR}/app.db}"
    export UPLOAD_DIR="${UPLOAD_DIR:-${DATA_DIR}/uploads}"
    export JWT_SECRET="${JWT_SECRET:-dev-secret-not-for-production-$(hostname)}"
    export ADMIN_SEED_EMAILS="${ADMIN_SEED_EMAILS:-admin@dev.local}"
    export ADMIN_PASSWORD="${ADMIN_PASSWORD:-local-development-only}"
    export EVENT_ID="${EVENT_ID:-hackritual-dev}"
    export EVENT_TITLE="${EVENT_TITLE:-HackRitual Dev Event}"
    export EVENT_TYPE="${EVENT_TYPE:-hackathon}"
    export EVENT_START="${EVENT_START:-2026-01-01T09:00:00+00:00}"
    export EVENT_END="${EVENT_END:-2026-12-31T17:00:00+00:00}"
}

#-------------------------------------------------------------------------------
# Colors for output (disabled if not a terminal)
#-------------------------------------------------------------------------------
if [[ -t 1 ]]; then
    readonly RED='\033[0;31m'
    readonly GREEN='\033[0;32m'
    readonly YELLOW='\033[1;33m'
    readonly BLUE='\033[0;34m'
    readonly CYAN='\033[0;36m'
    readonly NC='\033[0m'
else
    readonly RED=''
    readonly GREEN=''
    readonly YELLOW=''
    readonly BLUE=''
    readonly CYAN=''
    readonly NC=''
fi

#-------------------------------------------------------------------------------
# Logging functions
#-------------------------------------------------------------------------------
log_info() {
    echo -e "${BLUE}[INFO]${NC} $*"
}

log_success() {
    echo -e "${GREEN}[OK]${NC} $*"
}

log_warning() {
    echo -e "${YELLOW}[WARN]${NC} $*"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $*" >&2
}

log_detail() {
    echo -e "${CYAN}  →${NC} $*"
}

#-------------------------------------------------------------------------------
# Only manage this checkout's launcher. A port number or process name alone
# could belong to a different event or an unrelated development server.
#-------------------------------------------------------------------------------
get_server_pid() {
    local pid args
    [[ -r "$PID_FILE" ]] || return 1
    read -r pid < "$PID_FILE" || return 1
    [[ "$pid" =~ ^[1-9][0-9]*$ ]] && kill -0 "$pid" 2>/dev/null || return 1
    if [[ -r "/proc/$pid/cmdline" ]]; then
        args=$(tr '\0' ' ' < "/proc/$pid/cmdline")
    else
        args=$(ps -p "$pid" -o command= 2>/dev/null) || return 1
    fi
    [[ "$args" == *"$CLI serve --host $HOST --port $PORT --reload"* ]] || return 1
    echo "$pid"
}

is_server_running() {
    get_server_pid >/dev/null
}

kill_server() {
    local pid
    if ! pid=$(get_server_pid); then
        log_info "No server managed by this checkout"
        return 0
    fi
    kill -TERM "$pid"
    for _ in {1..12}; do
        if ! is_server_running; then
            rm -f -- "$PID_FILE"
            log_success "Server stopped"
            return 0
        fi
        sleep 1
    done
    log_error "This checkout's server is still stopping. Check ${LOG_FILE}."
    return 1
}

#-------------------------------------------------------------------------------
# Helper: run Alembic migrations
#-------------------------------------------------------------------------------
run_migrations() {
    log_info "Running migrations…"
    if cd "${BACKEND_DIR}" && UV_PROJECT_ENVIRONMENT="${BACKEND_DIR}/.venv" uv run --locked --extra dev hackritual migrate >> "${LOG_FILE}" 2>&1; then
        log_success "Migrations up to date"
    else
        log_error "Migration failed — check ${LOG_FILE}"
        return 1
    fi
}

#-------------------------------------------------------------------------------
# start_server
#-------------------------------------------------------------------------------
start_server() {
    # Ensure backend exists
    if [[ ! -d "$BACKEND_DIR" ]]; then
        log_error "Backend directory not found: ${BACKEND_DIR}"
        exit 1
    fi

    if is_server_running; then
        log_info "Server already running"
        return 0
    fi
    # Parse dotenv as data, including titles containing spaces.
    if [[ -f "${BASE_DIR}/.env" && -z "${HR_DEV_ENV_LOADED:-}" ]]; then
        HR_DEV_ENV_LOADED=1 uv run --no-project --env-file "${BASE_DIR}/.env" bash "${BASE_DIR}/dev.sh" start
        return
    fi

    # Apply dev defaults for any var that is still unset
    _apply_dev_defaults

    # Create data directories
    mkdir -p "${DATA_DIR}/uploads"
    log_detail "Data dir: ${DATA_DIR}"

    # Check availability before opening a database or creating a new server.
    if ! uv run --no-project python -c 'import socket,sys
with socket.socket() as sock:
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((sys.argv[1], int(sys.argv[2])))' "$HOST" "$PORT" 2>/dev/null; then
        log_error "Cannot bind ${HOST}:${PORT}. Check the port and uv installation."
        return 1
    fi

    # Write log header
    {
        echo "========================================"
        echo "  HackRitual Dev Server"
        echo "  Started: $(date)"
        echo "  Host:    ${HOST}:${PORT}"
        echo "  DB:      ${DB_PATH}"
        echo "========================================"
        echo ""
    } > "${LOG_FILE}"

    # Run migrations before starting the server
    run_migrations

    log_info "Starting server on ${HOST}:${PORT} (hot-reload enabled)…"
    log_detail "Scaffold UI will be at: http://localhost:${PORT}/scaffold/"
    log_detail "API docs:               http://localhost:${PORT}/api/docs"
    log_detail "Log file:               ${LOG_FILE}"

    # Launch uvicorn via hackritual CLI in background
    nohup "$CLI" serve --host "$HOST" --port "$PORT" --reload >> "$LOG_FILE" 2>&1 &
    echo $! > "$PID_FILE"

    # Wait for server to answer (up to 25 s — reload mode needs extra time)
    local retries=0
    echo -n "  Waiting for server"
    while [[ $retries -lt 25 ]]; do
        sleep 1
        echo -n "."
        retries=$((retries + 1))
        if is_server_running && "${BACKEND_DIR}/.venv/bin/python" -c 'import sys,urllib.request; urllib.request.urlopen(sys.argv[1],timeout=2).close()' "http://${HOST}:${PORT}/api/health" 2>/dev/null; then
            echo ""
            log_success "Server is up!  http://localhost:${PORT}"
            return 0
        fi
    done

    echo ""
    log_error "Server did not respond after 25 s — check ${LOG_FILE}"
    tail -20 "${LOG_FILE}" >&2
    return 1
}

#-------------------------------------------------------------------------------
# show_status
#-------------------------------------------------------------------------------
show_status() {
    echo ""
    echo "========================================"
    echo "  HackRitual Dev Server Status"
    echo "========================================"
    echo ""

    if is_server_running; then
        local pid
        pid=$(get_server_pid)
        echo -e "Status:   ${GREEN}RUNNING${NC}"
        echo    "PID:      ${pid}"
        echo    "Port:     ${PORT}"
        echo    "URL:      http://localhost:${PORT}"
        echo    "Scaffold: http://localhost:${PORT}/scaffold/"
        echo    "API docs: http://localhost:${PORT}/api/docs"
        echo    "Log:      ${LOG_FILE}"
        echo ""
        echo "Recent log:"
        echo "----------------------------------------"
        tail -15 "${LOG_FILE}" 2>/dev/null || echo "(no log entries)"
    else
        echo -e "Status: ${RED}STOPPED${NC}"
        echo    "Port:   ${PORT}"
        echo    "Log:    ${LOG_FILE}"
        if [[ -f "$LOG_FILE" ]]; then
            echo ""
            echo "Last log entries:"
            echo "----------------------------------------"
            tail -10 "${LOG_FILE}" 2>/dev/null
        fi
    fi

    echo ""
    echo "========================================"
}

#-------------------------------------------------------------------------------
# show_usage
#-------------------------------------------------------------------------------
show_usage() {
    cat << EOF
Usage: ${SCRIPT_NAME} [start|stop|restart|status]

Manage the HackRitual API server in development mode.

Commands:
  start    Start the dev server (keeps a running server)
  stop     Stop the dev server
  restart  Restart the dev server (default)
  status   Show server status and recent logs

Examples:
  ${SCRIPT_NAME} start    # Start on ${HOST}:${PORT}
  ${SCRIPT_NAME} stop     # Stop the server
  ${SCRIPT_NAME} restart  # Restart (default)
  ${SCRIPT_NAME} status   # Status + recent logs

Configuration:
  Host:    ${HOST}
  Port:    ${PORT}
  Log:     ${LOG_FILE}
  PID:     ${PID_FILE}

Environment variables are read from .env (if present), then fall back
to loopback-only development defaults.

EOF
}

#-------------------------------------------------------------------------------
# Main
#-------------------------------------------------------------------------------
main() {
    local command="${1:-restart}"

    case "$command" in
        start)
            start_server
            ;;
        stop)
            kill_server
            ;;
        restart)
            log_info "Restarting server…"
            kill_server
            start_server
            ;;
        status)
            show_status
            ;;
        -h|--help|help)
            show_usage
            exit 0
            ;;
        *)
            log_error "Unknown command: ${command}"
            show_usage
            exit 1
            ;;
    esac
}

main "$@"
