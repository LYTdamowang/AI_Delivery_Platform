#!/usr/bin/env bash
set -euo pipefail

# One-click launcher and surgical stopper for AI Delivery Platform (macOS / Linux).
# Runtime PID metadata and logs live outside the repo under ~/.ai-delivery-platform/launcher/.

ACTION="${1:-start}"
shift || true

NO_BROWSER=0
WAIT_SECONDS=30

while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-browser|-NoBrowser) NO_BROWSER=1; shift ;;
    --no-wait|-NoWait) shift ;;
    --wait) WAIT_SECONDS="${2:-30}"; shift 2 ;;
    *) echo "[WARN] Unknown option: $1"; shift ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
BACKEND_DIR="${REPO_ROOT}/backend"
FRONTEND_DIR="${REPO_ROOT}/frontend"

BACKEND_HOST="127.0.0.1"
BACKEND_PORT="18900"
FRONTEND_HOST="127.0.0.1"
FRONTEND_PORT="18901"

BACKEND_HEALTH_URL="http://${BACKEND_HOST}:${BACKEND_PORT}/api/v1/health"
FRONTEND_URL="http://${FRONTEND_HOST}:${FRONTEND_PORT}/"
FRONTEND_PROXY_HEALTH_URL="http://${FRONTEND_HOST}:${FRONTEND_PORT}/api/v1/health"
BACKEND_DOCS_URL="http://${BACKEND_HOST}:${BACKEND_PORT}/docs"

STATE_DIR="${HOME}/.ai-delivery-platform/launcher"
mkdir -p "${STATE_DIR}"
PIDS_FILE="${STATE_DIR}/pids.env"
BACKEND_OUT_LOG="${STATE_DIR}/backend.out.log"
BACKEND_ERR_LOG="${STATE_DIR}/backend.err.log"
FRONTEND_OUT_LOG="${STATE_DIR}/frontend.out.log"
FRONTEND_ERR_LOG="${STATE_DIR}/frontend.err.log"

port_pids() {
  local port="$1"
  if command -v lsof >/dev/null 2>&1; then
    lsof -ti "tcp:${port}" -sTCP:LISTEN 2>/dev/null | sort -u || true
  elif command -v ss >/dev/null 2>&1; then
    ss -ltnp "sport = :${port}" 2>/dev/null | sed -n 's/.*pid=\([0-9]*\).*/\1/p' | sort -u || true
  fi
}

http_ok() {
  local url="$1"
  local must_contain="${2:-}"
  local body
  body="$(curl --noproxy '*' -fsS --max-time 2 "${url}" 2>/dev/null)" || return 1
  if [[ -n "${must_contain}" ]]; then
    [[ "${body}" == *"${must_contain}"* ]]
  fi
}

is_healthy() {
  http_ok "${BACKEND_HEALTH_URL}" '"ok"' \
    && http_ok "${FRONTEND_URL}" \
    && http_ok "${FRONTEND_PROXY_HEALTH_URL}" '"ok"'
}

kill_pid_safe() {
  local target_pid="$1"
  local check_name="${2:-0}"
  [[ "${target_pid}" =~ ^[0-9]+$ ]] || return 0
  kill -0 "${target_pid}" 2>/dev/null || return 0
  if [[ "${check_name}" == "1" ]]; then
    local comm
    comm="$(ps -p "${target_pid}" -o comm= 2>/dev/null | tr -d '[:space:]' || true)"
    case "${comm}" in
      *python*|*node*|*uvicorn*|*vite*) ;;
      *) echo "[SKIP] PID ${target_pid} is '${comm}', not a launcher runtime."; return 0 ;;
    esac
  fi
  kill -TERM "${target_pid}" 2>/dev/null || true
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    kill -0 "${target_pid}" 2>/dev/null || return 0
    sleep 0.2
  done
  kill -KILL "${target_pid}" 2>/dev/null || true
}

stop_services() {
  if [[ -f "${PIDS_FILE}" ]]; then
    # shellcheck disable=SC1090
    source "${PIDS_FILE}" || true
    [[ -n "${BACKEND_PID:-}" ]] && kill_pid_safe "${BACKEND_PID}" 1
    [[ -n "${FRONTEND_PID:-}" ]] && kill_pid_safe "${FRONTEND_PID}" 1
    rm -f "${PIDS_FILE}"
  fi

  local p pid
  for p in "${BACKEND_PORT}" "${FRONTEND_PORT}"; do
    while read -r pid; do
      [[ -n "${pid}" ]] && kill_pid_safe "${pid}" 0
    done < <(port_pids "${p}")
  done

  echo "[OK] AI Delivery Platform stopped (ports ${BACKEND_PORT} & ${FRONTEND_PORT} checked)."
}

show_status() {
  local be_ok=0 fe_ok=0 px_ok=0
  http_ok "${BACKEND_HEALTH_URL}" '"ok"' && be_ok=1
  http_ok "${FRONTEND_URL}" && fe_ok=1
  http_ok "${FRONTEND_PROXY_HEALTH_URL}" '"ok"' && px_ok=1
  echo "=== AI Delivery Platform Status ==="
  echo "Backend  (${BACKEND_PORT}) : $([[ ${be_ok} -eq 1 ]] && echo HEALTHY || echo STOPPED) | PIDs: $(port_pids "${BACKEND_PORT}" | paste -sd, - || echo -)"
  echo "Frontend (${FRONTEND_PORT}) : $([[ ${fe_ok} -eq 1 ]] && echo HEALTHY || echo STOPPED) | PIDs: $(port_pids "${FRONTEND_PORT}" | paste -sd, - || echo -)"
  echo "Vite /api Proxy  : $([[ ${px_ok} -eq 1 ]] && echo OK || echo FAIL)"
  echo "Logs & PIDs Dir  : ${STATE_DIR}"
  [[ ${be_ok} -eq 1 && ${fe_ok} -eq 1 && ${px_ok} -eq 1 ]]
}

open_browser() {
  [[ "${NO_BROWSER}" -eq 1 ]] && return 0
  if command -v open >/dev/null 2>&1; then
    open "${FRONTEND_URL}" >/dev/null 2>&1 || true
  elif command -v xdg-open >/dev/null 2>&1; then
    xdg-open "${FRONTEND_URL}" >/dev/null 2>&1 || true
  fi
}

start_services() {
  local python_bin="${BACKEND_DIR}/.venv/bin/python"
  if [[ ! -x "${python_bin}" ]]; then
    echo "[ERROR] Backend venv not found: ${python_bin}"
    exit 1
  fi
  if [[ ! -d "${FRONTEND_DIR}/node_modules" ]]; then
    echo "[ERROR] Frontend node_modules not found: ${FRONTEND_DIR}/node_modules"
    exit 1
  fi

  if is_healthy; then
    echo "[OK] AI Delivery Platform is already running."
    echo "     Frontend : ${FRONTEND_URL}"
    echo "     API Docs : ${BACKEND_DOCS_URL}"
    open_browser
    return 0
  fi

  stop_services >/dev/null

  local be_pid fe_pid
  be_pid="$(cd "${BACKEND_DIR}" && nohup "${python_bin}" -m uvicorn app.main:app --host "${BACKEND_HOST}" --port "${BACKEND_PORT}" >"${BACKEND_OUT_LOG}" 2>"${BACKEND_ERR_LOG}" </dev/null & echo $!)"

  local vite_bin="${FRONTEND_DIR}/node_modules/vite/bin/vite.js"
  if [[ -f "${vite_bin}" ]]; then
    fe_pid="$(cd "${FRONTEND_DIR}" && nohup node "${vite_bin}" --host "${FRONTEND_HOST}" --port "${FRONTEND_PORT}" --strictPort >"${FRONTEND_OUT_LOG}" 2>"${FRONTEND_ERR_LOG}" </dev/null & echo $!)"
  else
    fe_pid="$(cd "${FRONTEND_DIR}" && nohup npm run dev >"${FRONTEND_OUT_LOG}" 2>"${FRONTEND_ERR_LOG}" </dev/null & echo $!)"
  fi

  cat >"${PIDS_FILE}" <<EOF
BACKEND_PID=${be_pid}
FRONTEND_PID=${fe_pid}
EOF

  local max_ticks=$(( WAIT_SECONDS * 2 ))
  local elapsed=0
  while (( elapsed < max_ticks )); do
    if is_healthy; then
      be_pid="$(port_pids "${BACKEND_PORT}" | head -n1 || echo "${be_pid}")"
      fe_pid="$(port_pids "${FRONTEND_PORT}" | head -n1 || echo "${fe_pid}")"
      cat >"${PIDS_FILE}" <<EOF
BACKEND_PID=${be_pid}
FRONTEND_PID=${fe_pid}
EOF
      echo "[OK] AI Delivery Platform started successfully!"
      echo "     Frontend : ${FRONTEND_URL}"
      echo "     API Docs : ${BACKEND_DOCS_URL}"
      echo "     Logs Dir : ${STATE_DIR}"
      open_browser
      return 0
    fi
    sleep 0.5
    elapsed=$((elapsed + 1))
  done

  echo "[ERROR] Timed out waiting for platform health checks."
  tail -n 25 "${BACKEND_ERR_LOG}" 2>/dev/null || true
  tail -n 25 "${FRONTEND_ERR_LOG}" 2>/dev/null || true
  stop_services
  exit 1
}

case "${ACTION}" in
  start) start_services ;;
  stop) stop_services ;;
  status) show_status ;;
  restart) stop_services && start_services ;;
  *) echo "Usage: $0 {start|stop|restart|status} [--no-browser]"; exit 2 ;;
esac
