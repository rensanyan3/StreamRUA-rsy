#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ ! -x .venv/bin/python ]]; then
    "${PYTHON_BIN:-python3.10}" -m venv .venv
fi
py=.venv/bin/python
"$py" -m pip install -r deploy/requirements.lock
"$py" -m pip install --no-deps -e .
if [[ ! -d deploy/LIBERO ]]; then
    git clone --depth 1 https://github.com/Lifelong-Robot-Learning/LIBERO.git deploy/LIBERO
fi
"$py" deploy/configure.py
(cd deploy && sha256sum -c weight.sha)
