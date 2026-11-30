#!/usr/bin/env bash
#
# pull_all_main.sh — checkout the default branch (main/master) in every repo
# the body map (PyAutoMind/repos.yaml) names, and fast-forward pull it from
# origin.
#
# Repos are found the way every other Brain tool finds them
# (agents/_repo_paths.py): directly under the workspace root (a remote session,
# a task bundle) or one family directory down (organs/, galaxy/, lens/, ... on
# a developer box). Checkouts the body map does not name — scratch clones,
# personal repos — are left alone and listed at the end: this script switches
# branches, and a scratch clone's feature branch is not its to switch. With no
# repos.yaml on disk every discovered checkout is visited instead, with a
# warning.
#
# Regenerated dataset/ artifacts (tracked .fits/.png/.json rewritten by running
# tutorials/scripts locally) are discarded so they don't block the pull. Any
# repo that still has tracked local modifications after that — i.e. real work —
# is skipped and left completely untouched. Untracked files never block a pull.
# Nothing is ever reset or cleaned.
#
# Workspace root: PYAUTO_ROOT (bin/_pyauto_root.sh) — override to point at
# a different checkout, mirroring bin/pyauto-brain's sibling resolution.

set -u

BIN_DIR="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
. "$BIN_DIR/_pyauto_root.sh"
. "$BIN_DIR/_repo_paths.sh"
ROOT="$PYAUTO_ROOT"
[ -d "$ROOT" ] || { echo "workspace root not found: $ROOT" >&2; exit 1; }

declared="$(pyauto_repo_list_declared "$ROOT")" || {
    echo "could not list the workspace's repos under $ROOT" >&2
    exit 1
}

skipped=()
failed=()

while IFS=$'\t' read -r name repo; do
    [ -n "$repo" ] || continue
    printf '\n=== %s ===\n' "${repo#"$ROOT"/}"

    # Discard regenerated dataset/ noise (tracked modifications only) so it
    # doesn't block the checkout/pull. Untracked files in dataset/ are left be.
    if [ -d "$repo/dataset" ] && \
       [ -n "$(git -C "$repo" status --porcelain --untracked-files=no -- dataset/)" ]; then
        echo "  discarding regenerated dataset/ changes"
        git -C "$repo" checkout -- dataset/
    fi

    # If tracked modifications remain, that's real work -> skip, untouched.
    if [ -n "$(git -C "$repo" status --porcelain --untracked-files=no)" ]; then
        echo "  SKIP: uncommitted work (not dataset noise)"
        skipped+=("$name")
        continue
    fi

    # Pick the default branch: prefer main, fall back to master.
    if git -C "$repo" show-ref --verify --quiet refs/heads/main; then
        branch=main
    elif git -C "$repo" show-ref --verify --quiet refs/heads/master; then
        branch=master
    else
        echo "  SKIP: no main/master branch"
        skipped+=("$name")
        continue
    fi

    git -C "$repo" checkout "$branch" || { echo "  checkout failed"; failed+=("$name"); continue; }
    git -C "$repo" pull --ff-only origin "$branch" || { echo "  pull failed"; failed+=("$name"); }
done <<< "$declared"

# Checkouts on disk the body map does not name: reported, never touched.
undeclared=()
while IFS=$'\t' read -r name repo; do
    [ -n "$repo" ] || continue
    grep -qxF "$name"$'\t'"$repo" <<< "$declared" || undeclared+=("${repo#"$ROOT"/}")
done <<< "$(pyauto_repo_list "$ROOT")"

echo
[ ${#skipped[@]} -eq 0 ] || echo "Skipped (left untouched): ${skipped[*]}"
[ ${#failed[@]} -eq 0 ] || echo "Failed: ${failed[*]}"
[ ${#undeclared[@]} -eq 0 ] || echo "Not in the body map, left alone: ${undeclared[*]}"
echo "Done."
