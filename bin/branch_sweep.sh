#!/usr/bin/env bash
# branch_sweep.sh — the executable half of the repo_cleanup sweep, in a form
# that runs where the *session* cannot.
#
# WHY THIS EXISTS. A cloud/web Claude session (phone, claude.ai/code) can read
# every repo but cannot delete a remote ref: `git push origin --delete` comes
# back 403 from GitHub, and the GitHub tool surface exposed to those sessions
# has no delete-ref call at all. The proxy is not the blocker (it logs no relay
# failure) — the session credential simply is not allowed to remove refs. That
# left branch cleanup a laptop-only task, which is why 233 branches had piled
# up across Mind and Brain by 2026-08-25.
#
# A workflow's GITHUB_TOKEN is a different credential with `contents: write` —
# the same class that already self-heals dashboard.md straight onto main. So
# the sweep runs *inside the repo* on Actions, and any surface that can
# dispatch a workflow (mobile chat included) can drive it.
#
# WHAT IT WILL NOT DO. Deletion is irreversible from the branch's point of
# view, so the safety gates from skills/repo_cleanup/SKILL.md are enforced here
# rather than assumed of the caller:
#
#   * `main`, `master`, and the default branch          — never a candidate
#   * `archive/condemned/*`                             — PyAutoGut transit refs;
#     voiding these before their sweep-after date destroys the recovery path
#     the Gut exists to provide. The Gut voids them, not us.
#   * any branch that is the head of an OPEN pull request
#   * any branch git cannot prove is already contained in the base
#   * `integration/*`                                   — batch review refs,
#     published by the retired `batch collect --integration --push`. These are deliberately
#     NOT contained in the base — previewing a merge before it happens is the
#     whole point — so the containment proof can never clear them, and they
#     would otherwise be kept forever. They are cleared BY DATE ALONE: the
#     `sweep-after:` on the batch record that published them, read from
#     `--records`. No records dir, no record, or no date -> protected.
#
# Containment is decided by branch_contribution.sh — the blessed tool, never a
# hand-rolled ahead-count (see docs/agent_failure_modes.md D1/D2: that question
# was got wrong three times in one day). MERGED and ABSORBED are certain. A
# CONTRIBUTES branch is deleted ONLY if it clears the squash check below.
#
# THE SQUASH CHECK. git 2.34 cannot see through a squash-merge: the branch
# reads CONTRIBUTES even though main holds every line of it. Rather than trust
# that, we prove it — find the first-parent commit on the base whose subject
# ends `(#N)` for a PR N whose head SHA is this branch's tip, and require its
# patch-id to equal the branch's own diff. Same content, arrived by a different
# route. Anything short of an exact match stays.
#
# Usage:
#   branch_sweep.sh --repo <path> --owner <o> --name <n> [--mode audit|delete]
#                   [--base origin/main] [--limit N] [--records <dir>]
#
# --records points at a checkout of PyAutoMind's `batches/` — the only thing
# that knows when an `integration/*` ref stops being worth keeping. Omitted or
# unreadable, every integration branch is protected: the failure mode of a
# missing Mind is "keep", which is the direction that cannot lose work.
#
# Exit: 0 clean · 1 usage/setup error · 2 one or more deletions failed.

set -uo pipefail

REPO="" OWNER="" NAME="" MODE="audit" BASE="origin/main" LIMIT=0 RECORDS=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --repo)  REPO="$2";  shift 2 ;;
        --owner) OWNER="$2"; shift 2 ;;
        --name)  NAME="$2";  shift 2 ;;
        --mode)  MODE="$2";  shift 2 ;;
        --base)  BASE="$2";  shift 2 ;;
        --limit) LIMIT="$2"; shift 2 ;;
        --records) RECORDS="$2"; shift 2 ;;
        *) echo "branch_sweep: unknown argument '$1'" >&2; exit 1 ;;
    esac
done
[[ -n "$REPO" && -n "$OWNER" && -n "$NAME" ]] || {
    echo "usage: branch_sweep.sh --repo <path> --owner <o> --name <n> [--mode audit|delete]" >&2
    echo "                       [--base origin/main] [--limit N] [--records <dir>]" >&2
    exit 1
}
[[ "$MODE" == "audit" || "$MODE" == "delete" ]] || {
    echo "branch_sweep: --mode must be 'audit' or 'delete' (got '$MODE')" >&2; exit 1
}

g() { git -C "$REPO" "$@"; }

# --- prerequisites, before anything is touched -------------------------------
# Checked up front, and deliberately before the fetches below: without gh we
# cannot see open PRs, so we would refuse to sweep anyway — and refusing after
# rewriting the caller's clone (an unshallow is not free and not undoable)
# would be a rude way to say no.
. "$(dirname "${BASH_SOURCE[0]}")/_gh.sh"
have_gh_cli || {   # `gh pr list` below is porcelain: REST-only gh is not enough
    echo "branch_sweep: cannot rule out open PRs, refusing to sweep" >&2
    require_gh_cli branch_sweep
    exit 1
}
open_prs=$(gh pr list --repo "$OWNER/$NAME" --state open --limit 500 \
               --json headRefName --jq '.[].headRefName' 2>/dev/null)
if [[ -z "$open_prs" ]] && ! gh auth status >/dev/null 2>&1; then
    echo "branch_sweep: gh is not authenticated — cannot rule out open PRs" >&2
    exit 1
fi

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=branch_contribution.sh
source "$here/branch_contribution.sh"

# --- history the verdicts depend on -----------------------------------------
# A shallow clone makes every ancestry question wrong in the same direction:
# nothing looks contained, so a MERGED branch reports CONTRIBUTES and the sweep
# silently protects everything. Deepen before asking anything.
#
# Ask git the question directly. Testing for a `shallow` file under
# `rev-parse --git-dir` does NOT work: with `-C` that path comes back relative
# to *our* cwd, not the repo's, so the answer is really "is the process's own
# directory a shallow clone?" — which on an Actions runner (whose checkout is
# shallow by default) is a confident yes about entirely the wrong repository.
if [[ "$(g rev-parse --is-shallow-repository 2>/dev/null)" == "true" ]]; then
    echo "→ unshallowing (verdicts are meaningless on a truncated history)"
    g fetch --unshallow --quiet origin || { echo "branch_sweep: unshallow failed" >&2; exit 1; }
fi
g fetch --prune --quiet origin || { echo "branch_sweep: fetch failed" >&2; exit 1; }
# PR head refs let us match a branch tip to the PR that carried it.
g fetch --quiet origin '+refs/pull/*/head:refs/remotes/pr/*' 2>/dev/null || true
g rev-parse --verify --quiet "$BASE^{commit}" >/dev/null || {
    echo "branch_sweep: base '$BASE' not found" >&2; exit 1; }

# --- PR tip index: branch tip SHA -> PR numbers ------------------------------
declare -A PR_FOR_SHA
while read -r sha ref; do
    PR_FOR_SHA[$sha]="${PR_FOR_SHA[$sha]:-} ${ref#refs/remotes/pr/}"
done < <(g for-each-ref --format='%(objectname) %(refname)' refs/remotes/pr)

# Squash-merge commits land on the base as first-parent subjects ending `(#N)`.
mapfile -t landed < <(g log --first-parent --format='%s' "$BASE" \
                        | sed -nE 's|.*\(#([0-9]+)\)$|\1|p' | sort -u)
landed_set=" ${landed[*]} "

# The authoritative answer, when the runner can reach the API: ask GitHub
# whether a MERGED pull request carried exactly this branch at exactly this
# tip. Nothing local can beat this — the patch-id proof below exists only for
# the offline case, and it is strictly more conservative (on the 2026-08-25
# sweep it cleared 13 of PyAutoMind's 19 squash-merges; this cleared all 19).
merged_pr_for() {
    local branch="$1" tip
    tip=$(g rev-parse "$branch")
    gh api "repos/$OWNER/$NAME/commits/$tip/pulls" \
       --jq ".[] | select(.merged_at != null and .head.ref == \"${branch#origin/}\") | .number" \
       2>/dev/null | head -1
}

TODAY="$(date -u +%F)"

# The date after which one `integration/*` branch may be deleted, or empty.
#
# An integration ref is a merge preview: it is cut from the base and carries
# every member's head, so it is unmergeable-by-construction and the containment
# proof will never clear it. Its licence to exist is a date, not an ancestry —
# the `- sweep-after:` on the batch record that published it, found by that
# record naming this repo and this branch in its `- integration-remote:` line
# (`<Repo>:<branch>`, comma-separated, written under the same repo NAME this
# script was given as --name). No record, no date, no deletion.
integration_sweep_after() {
    local b="$1" f line want pat
    [[ -n "$RECORDS" && -d "$RECORDS" ]] || return 0
    # Compared as a literal: a dotted repo name (a Pages site, say) would
    # otherwise bring regex wildcards to a question whose wrong answer deletes
    # a branch.
    want=$(printf '%s:%s' "$NAME" "$b" | sed 's/[][^$.*+?(){}|\\]/\\&/g')
    # The entry must sit on its own between separators, so `MyRepo:x`
    # cannot answer for `Repo:x`.
    pat="^- integration-remote:.*[[:space:],:]${want}([,[:space:]]|\$)"
    for f in "$RECORDS"/*.md; do
        [[ -f "$f" ]] || continue
        grep -qE "$pat" "$f" || continue
        line=$(sed -nE 's/^- sweep-after:[[:space:]]*([0-9]{4}-[0-9]{2}-[0-9]{2}).*/\1/p' "$f" | head -1)
        printf '%s' "$line"
        return 0
    done
}

# Returns 0 and echoes the proving commit when `branch` is a confirmed squash
# of a PR already on the base; returns 1 otherwise.
squash_proof() {
    local branch="$1" tip commit base_of pid_branch pid_commit n
    tip=$(g rev-parse "$branch")
    for n in ${PR_FOR_SHA[$tip]:-}; do
        [[ "$landed_set" == *" $n "* ]] || continue
        commit=$(g log --first-parent --format='%H %s' "$BASE" \
                   | awk -v n="$n" '$0 ~ "\\(#"n"\\)$" {print $1; exit}')
        [[ -n "$commit" ]] || continue
        base_of=$(g merge-base "$commit^" "$tip") || continue
        pid_branch=$(g diff "$base_of" "$tip"       | git patch-id --stable | cut -d' ' -f1)
        pid_commit=$(g diff "$commit^" "$commit"    | git patch-id --stable | cut -d' ' -f1)
        if [[ -n "$pid_branch" && "$pid_branch" == "$pid_commit" ]]; then
            echo "$n:${commit:0:8}"; return 0
        fi
    done
    return 1
}

default_branch=$(g symbolic-ref --quiet --short refs/remotes/origin/HEAD 2>/dev/null)
default_branch="${default_branch#origin/}"
default_branch="${default_branch:-main}"

# Trunk names are protected whether or not they are THIS repo's default.
# A repo migrated main<-master keeps the old trunk as an ordinary branch, and
# once it is fully contained in main the sweep would happily delete it —
# breaking every stale clone, bookmark and doc that still points at it. The
# skill's own recipe has always excluded both names (`grep -vE
# '^(main|master)$'`); protecting only the default silently dropped half of
# that. Found by the first org-wide audit, where one repo's `master` survived
# on unique content alone.
is_trunk() { [[ "$1" == "$default_branch" || "$1" == "main" || "$1" == "master" ]]; }

# --- classify ----------------------------------------------------------------
safe=() keep=() protected=()
while read -r b; do
    [[ -n "$b" && "$b" != "HEAD" ]] || continue
    is_trunk "$b" && continue
    case "$b" in
        archive/condemned/*) protected+=("$b	gut-transit-ref"); continue ;;
        integration/*)
            # ISO dates compare correctly as strings. The test is >= TODAY,
            # not > TODAY: `sweep-after: <today>` is the day the human sits
            # down to read the preview, and a sweep firing that morning deletes
            # the branch out from under the review it exists for. Expiry starts
            # the day AFTER.
            d=$(integration_sweep_after "$b")
            if [[ -z "$d" ]]; then
                protected+=("$b	integration-no-sweep-after"); continue
            elif [[ "$d" > "$TODAY" || "$d" == "$TODAY" ]]; then
                protected+=("$b	integration-until-$d"); continue
            fi
            safe+=("$b	integration-expired-$d"); continue ;;
    esac
    if [[ -n "$open_prs" ]] && grep -qxF "$b" <<<"$open_prs"; then
        protected+=("$b	open-pr"); continue
    fi
    verdict=$(branch_contribution "$REPO" "origin/$b" "$BASE"); word=${verdict%% *}
    case "$word" in
        MERGED|ABSORBED) safe+=("$b	$word") ;;
        CONTRIBUTES)
            # git says this has unique content. It may still be a squash-merge
            # git 2.34 cannot see through — so ask GitHub, then fall back to
            # proving it locally. Unproven means kept, never deleted.
            if pr=$(merged_pr_for "origin/$b") && [[ -n "$pr" ]]; then
                safe+=("$b	MERGED-PR#$pr")
            elif proof=$(squash_proof "origin/$b"); then
                safe+=("$b	SQUASHED(PR#${proof%%:*})")
            else
                keep+=("$b	unmerged")
            fi ;;
        *) keep+=("$b	$word") ;;   # UNKNOWN is never safe
    esac
    # Full refnames, not `:short`. Git abbreviates refs/remotes/origin/HEAD to
    # bare `origin`, which survives an `origin/` strip and a `!= HEAD` guard,
    # then reads as a branch named "origin" with verdict UNKNOWN — a symbolic
    # ref rendered as an unmerged branch. Harmless (UNKNOWN is never deletable)
    # but it is a null result dressed as a finding, which is the D1 mistake.
done < <(g for-each-ref --format='%(refname)' refs/remotes/origin \
           | sed 's|^refs/remotes/origin/||')

echo
echo "Branch sweep — $OWNER/$NAME (mode: $MODE, base: $BASE)"
echo "  ${#safe[@]} contained · ${#keep[@]} unmerged · ${#protected[@]} protected"
echo
[[ ${#protected[@]} -gt 0 ]] && { echo "PROTECTED (never swept)"; printf '  %s\n' "${protected[@]}"; echo; }
[[ ${#keep[@]}      -gt 0 ]] && { echo "KEEP (unique content)";   printf '  %s\n' "${keep[@]}";      echo; }
[[ ${#safe[@]}      -eq 0 ]] && { echo "Nothing to sweep."; exit 0; }

echo "CONTAINED IN $BASE"
printf '  %s\n' "${safe[@]}"
echo

if [[ "$MODE" == "audit" ]]; then
    echo "audit mode — nothing deleted. Re-dispatch with mode=delete to act."
    exit 0
fi

# --- delete ------------------------------------------------------------------
# Two things learned the hard way on the first org-wide delete run, where 99
# pushes failed and the log recorded nothing but the word FAILED 99 times:
#
#   * KEEP THE ERROR. `push >/dev/null 2>&1` throws away the one piece of
#     information a failure carries. A run that cannot say why it failed is
#     barely better than one that failed silently.
#   * STOP EARLY. Delete permission is a property of the credential, not of
#     the branch, so the first few failures already answer the question for
#     all of them. Grinding through 99 doomed pushes just buries the reason
#     and burns the API budget.
# WHICH line of a failed push is the reason. `grep -m1 error|fatal` looked
# enough until a run hit git's own chatter first: with `push.negotiate` set,
# git 2.43 emits `fatal: --negotiate-only needs one or more
# --negotiation-tip=*` followed by `warning: push negotiation failed;
# proceeding anyway` BEFORE the push it then goes on to make and have refused.
# The first `fatal:` in the output was therefore a harmless fallback notice,
# and the actual `remote: error: denying ref deletion` three lines below it was
# never printed. Versions also differ in what they say and whether the server's
# words arrive `remote:`-prefixed, so rank rather than take-the-first: the
# server's own refusal, then git's per-ref rejection line, then any remaining
# error, then whatever there is. Noise lines are dropped outright — they
# describe a retry, not a failure.
push_failure_reason() {
    local raw="$1" line
    local clean
    clean=$(printf '%s\n' "$raw" \
        | sed 's/\r$//; s/^remote:[[:space:]]*//; s/[[:space:]]*$//' \
        | grep -v '^$' \
        | grep -viE 'negotiat|^warning:|^to |^everything up-to-date')
    for pat in \
        '(denying|denied|permission|forbidden|protected|not allowed|pre-receive)' \
        '^!?[[:space:]]*\[(remote )?rejected\]|\[rejected\]' \
        '^(error|fatal):'
    do
        line=$(grep -iEm1 "$pat" <<<"$clean") && [ -n "$line" ] && { printf '%s\n' "$line"; return 0; }
    done
    head -1 <<<"$clean"
}

deleted=0 failed=0 n=0 streak=0
for entry in "${safe[@]}"; do
    b="${entry%%	*}"
    if [[ "$LIMIT" -gt 0 && "$n" -ge "$LIMIT" ]]; then
        echo "  (limit $LIMIT reached — $(( ${#safe[@]} - n )) left for the next run)"; break
    fi
    n=$((n + 1))
    if err=$(g push origin --delete "$b" 2>&1); then
        echo "  deleted  $b"; deleted=$((deleted + 1)); streak=0
    else
        reason=$(push_failure_reason "$err")
        echo "  FAILED   $b — ${reason:-no error text returned}"
        failed=$((failed + 1)); streak=$((streak + 1))
        if [[ "$streak" -ge 3 ]]; then
            echo
            echo "  Stopping: $streak deletions in a row failed for the same credential."
            echo "  That is a permission property, not a per-branch one — the remaining"
            echo "  $(( ${#safe[@]} - n )) would fail identically. Nothing has been deleted."
            break
        fi
    fi
done
echo
echo "→ $deleted deleted, $failed failed, ${#keep[@]} kept, ${#protected[@]} protected"
[[ "$failed" -eq 0 ]] || exit 2
