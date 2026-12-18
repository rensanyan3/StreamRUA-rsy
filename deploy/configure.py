"""Generate paths for the external LIBERO checkout, without downloading datasets."""
from pathlib import Path
import json
base = Path(__file__).resolve().parent
lib = base / "LIBERO" / "libero" / "libero"
paths = dict(benchmark_root=lib, bddl_files=lib / "bddl_files", init_states=lib / "init_files",
             datasets=lib.parent / "datasets", assets=lib / "assets")
for key, path in paths.items():
    if key != "datasets" and not path.is_dir():
        raise SystemExit(f"Missing LIBERO directory: {path}")
paths["datasets"].mkdir(exist_ok=True)
output = base / "config" / "config.yaml"
output.parent.mkdir(exist_ok=True)
output.write_text("".join(f"{k}: {json.dumps(str(v))}\n" for k, v in paths.items()))
print(output)
