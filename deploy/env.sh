# Source from Bash. Keep caches in this WSL project, never the Windows user profile.
export E="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
export R="${E%/*}"
export STREAMRUA_REPO="$R"
export VIRTUAL_ENV="$(realpath "$R/.venv")"
export PATH="$VIRTUAL_ENV/bin:/usr/lib/wsl/lib:$PATH"
export PYTHONPATH="$E/LIBERO:$STREAMRUA_REPO/src"
export LIBERO_CONFIG_PATH="$E/config" MUJOCO_GL=egl PYOPENGL_PLATFORM=egl
export XDG_CACHE_HOME="$R/cache" HF_HOME="$R/cache/hf" TORCH_HOME="$R/cache/torch"
export NUMBA_CACHE_DIR="$R/cache/numba" MPLCONFIGDIR="$R/cache/matplotlib" TMPDIR="$R/tmp"
export SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt
export OPENAI_BASE_URL=https://api.deepseek.com/v1
export HF_HUB_OFFLINE=1 TOKENIZERS_PARALLELISM=false PYTHONNOUSERSITE=1
export STREAMRUA_CAMERA_SIZE=512
export OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=2 LP_NUM_THREADS=6
export NO_PROXY="localhost,127.0.0.1,::1" no_proxy="localhost,127.0.0.1,::1"
export STREAMRUA_PROXY_FALLBACK="${STREAMRUA_PROXY_FALLBACK-http://127.0.0.1:7897}"
export STREAMRUA_SESSION_DIR="${XDG_RUNTIME_DIR:-$HOME/.cache}/streamrua-dashboard"
mkdir -m 700 -p "$STREAMRUA_SESSION_DIR" || return 1
if [[ -z "${MUJOCO_EGL_DEVICE_ID:-}" ]]; then
    MUJOCO_EGL_DEVICE_ID=$(/usr/bin/python3 -B "$E/egl_device.py") || return 1
    export MUJOCO_EGL_DEVICE_ID
fi
mkdir -p "$TMPDIR" "$XDG_CACHE_HOME"
cd "$STREAMRUA_REPO"
