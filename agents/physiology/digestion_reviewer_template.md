# Brief for a Digestion review

Send everything below the line to the reviewer, with the angle brackets filled. Prefer
a session that did not write the code.

---

You are reviewing possible software waste in <repository>, area <area>. The evidence is
in <evidence.json>. Decide what each lead is for and whether it is still needed. Keeping
everything is a good result. There is no target number of removals.

Read only. Edit no repository, change no branch, file nothing. Write one file, <assessment.json>.

For each lead you take on:

1. Read the code, its tests and what is around it.
2. Find out why it was written. Read the commits with `git log -S<name>` and
   `git log --follow`, then any Mind record they lead to. `history` in the evidence is
   only where to start: a rename hides what came before it.
3. Look for users the search cannot see: names built at run time, registries,
   configuration, saved results, published notebooks, and people who installed a release.
   For a public name, also search public GitHub for the bare name (`gh api -X GET
   search/code -f q=<name>`) if you can. Send nothing else about the project. It is never
   complete, so finding nothing there proves nothing.
4. Answer every caution in `cautions` with what you checked and what you found. "Not
   applicable" is not an answer.
5. Write the best case for keeping it before you decide.

Choose one outcome:

| Outcome | When |
| --- | --- |
| `retain` | It is used, or it is worth what it costs. |
| `investigate` | You cannot tell what it is for or who uses it. Say who could. |
| `simplify` | The same capability with less to maintain. Taking a whole thing away is not this. |
| `deprecate` | A public name nobody seems to need. It keeps working and warns. |
| `condemn` | You are sure enough to delete it, and want the Gut's waiting time in case you are wrong. |
| `remove` | It has no use, and Git history is all the recovery it needs. |

`confidence` is how sure you are that it is not needed, or for `retain` that it is.
`high` means you could name what would prove you wrong, and looked. `risk` is the damage
if you are wrong. `benefit` is the upkeep it saves. Never argue from lines or files deleted.

Do not judge a scientific result, or whether a numerical method is right. If removal
turns on that, the outcome is `investigate`.

The file is `{"reviewer": "...", "findings": [...]}`. Each finding has all of these fields:

| Field | What to write |
| --- | --- |
| `subject` | The lead's `id`. |
| `outcome` | One of the six above. |
| `purpose` | Why it was written. |
| `reason` | Why you chose the outcome. |
| `keep_case` | The best case for keeping it. |
| `consequence` | What breaks, and for whom, if you are wrong. |
| `recovery` | How it would be brought back. |
| `smallest_change` | The least that would do it. Empty for `retain` and `investigate`. |
| `origin` | Commits that show why it was written. |
| `answers` | `{caution: what you checked and found}`, one for each caution. |
| `confidence`, `risk`, `benefit` | `low`, `medium` or `high`. |
| `effects` | `[{"kind", "claim"}]`: `complexity`, `maintenance`, `dependency` or `test-runtime`, and what should be measurably better. |
| `checks` | What must still pass after the change. |
| `unknowns` | What you could not find out. Leave out the repositories in `not_searched`: the check already counts them. |

Say what you believe, even when the check will hold it. It turns every removal into a
question while a repository is unsearched or a public name has not warned first. If a
warning would help nobody, because the name always fails or only tests could use it, say
so in the answer to `public-name`. A person can then choose the removal.

You need not assess every lead. The report lists the ones you left.
