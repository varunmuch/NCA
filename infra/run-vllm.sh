#!/bin/bash
# Serve a model profile with vLLM: ./infra/run-vllm.sh <profile>
# Reads infra/models/<profile>.yaml. DRY_RUN=1 prints the docker command and does not run it.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODELS_DIR="$HERE/models"
PROFILE="${1:-}"

list_profiles() {
  for f in "$MODELS_DIR"/[a-z]*.yaml; do basename "$f" .yaml; done
}

if [ -z "$PROFILE" ]; then
  echo "usage: $0 <profile>   (DRY_RUN=1 to print the command only)" >&2
  echo "profiles in infra/models:" >&2
  list_profiles | sed 's/^/  /' >&2
  exit 1
fi

# Profile names are plain file names: no slashes, dots-only or underscores first.
if ! [[ "$PROFILE" =~ ^[a-z][A-Za-z0-9._-]*$ ]] || [ ! -f "$MODELS_DIR/$PROFILE.yaml" ]; then
  echo "unknown profile '$PROFILE'. Available:" >&2
  list_profiles | sed 's/^/  /' >&2
  exit 1
fi

# Emit one shell-quoted argument per line (NUL-free) from the YAML profile.
mapfile -t ARGS < <(python3 - "$MODELS_DIR/$PROFILE.yaml" <<'PY'
import sys
try:
    import yaml
except ImportError:
    sys.exit("python3 yaml (PyYAML) is required to read profiles")
p = yaml.safe_load(open(sys.argv[1]))
for k in ("hf_id", "served_name", "max_model_len", "gpu_memory_utilization"):
    if p.get(k) in (None, ""):
        sys.exit(f"profile is missing {k}")
if p["served_name"] != "cie-vl":
    sys.exit(f"served_name must be cie-vl (the app asks for that name), got {p['served_name']}")
out = [p.get("vllm_image") or "vllm/vllm-openai:latest",
       "--model", p["hf_id"],
       "--served-model-name", p["served_name"]]
if p.get("quantization"):
    out += ["--quantization", str(p["quantization"])]
out += ["--max-model-len", str(p["max_model_len"]),
        "--gpu-memory-utilization", str(p["gpu_memory_utilization"])]
out += [str(a) for a in (p.get("extra_args") or [])]
for a in out:
    if "\n" in a:
        sys.exit("newline in profile value")
    print(a)
PY
)
# A failed python step inside <( ) does not stop the script, so check here.
if [ "${#ARGS[@]}" -lt 3 ]; then
  echo "could not read profile '$PROFILE' (see the message above); nothing started" >&2
  exit 1
fi
IMAGE="${ARGS[0]}"
VLLM_ARGS=("${ARGS[@]:1}")

DOCKER=(docker run --rm --gpus all --ipc=host -p 8000:8000
  -v "$HOME/.cache/huggingface:/root/.cache/huggingface")
# Gemma is gated: pass the token by name only, so its value never appears in output.
# Gated models (Gemma) need a token: take HF_TOKEN from the environment, else from a private file outside the repo.
HF_TOKEN_FILE="${HF_TOKEN_FILE:-$HOME/.config/cie/hf_token}"
if [ -z "${HF_TOKEN:-}" ] && [ -r "$HF_TOKEN_FILE" ]; then
  HF_TOKEN="$(tr -d '[:space:]' < "$HF_TOKEN_FILE")"
  export HF_TOKEN
fi
if [ -n "${HF_TOKEN:-}" ]; then DOCKER+=(-e HF_TOKEN); fi
DOCKER+=("$IMAGE" "${VLLM_ARGS[@]}")

echo "profile $PROFILE: serving ${VLLM_ARGS[1]} as cie-vl on port 8000"
if [ "${DRY_RUN:-0}" = "1" ]; then
  printf '%q ' "${DOCKER[@]}"; echo
  echo "dry run: nothing started"
  exit 0
fi
exec "${DOCKER[@]}"
