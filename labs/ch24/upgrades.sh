#!/usr/bin/env bash
# Chapter 24: is anything in the stack out of date? Compares each pin in versions.env with the project's releases
# on GitHub, and lists any release since the pin (pre-releases too, marked). It upgrades nothing.
#
#   bash labs/ch24/upgrades.sh          (make upgrades)
#
# GitHub allows 60 unauthenticated API calls an hour; set GITHUB_TOKEN to raise that.
set -euo pipefail
cd "$(dirname "$0")/../.."
set -a
# shellcheck source=../../versions.env
. ./versions.env
set +a
auth=()
[ -n "${GITHUB_TOKEN:-}" ] && auth=(-H "Authorization: Bearer $GITHUB_TOKEN")
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT

check() {  # check <name> <owner/repo> <pinned tag>
  curl -fsSL "${auth[@]}" "https://api.github.com/repos/$2/releases?per_page=30" > "$tmp"
  python3 - "$1" "$3" "$tmp" <<'EOF'
import json, re, sys
name, pinned, path = sys.argv[1:]


def key(tag):  # a version as numbers, so v1.20.5 sorts below v1.21.3 whatever the release dates
    nums = [int(n) for n in re.findall(r"\d+", tag.split("-")[0])]
    return nums, "-" not in tag


rel = [r for r in json.load(open(path)) if not r["draft"] and not r["tag_name"].startswith("sdk-")]
stable = max((r for r in rel if not r["prerelease"]), key=lambda r: key(r["tag_name"]))
print(f"{name:<24} pinned {pinned:<9} newest stable {stable['tag_name']} of {stable['published_at'][:10]}")
newer = sorted((r for r in rel if key(r["tag_name"]) > key(pinned)), key=lambda r: key(r["tag_name"]), reverse=True)
for r in newer:
    kind = "pre-release" if r["prerelease"] else "release"
    print(f"    newer: {r['tag_name']} ({kind}, {r['published_at'][:10]})")
if not newer:
    print("    nothing newer: the pin is the newest release")
EOF
}

check "Kubeflow Pipelines" kubeflow/pipelines "$KFP_VERSION"
check "Kubeflow Model Registry" kubeflow/hub "$MODEL_REGISTRY_VERSION"
check "KServe" kserve/kserve "$KSERVE_VERSION"
check "cert-manager" cert-manager/cert-manager "$CERT_MANAGER_VERSION"
check "kind" kubernetes-sigs/kind "$KIND_VERSION"
