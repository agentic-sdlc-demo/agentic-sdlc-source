#!/usr/bin/env bash
# Build the Cloud Run components' images from a build package and push them (DEC-0025, DEC-0028).
#
#   ./build_images.sh [--no-push] [--repo REPOSITORY] [--tag TAG] [component ...]
#
# Run from agentic-sdlc-<commit>/terraform/. Each component builds from its own package folder (../<component>) with
# plain `docker build`, for linux/amd64 (Cloud Run). Components: the arguments, or every Cloud Run component the
# package holds. The agents run on Agent Runtime from their packages' agent_runtime/, so they are not built here.
#
#   --repo   Artifact Registry repository; default: terraform output image_repository (needs the shared apply).
#   --tag    image tag; default: the package's commit, from the folder name agentic-sdlc-<commit>.
#   --no-push  build only.
#
# Build arguments are passed when set in the environment: PYTHON_INDEX_URL (Python components' package index) and
# NPM_CONFIG_REGISTRY (sdlc_ui's npm registry). Prints the terraform.tfvars line of each image it pushed; set them one
# component at a time (README, step 7).
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
package="$(dirname "$here")"

# Package folder -> image name and Terraform variable.
declare -A image=(
  [user_agent_mcp]=user-agent-mcp
  [event_agent_mcp]=event-agent-mcp
  [knowledge_search]=knowledge-search
  [knowledge_ingest]=knowledge-ingest
  [code_workspace]=code-workspace
  [event_gateway]=event-gateway
  [a2a_router]=a2a-router
  [sdlc_ui]=sdlc-ui
)
order=(user_agent_mcp knowledge_search knowledge_ingest sdlc_ui a2a_router event_agent_mcp code_workspace event_gateway)

push=1
repo=""
tag=""
components=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-push) push=0 ;;
    --repo) repo="$2"; shift ;;
    --tag) tag="$2"; shift ;;
    -h|--help) sed -n '2,17p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*) echo "unknown option $1" >&2; exit 2 ;;
    *) components+=("$1") ;;
  esac
  shift
done

if [[ -z "$tag" ]]; then
  name="$(basename "$package")"
  [[ "$name" == agentic-sdlc-* ]] || { echo "not in agentic-sdlc-<commit>/terraform/: give --tag" >&2; exit 2; }
  tag="${name#agentic-sdlc-}"
fi
if [[ -z "$repo" ]]; then
  repo="$(cd "$here" && terraform output -raw image_repository 2>/dev/null)" ||
    { echo "no image_repository output: apply the shared resources first, or give --repo" >&2; exit 2; }
fi
if [[ ${#components[@]} -eq 0 ]]; then
  for c in "${order[@]}"; do [[ -f "$package/$c/Dockerfile" ]] && components+=("$c"); done
fi

args=()
[[ -n "${PYTHON_INDEX_URL:-}" ]] && args+=(--build-arg "PYTHON_INDEX_URL=$PYTHON_INDEX_URL")
[[ -n "${NPM_CONFIG_REGISTRY:-}" ]] && args+=(--build-arg "NPM_CONFIG_REGISTRY=$NPM_CONFIG_REGISTRY")

if [[ $push -eq 1 ]]; then
  gcloud auth configure-docker "${repo%%/*}" --quiet >/dev/null 2>&1
fi

built=()
for c in "${components[@]}"; do
  [[ -n "${image[$c]:-}" ]] || { echo "$c is not a Cloud Run component (${order[*]})" >&2; exit 2; }
  [[ -f "$package/$c/Dockerfile" ]] || { echo "$c is not in this package" >&2; exit 2; }
  ref="$repo/${image[$c]}:$tag"
  echo "== $c -> $ref"
  docker build --platform linux/amd64 "${args[@]}" -t "$ref" "$package/$c"
  [[ $push -eq 1 ]] && docker push "$ref"
  built+=("${c}_image = \"$ref\"")
done

echo
if [[ $push -eq 1 ]]; then
  echo "Pushed. terraform.tfvars, one component at a time:"
else
  echo "Built, not pushed. terraform.tfvars once pushed:"
fi
printf '  %s\n' "${built[@]}"
