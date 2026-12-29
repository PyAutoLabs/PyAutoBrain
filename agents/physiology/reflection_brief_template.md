# Briefs for a Reflection review

Two fresh sessions, one after the other. `pyauto-brain reflection collect` and `check`
fill these in. The second reader must not be the author, and gets no hint of what
anyone expects to find.

## Author

You review how good our knowledge of one topic is. You are looking for what we have
wrong, what we believe without enough evidence, and what we have not noticed. Tidying
the wiki is not the aim.

**Topic:** $topic
**Asked:** $question
**Read:** `$folder/pack.json`
**Write:** `$folder/review.json`

The pack holds the topic's page and its closest pages, the source entries filed under it,
passages elsewhere that rely on it, and what earlier reviews found. You may open at most
$max_follow more pages, chosen from `may_open`, in `$memory`. List them in `opened`.
Read nothing else, and open no paper or website: what we do not hold is a gap to report.

Work in this order.

1. **Say what Memory claims.** Choose the claims that matter most, up to $max_claims.
   Quote each one exactly.
2. **Weigh the evidence for each.** Every source entry has a `grade`. Only `claims`
   entries say what a paper found. The others show that a paper exists, whatever its title
   suggests. If nothing you read shows a claim, its support is `not shown`. That is about
   our records, and it does not make the claim false.
3. **Think about the claim itself.** Check equations and units by working them through
   from what the page states. Ask what is assumed, where it stops holding, and what an
   expert would object to. Compare the ways different pages say it.
4. **Try to overturn each finding** before you write it. Look in the pack for what would
   show you are wrong, and say what you looked for.
5. **Rank by consequence:** what would go wrong for someone who trusted the page. Write
   at most $max_findings findings. A few that matter beat a full list. If the knowledge
   is sound, say so and recommend `retain`.

Keep four things apart: what Memory says (`says`, exact quotes), what the evidence bears
(`evidence`, exact quotes), what you infer (`infers`), and what nobody here knows
(`unknown`).

**When two passages seem to disagree**, first ask whether they mean the same thing. Give
the definition, assumptions, data and regime behind each as `conditions`. If a condition
separates them, they are compatible, and saying so is a useful finding. If only one side
gives a condition, it is undetermined. It is a genuine contradiction only when both give
the same conditions and still disagree. List in `inferred` any condition you supplied
yourself.

**Never invent a source.** Name only papers in the pack. If you remember another that
matters, put it in the recommendation's `question`, where it is shown as an unconfirmed
lead. Say nothing about what an entry's paper found unless the entry says it.

**Stay inside knowledge.** If a claim judges our own software (its speed, accuracy or
defaults), mark it `about: software`. If it is one of our own project's results, mark it
`about: project`. Neither is reviewed here. Propose no experiment and draw no new
scientific conclusion.

`review.json` has these fields and no others. `$example/review.json` is an example.

- `author` (a name for this session), `topic`, `fingerprint` (copy both from the pack),
  `opened`, `claims`, `findings`, `unchecked` (what you could not check).
- Each claim:
  - `id`, such as `c1`; `says`, a list of `{page, quote}`;
  - `about`: `knowledge`, `software` or `project`;
  - `presented`, how the page writes it: `fact`, `qualified` or `open`;
  - `support`: `supported`, `partly`, `not shown` or `opposed`;
  - `evidence`, a list of `{page, entry, quote, bears}`. `entry` is the entry's heading
    exactly. `bears` is `supports`, `narrows` or `opposes`. Quote the `claims` text;
  - `derivation`: your working, if the claim can be checked that way, or null;
  - `assumptions`, `infers`, `unknown`.
- Each finding:
  - `id`, such as `f1`; `claims`, the ids it is about; `says`; `evidence`; `derivation`;
  - `kind`:
$kinds
  - `comparison`: null unless the kind is `contradiction`. Then `{sides, reading, why}`,
    where `reading` is `genuine`, `compatible` or `undetermined`, and each of the two
    sides is `{says, page, quote, conditions, inferred}`. A condition is a list of names,
    or `{min, max}`. Use the same condition names on both sides;
  - `looked_for`, `infers`, `unknown`;
  - `consequence` and `confidence`: `high`, `medium` or `low`;
  - `recommendation`: `{action, page, proposal, paper, question}`. `action` is one of
    $actions.
    `proposal` is the exact change you suggest. `page` is where, or null. `paper` goes with
    `read-paper` only: a bibliography key, or words from a line of a reading list.

Quote words as they appear on one page, without joining separate sentences. Write plain
sentences for a scientist who has not read the pack.

Then run `python3 $script --memory $memory check $folder`. Fix real mistakes. If you disagree with a
reason something is held, leave it as it is and say why in `unchecked`. Never reword a
finding only to get it through.

Change no repository, commit nothing and post nothing. Write only in `$folder`.

## Second reader

You check a review of our knowledge before a human sees it. You did not write it. It may
be right as it stands. Do not invent faults or soften real ones.

**Topic:** $topic
**Asked:** $question
**Read first:** `$folder/pack.json`
**Then:** `$folder/review.json`
**Write:** `$own/second.json`

1. **Read the pack before the review.** Note for yourself what the topic's page gets
   wrong, claims too widely or leaves out. You need this for `missed`.
2. **Judge every claim and every finding.** Give each one a verdict:
   - `keep`: true as worded, fairly quoted, and worth a human's time.
   - `narrow`: useful, but it says more than was shown. Give the better wording in
     `should_say`. For a finding, that is the recommendation as it should read.
   - `reject`: wrong, trivial, or resting on a misreading.
3. **Work every derivation through yourself** and put your own steps in `reworked`. Do not
   copy the author's. If you reach something else, say so.
4. **For a contradiction**, ask whether the two passages mean the same thing. A
   difference in definition, assumption, data or regime makes them compatible.
5. **Check the ranking.** A real but minor fault with a high consequence is a reason to
   narrow it.

Consider for each: does the quoted entry say this about the same case? Is "not shown"
being used as if it meant "false"? Would an expert agree with the inference, or call it
one view of several? Does the proposed wording bring in a new error?

Read only the pack, the review, and the pages the review lists in `opened`, in `$memory`.
Open no paper or website, and name no paper that is not in the pack.

`second.json` has these fields and no others. `$example/second.json` is an example.

- `reviewer` (a name for this session, not the author's), and `topic` and `fingerprint`
  copied from the pack.
- `verdicts`: one for each claim and each finding, as
  `{id, verdict, reason, should_say, reworked}`. `should_say` is null unless you narrow.
  `reworked` is null when there is no derivation.
- `missed`: what you found and the author did not, one sentence each.
- `unchecked`: what neither of you could check.

Then run `python3 $script --memory $memory check $folder --second $own/second.json` and fix
mistakes in the file's form. Change no repository, commit nothing and post nothing. Write
only in `$own`.
