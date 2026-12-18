#!/bin/bash
set -eo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
case "${1:-}" in
  dashboard) exec bash "$E/dashboard/start.sh";;
  sam) exec python "$E/sam_server.py";;
  check) exec python "$E/preflight.py" --sam;;
  smoke) tasks=4; states=0;;
  custom) states=0;;
  baseline) tasks=0-9; states=0;;
  extend) tasks=0-9; states="1 2 3 4";;
  *) echo 'usage: object.sh dashboard|sam|check|smoke|custom|baseline|extend [--dual|--geometry] [--dry-run] [--no-video] [--task 0-9] [--prompt TEXT]'; exit 2;;
esac
job=$1
shift
lane=auto
dry=0
video=(--save-video)
prompt=()
while (( $# )); do
 case "$1" in
 --dual) lane=dual;;
 --geometry) lane=geometry;;
 --dry-run) dry=1;;
 --no-video) video=();;
 --save-video) video=(--save-video);;
 --task)
   [[ $job == smoke && ${2:-} =~ ^[0-9]$ ]] || { echo 'Use smoke --task 0..9' >&2; exit 2; }
   tasks=$2; shift;;
 --prompt)
   [[ ( $job == smoke || $job == custom ) && ${2:-} =~ [^[:space:]] && $2 != --* ]] || { echo 'Use smoke or custom --prompt "instruction"' >&2; exit 2; }
   prompt=(--prompt "$2"); shift;;
 *) echo "Unknown option: $1" >&2; exit 2;;
 esac
 shift
done
if [[ $job == custom ]]; then
 if (( ${#prompt[@]} == 0 )); then
   read -r -p '请输入自定义指令: ' instruction
   [[ $instruction =~ [^[:space:]] ]] || exit 2
   prompt=(--prompt "$instruction")
 fi
 scene=(--custom)
else
 scene=(--suite libero_object --tasks "$tasks")
fi
pi=http://127.0.0.1:8125
ready() {
  curl -fsS --max-time 3 "$pi/health" 2>/dev/null | python -c 'import sys,json; d=json.load(sys.stdin);sys.exit(0 if d.get("ok") is True and d.get("config")=="pi05_libero" and d.get("num_steps")==10 and "vram_mb" in d else 1)' 2>/dev/null
}
if [[ $lane == auto ]]; then
 if ready; then lane=dual; else lane=geometry; fi
fi
opts=("${video[@]}" "${prompt[@]}" "${scene[@]}" --seed 7
 --api-url https://api.deepseek.com/v1 --wire-api chat --model deepseek-flash
 --sam3-url http://127.0.0.1:8114 --camera-size "$STREAMRUA_CAMERA_SIZE"
 --dispatch-mode stream_evidence --thinking-policy adaptive
 --thinking-high-level low --thinking-base-level off --thinking-warmup-turns 1
 --thinking-budget-guard-s 0 --incarnation-shift-m 0.06
 --max-turns 20 --max-seconds 180 --vla-replan-steps 5)
if [[ $lane == dual ]]; then
 opts+=(--enable-skill-lane --pi05-url "$pi")
else
 echo 'Geometry only: pi0.5 lane OFF. This differs from v3_std40.' >&2
fi
if [[ $dry == 0 ]]; then
 if [[ $lane == dual ]] && ! ready; then echo 'pi0.5 service required on 8125; stopped before API call.' >&2; exit 1; fi
 curl -fsS --max-time 5 http://127.0.0.1:8114/health >/dev/null || { echo 'Start SAM3 first'; exit 1; }
 if [[ -z "${DEEPSEEK_API_KEY:-}" ]]; then read -rsp 'DeepSeek API key: ' DEEPSEEK_API_KEY; echo; fi
 export OPENAI_API_KEY="${DEEPSEEK_API_KEY:?empty key}"
 unset OPENAI_API_KEY_FILE
fi
run="$E/results/$(date +%Y%m%d_%H%M%S)_${job}_$lane"
for i in $states; do
 if [[ $job == custom ]]; then
   cmd=(python scripts/run_libero_eval.py "${opts[@]}" --output-dir "$run")
 else
   cmd=(python scripts/run_libero_eval.py "${opts[@]}" --init-state-idx "$i" --output-dir "$run/state_$i")
 fi
 if [[ $dry == 1 ]]; then printf '%q ' "${cmd[@]}"; echo; continue; fi
 mkdir -p "$run"
 printf '%q ' "${cmd[@]}" > "$run/state_$i.args"
 git rev-parse HEAD > "$run/revision.txt"
 "${cmd[@]}" 2>&1 | tee "$run/state_$i.log"
done
