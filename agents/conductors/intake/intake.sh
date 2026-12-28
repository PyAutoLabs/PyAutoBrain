#!/usr/bin/env bash
# agents/conductors/intake/intake.sh — the Intake Agent (Conception Agent).
#
# Intake is where a task is CONCEIVED: it turns raw input — a text-vomit idea, a
# bug report, an ideas.md bullet — into a formal, grouped, headed PyAutoMind
# prompt under <work-type>/<target>/<name>.md. It sits BEFORE create_issue /
# start_dev: it files a prompt, it never starts development.
#
#   raw input  ->  Intake Agent  ->  PyAutoMind <work-type>/<target>/<name>.md
#
# Boundary: /route infers a work-type and DISPATCHES (starts dev now); intake
# infers a work-type and FILES a prompt (defers). Low-confidence classification
# lands in triage/ (the existing unclassified bucket, reused). Difficulty is
# owned here and persisted into the header via the shared sizing faculty, so the
# Feature Agent later trusts the same number.
#
# Modes:
#   intake "<raw text>"          classify raw text (bare text => classify mode)
#   intake classify --file P     classify the contents of a file
#   intake ideas                 scan ideas.md; propose one prompt per bullet
#   intake census                inventory all filed prompts (always read-only)
#   intake dashboard             render the census as the Mind backlog page;
#                                --apply writes PyAutoMind/dashboard.md
#   intake formalise [prefix]    retroactively header the backlog prompts the
#                                census flags (word-vomit is intent, not defect);
#                                --apply writes the headers in place
#   intake reconcile [prefix]    rank backlog prompts that look already-shipped
#                                (vs the complete/ records / active/); always read-only —
#                                retiring a prompt stays human
#     --repo <target>            ALSO read <target>'s source for identifiers the
#                                prompts name — the only signal that sees a prompt
#                                with no Mind-side trace. Opt-in: without it no
#                                network access happens. Ranks for review in a
#                                `needs-review` band; never says shipped. A target
#                                that is not one repo (workspaces, priors, …) is
#                                refused, not guessed.
#     --strong                   ALSO run the close-out guard's strong legs
#                                (below) and list them first, graded above
#                                every vocabulary band
#   intake looks-shipped [prefix]
#                                the close-out guard: flag open drafts with
#                                STRONG evidence they shipped — a witness test
#                                now defined, a commit on an organism main
#                                naming the draft, a complete/ record that
#                                duplicates it. --root DIR (sibling checkouts;
#                                default the Mind's parent), --pr-cache FILE.
#                                --apply writes looks_shipped.json (never
#                                draft/); dismiss in looks_shipped_dismissed.md
#
# Flags (place before the subcommand; --mind DIR names the PyAutoMind checkout):
#   --apply    write the formal prompt file(s) / dashboard.md (default: dry-run)
#   --json     emit the machine-readable IntakeDecision / census
#
# The analysis core lives in _intake.py (stdlib-only). It writes ONLY under
# --apply; every other path is read-only.
#
# Exit codes: 0 produced a decision · 4 no input / could-not-resolve mind ·
# 5 bad usage.

set -uo pipefail

HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
source "$HERE/../../_common.sh"

as_json=0
apply=0
forward=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help) sed -n '2,58p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    --json) as_json=1; shift ;;
    --apply) apply=1; shift ;;
    --mind|--mind=*)   # the same checkout PYAUTO_MIND names
      if [[ "$1" == --mind=* ]]; then named="${1#--mind=}"; shift
      else named="${2:-}"; shift $(( $# > 1 ? 2 : 1 )); fi
      if [[ ! -d "$named" ]]; then
        echo "intake: --mind names no directory: '$named'" >&2; exit 4
      fi
      export PYAUTO_MIND="$named" ;;
    *) forward+=("$1"); shift ;;
  esac
done

mind="$(resolve_mind)" || exit 4

if [[ ${#forward[@]} -eq 0 ]]; then
  echo "intake: nothing to do — give raw text, 'classify --file P', or 'ideas'." >&2
  exit 5
fi
# A bare first token that is not a known subcommand -> classify mode on the rest,
# so `intake "raw idea"` and `intake --file p.md` both work as the front door.
case "${forward[0]}" in
  classify|ideas|census|dashboard|formalise|reconcile|looks-shipped) ;;
  *) forward=(classify "${forward[@]}") ;;
esac

flags=()
[[ "$as_json" -eq 1 ]] && flags+=(--json)
[[ "$apply" -eq 1 ]] && flags+=(--apply)

exec python3 "$HERE/_intake.py" --mind "$mind" "${flags[@]}" "${forward[@]}"
