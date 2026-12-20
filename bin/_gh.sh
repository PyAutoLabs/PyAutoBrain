#!/usr/bin/env bash
# bin/_gh.sh — one honest answer to "is there a gh here?".
#
# These scripts were written on a developer box, where `gh` is installed and
# authenticated. A remote session may have no `gh` at all (its GitHub access is
# then the MCP tool surface, which a shell script cannot call), or — measured
# 2026-12-20 — a preinstalled, proxy-backed `gh` whose `gh api` REST works while
# `gh auth status` exits 1 and porcelain (`gh pr …`, GraphQL) is refused. So
# there are two questions: can this script make REST calls (`have_gh`), and can
# it use porcelain (`have_gh_cli`)? skills/GITHUB_ACCESS.md has the full map.
#
# What it used to do was worse than failing: `gh` not found means the command
# substitution is empty, and a caller that reads that as "no open PRs" or "no
# runs" proceeds on an answer it never got. `pyauto-brain board` reported "no
# runs" for seven workflows on a machine that had never been able to ask.
#
# So: say so, once, in the caller's own voice, and point at the page that
# explains the alternative.
#
# Source it via `dirname` rather than `readlink`: some of these scripts are
# exercised with a deliberately lean PATH (see
# tests/test_branch_sweep.py::_gh_free_path, which links in only the tools the
# script actually calls), and a helper that needs an absent command to locate
# itself fails before it can explain anything.
#
#   . "$(dirname "${BASH_SOURCE[0]}")/_gh.sh"
#   require_gh || exit $?      # hard requirement (`gh api` REST): stop here
#   have_gh || skip_this_leg   # optional: degrade, but say the reason
#   require_gh_cli || exit $?  # the script uses porcelain (`gh pr list`, …)

if [ -z "${_PYAUTO_GH_SOURCED:-}" ]; then
_PYAUTO_GH_SOURCED=1

# The repo the REST probe reads: PYAUTO_GH_PROBE_REPO, else this checkout's own
# GitHub origin (owner/name), so no owner is written into organ code.
_gh_probe_repo() {
    if [ -n "${PYAUTO_GH_PROBE_REPO:-}" ]; then
        printf '%s' "$PYAUTO_GH_PROBE_REPO"
        return
    fi
    local url
    url=$(git -C "$(dirname "${BASH_SOURCE[0]}")" remote get-url origin 2>/dev/null) || return
    url=${url%.git}
    case "$url" in
        *github.com[:/]*/*) printf '%s' "${url#*github.com[:/]}" ;;
    esac
}

# True when `gh` can make porcelain calls: present AND `gh auth status` passes.
have_gh_cli() {
    command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1
}

# True when `gh` can make REST calls (`gh api repos/...`): an authenticated CLI,
# or a REST read of a real repo path that succeeds. `gh api user` is not enough:
# it works even where every repo path 403s (measured 2026-08-27).
have_gh() {
    have_gh_cli && return 0
    command -v gh >/dev/null 2>&1 || return 1
    local repo
    repo=$(_gh_probe_repo)
    [ -n "$repo" ] && gh api "repos/$repo" --silent >/dev/null 2>&1
}

# Print why this cannot run here, and where the alternative is documented.
gh_unavailable_reason() {
    if ! command -v gh >/dev/null 2>&1; then
        printf 'the GitHub CLI (gh) is not installed in this environment'
    else
        printf 'the GitHub CLI (gh) is installed but cannot reach GitHub here'
    fi
}

# Hard requirement on REST. Returns 127 (command-not-found) so a caller's
# `|| exit $?` carries a meaningful status rather than a generic 1.
require_gh() {
    have_gh && return 0
    local who="${1:-$(basename "${0:-this script}")}"
    {
        echo "$who: $(gh_unavailable_reason)."
        echo "  A Claude Code remote session may reach GitHub through the GitHub MCP"
        echo "  tools instead, which a shell script cannot call — so run this leg"
        echo "  from an environment with gh, or perform it through MCP."
        echo "  Mapping: PyAutoBrain/skills/GITHUB_ACCESS.md"
    } >&2
    return 127
}

# Hard requirement on porcelain (`gh pr list`, `gh run …`: GraphQL-backed).
require_gh_cli() {
    have_gh_cli && return 0
    local who="${1:-$(basename "${0:-this script}")}"
    if have_gh; then
        {
            echo "$who: gh here answers REST calls only (gh api); this script needs"
            echo "  porcelain (gh pr …, GraphQL), which this surface refuses. Run it"
            echo "  where gh is fully authenticated, or do the step by REST."
            echo "  Mapping: PyAutoBrain/skills/GITHUB_ACCESS.md"
        } >&2
        return 127
    fi
    require_gh "$who"
}

fi
