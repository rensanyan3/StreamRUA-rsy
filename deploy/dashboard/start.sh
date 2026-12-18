#!/bin/bash
set -eo pipefail
umask 077
cd "$E/dashboard"
exec 8>"$STREAMRUA_SESSION_DIR/startup.lock"
flock -w 100 8
ready(){
  [[ -s ${STREAMRUA_SESSION_DIR}/.url ]] && curl --noproxy '*' -fsS --max-time 2 http://127.0.0.1:7860/ 2>/dev/null | grep -F 'StreamRUA · 实时操作台' >/dev/null
}
if ! ready; then
  if curl --noproxy '*' -s --max-time 2 http://127.0.0.1:7860/ >/dev/null; then
    echo '端口 7860 已被其他服务使用' >&2; exit 1
  fi
  nohup python -u dashboard.py >server.log 2>&1 </dev/null 8>&- &
  pid=$!
  for n in {1..450}; do
    if ready; then break; fi
    if ! kill -0 "$pid" 2>/dev/null; then break; fi
    sleep .2
  done
  ready || { echo "启动失败，请检查 $E/dashboard/server.log" >&2; exit 1; }
  echo "$pid" >server.pid
fi
cat ${STREAMRUA_SESSION_DIR}/.url
