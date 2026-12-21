"""board/_theme.py — the shared look of the one-tap board family.

Every organ publishes the same kind of page: a phone-first, self-contained
list of rows, each carrying a 📋 copy-for-assistant payload.

This module is the one place that answers "what does a board look like". It
is **presentation only**: no state, no collection, no policy. Renderers
import it and ask for the stylesheet, the hero and the small components; they
keep owning what goes in the rows.

The design in one line: *the page wears its organ's logo*. Every board opens
with a dark hero that redraws the logo it sits under: the organ's own mark in
line art, the wordmark (white `PyAuto`, the organ name in its accent), the
hairline-and-dot rule, and the letterspaced tagline. Below the hero the organ
keeps speaking: the accent runs on through the page's *type* rather than
stopping at the masthead. Body copy stays plain, because these are lists
people scan on a phone before breakfast, not dashboards to admire.

The mark is **drawn, not borrowed**: `MARKS` holds each logo's glyph as inline
SVG line art traced off the file. It inherits the accent, stays sharp at any
size, and costs ~1KB in the one page that uses it, where the 80-150KB
`logo.png` would be most of the page.

The accent is the page's **type colour**, not merely its link colour: the
things that give a page its shape — section headings, disclosure summaries,
code spans, the emphasised head of a row — are all set in the organ's hue, so
a board reads as its organ from top to bottom instead of as grey GitHub
chrome under a coloured masthead. Only the running prose stays near-black.

Colour does two jobs at once, and the decorative one never overwrites the
semantic one:

* the **accent** is organ identity — links, headings, summaries, code, the
  section rules, the stats and the hero;
* **pills** are the task facets (target, difficulty, autonomy, priority), so
  a backlog can be scanned by colour instead of read word by word;
* **ok / warn / bad** stay reserved for the verdict semantics they carry on
  the Heart-style boards.

That reservation is literal in the stylesheet: the accent rule is
`b:not([class])`, so an element carrying a semantic class — `ok`, `warn`,
`bad`, `muted`, a pill tone — keeps the colour that class means, and only
unclassed emphasis takes the organ's hue.

`ORGANS` is the palette table, keyed by the same board names as
`config/policy.yaml` `board: boards:` — that mapping is the declared config
surface an adopting fork replaces, so no repo is named here. Every palette
but the umbrella's is sampled from the actual logo files: the mark, the glyph colour
and the wordmark's own tagline, straight off `logo.png` in each organ's repo.
The
umbrella board has no logo, so its accent and tagline are designed to sit in
the family instead. Every accent is checked for >= 4.5:1 contrast against
its own background (light on `#fff`, dark on `#0d1117`).
"""

# ---------------------------------------------------------------- palette ---
# ink_light / ink_dark: the accent as *text*, per colour scheme.
# glow:  the logo's own glyph colour — used only on the dark hero, where it
#        needs to sing rather than pass a contrast check against white.
# glow2: the far end of the wordmark's gradient, for the two logos that set
#        their organ name in one (Brain runs blue → violet, Memory violet →
#        purple). Omitted where the logo's wordmark is a flat colour.
# hero:  (lift, base) — the hero's radial gradient, echoing each logo's
#        vignette: a tinted lift behind the wordmark falling to near-black.
ORGANS = {
    "broca": {
        "function": "Assistants",
        "organ": "Broca", "tagline": "Evaluate. Maintain. Improve.",
        "ink_light": "#8b3e68", "ink_dark": "#f4a5ce", "glow": "#f4a5ce",
        "hero": ("#351329", "#09030a"),
    },
    "brain": {
        "function": "Orchestration",
        "organ": "Brain",
        "tagline": "Reason. Plan. Decide.",
        "ink_light": "#2159c9", "ink_dark": "#6f9dff", "glow": "#4d8bff",
        "glow2": "#a855f7",
        "hero": ("#16234f", "#000312"),
    },
    "mind": {
        "function": "Planning",
        "organ": "Mind",
        "tagline": "Intent. Priority. Flow.",
        "ink_light": "#0a7d72", "ink_dark": "#2ee6cf", "glow": "#00d1ba",
        "hero": ("#07302b", "#000000"),
    },
    "cortex": {
        "function": "Science",
        "organ": "Cortex",
        "tagline": "Question. Run. Rule.",
        "ink_light": "#a5177d", "ink_dark": "#ff7ad9", "glow": "#ff4fc3",
        "hero": ("#340a2a", "#000000"),
    },
    "memory": {
        "function": "Knowledge",
        "organ": "Memory",
        "tagline": "Remember. Learn. Evolve.",
        "ink_light": "#6b34d6", "ink_dark": "#b37eff", "glow": "#b37eff",
        "glow2": "#8b5cf6",
        "hero": ("#221345", "#000000"),
    },
    # Eyes — the organ has no logo file yet, so, like the umbrella, its
    # accent is designed to sit in the family: an iris gold, kept well clear
    # of the Hands orange beside it in the footer. #7d6300 reads at 5.7:1 on
    # #fff and #f5c518 at 11.6:1 on #0d1117. The tagline is the one the
    # organ's own dashboard already wears.
    "eyes": {
        "function": "Visualization",
        "organ": "Eyes",
        "tagline": "See. Compare. Improve.",
        "ink_light": "#7d6300", "ink_dark": "#f5c518", "glow": "#ffc933",
        "hero": ("#2e2503", "#000000"),
    },
    "ears": {
        "function": "Community",
        "organ": "Ears",
        "tagline": "Listen. Understand. Follow through.",
        "ink_light": "#96520b", "ink_dark": "#ffc078", "glow": "#ffc078",
        "hero": ("#36200d", "#080503"),
    },
    "heart": {
        "function": "Tests",
        "organ": "Heart",
        "tagline": "Check. Validate. Protect.",
        "ink_light": "#b50f1a", "ink_dark": "#ff6b73", "glow": "#ff1c28",
        "hero": ("#37080d", "#000000"),
    },
    "hands": {
        "function": "Releases",
        "organ": "Hands",
        "tagline": "Build. Execute. Deliver.",
        "ink_light": "#9a5400", "ink_dark": "#ffa733", "glow": "#ff9201",
        "hero": ("#372100", "#000000"),
    },
    # Pulse — no logo file yet, so, like Eyes, the accent is designed to sit
    # in the family: a monitor-trace emerald in the one hue gap left between
    # the Gut lime and the Mind teal. #0b7a4b reads at 5.4:1 on #fff and
    # #34d399 at 9.8:1 on #0d1117. The tagline is the one the organ's own
    # dashboard wears.
    "pulse": {
        "function": "Profiling",
        "organ": "Pulse",
        "tagline": "Measure. Trace. Compare.",
        "ink_light": "#0b7a4b", "ink_dark": "#34d399", "glow": "#2ee88f",
        "hero": ("#062b1c", "#000000"),
    },
    # Nerves — sampled off PyAutoNerves/logo.png: the electric-violet neuron
    # (#7523fe, the logo's dominant bright colour) over the deep-purple
    # vignette (#1d0c30). The glyph colour itself reads at 6.1:1 on white but
    # only 3.1:1 on #0d1117, so each scheme gets its own ink off the same hue:
    # #6420e0 (7.4:1 on #fff) and #a27aff (6.1:1 on #0d1117). Bluer than the
    # Memory violet, as the two logos are.
    "insight": {
        "function": "Inference",
        "organ": "Insight",
        "tagline": "Infer. Inspect. Understand.",
        "ink_light": "#995500", "ink_dark": "#ffc163", "glow": "#ffb347",
        "hero": ("#392600", "#000000"),
    },
    "dna": {
        "function": "Environments",
        "organ": "DNA",
        "tagline": "Specify. Compare. Evolve.",
        "ink_light": "#087b88", "ink_dark": "#67e8f9", "glow": "#22d3ee",
        "hero": ("#08343c", "#00060a"),
    },
    "nerves": {
        "function": "Configuration",
        "organ": "Nerves",
        "tagline": "Signal. Connect. Understand.",
        "ink_light": "#6420e0", "ink_dark": "#a27aff", "glow": "#7523fe",
        "hero": ("#1d0c30", "#000000"),
    },
    # Gut — sampled off PyAutoGut/logo.png: the lime glyph (#8ad414, the
    # logo's dominant bright colour) over the dark-olive vignette (#1f3006).
    # Lime is far too light to read on white (1.8:1), so the light-scheme ink
    # is the same hue taken down to #3f7a00 (5.3:1 on #fff); the dark-scheme
    # ink #8fe01a reads at 11.6:1 on #0d1117.
    "gut": {
        "function": "Cleanup",
        "organ": "Gut",
        "tagline": "Delete. Clean. Keep healthy.",
        "ink_light": "#3f7a00", "ink_dark": "#8fe01a", "glow": "#8ad414",
        "hero": ("#1f3006", "#000000"),
    },
    # The umbrella is the one board with no logo to sample: the accent and
    # the tagline are designed to sit in the family rather than read off a
    # file. Replace both from the logo if that repo ever grows one.
    "organism": {
        "function": "Overview",
        "organ": "Scientist",
        "tagline": "Describe. Build. Release.",
        "ink_light": "#0b6fa4", "ink_dark": "#5ec7f5", "glow": "#38bdf8",
        "hero": ("#092e43", "#00070d"),
    },
}


# ----------------------------------------------------------------- marks ---
# Each organ's logo glyph, traced off `logo.png` as line art on a 48x48 grid:
# a ring (closed, or left open where the logo opens it), the glyph inside it,
# and the small filled nodes the family's drawing style uses. Stroke colour
# is inherited, so one mark serves the hero, light mode and dark mode alike.
#
# Why drawn rather than embedded: the boards are self-contained single files
# read on phones over mobile data. The logos are 80-150KB of PNG each; these
# are ~1KB of path data, stay sharp on any screen, and take the accent.
# Keep them that way — a mark is a logo's glyph in line art, not a rendering.
MARKS = {
    "broca": (
        '<path stroke="currentColor" d="M13 8h22a8 8 0 0 1 8 8v13a8 8 0 0 1-8 8H23l-10 7v-7a8 8 0 0 1-8-8V16a8 8 0 0 1 8-8Z"/>'
        '<path d="M12 24h5l3-8 6 16 4-10 3 2h4"/>'
    ),
    # Brain — a circuit brain: two lobed hemispheres either side of a spine,
    # each branching into elbowed, node-tipped traces, inside a ring.
    "brain": (
        '<circle cx="24" cy="24" r="20.4"/>'
        '<path d="M24,12.6 C22.2,10.6 19.2,10.2 17.4,11.6 '
        'C16.2,12.5 15.6,13.9 15.7,15.3 '
        'C13.6,15.6 12.0,17.2 11.8,19.2 '
        'C11.6,20.6 12.1,21.9 13.0,22.9 '
        'C11.7,24.0 11.2,25.8 11.8,27.4 '
        'C12.4,29.0 13.9,30.0 15.5,30.1 '
        'C15.7,32.1 17.2,33.8 19.2,34.2 '
        'C20.9,34.6 22.7,34.0 24.0,32.8"/>'
        '<path d="M24,12.6 C25.8,10.6 28.8,10.2 30.6,11.6 '
        'C31.8,12.5 32.4,13.9 32.3,15.3 '
        'C34.4,15.6 36.0,17.2 36.2,19.2 '
        'C36.4,20.6 35.9,21.9 35.0,22.9 '
        'C36.3,24.0 36.8,25.8 36.2,27.4 '
        'C35.6,29.0 34.1,30.0 32.5,30.1 '
        'C32.3,32.1 30.8,33.8 28.8,34.2 '
        'C27.1,34.6 25.3,34.0 24.0,32.8"/>'
        '<path d="M24,12.6 L24,32.8"/>'
        '<path d="M24,16.6 L20.2,16.6 L20.2,13.4 '
        'M24,21.8 L16.6,21.8 L16.6,18.4 '
        'M24,26.4 L18.0,26.4 L18.0,29.6 '
        'M24,30.4 L21.2,30.4 L21.2,32.8 '
        'M24,16.6 L27.8,16.6 L27.8,13.4 '
        'M24,21.8 L31.4,21.8 L31.4,18.4 '
        'M24,26.4 L30.0,26.4 L30.0,29.6 '
        'M24,30.4 L26.8,30.4 L26.8,32.8"/>'
        '<g fill="currentColor" stroke="none">'
        '<circle cx="24" cy="11.6" r="1.4"/>'
        '<circle cx="20.2" cy="13.4" r="1.3"/>'
        '<circle cx="16.6" cy="18.4" r="1.3"/>'
        '<circle cx="18.0" cy="29.6" r="1.3"/>'
        '<circle cx="21.2" cy="32.8" r="1.2"/>'
        '<circle cx="27.8" cy="13.4" r="1.3"/>'
        '<circle cx="31.4" cy="18.4" r="1.3"/>'
        '<circle cx="30.0" cy="29.6" r="1.3"/>'
        '<circle cx="26.8" cy="32.8" r="1.2"/>'
        '<circle cx="24" cy="33.8" r="1.4"/></g>'
    ),
    # Mind — a left-facing head profile, a check inside the skull, three
    # node-tipped signal lines leaving the back of the head, inside a ring.
    "mind": (
        '<circle cx="24" cy="24" r="20.4"/>'
        '<path d="M20.2,37.6 L20.2,33.6 '
        'C20.2,32.4 19.4,31.6 18.4,30.8 '
        'C16.8,29.6 15.8,28.2 15.6,26.6 '
        'C15.5,25.6 14.9,25.2 13.9,24.9 '
        'C12.6,24.5 12.3,23.7 13.0,22.7 '
        'C13.8,21.6 14.5,20.6 14.6,19.4 '
        'C15.0,15.4 18.2,12.2 22.4,11.8 '
        'C27.2,11.3 31.6,14.6 32.3,19.2 '
        'C32.8,22.4 31.6,25.0 30.6,27.0 '
        'C29.9,28.4 29.6,29.6 29.6,31.2 '
        'L29.6,37.6"/>'
        '<circle cx="24.6" cy="19.6" r="4.4"/>'
        '<path d="M22.5,19.7 L24.0,21.3 L26.8,18.1"/>'
        '<path d="M34.2,16.5 L38.8,16.5 M35.2,21.0 L39.4,21.0 '
        'M33.6,25.5 L37.2,25.5"/>'
        '<g fill="currentColor" stroke="none">'
        '<circle cx="40.1" cy="16.5" r="1.4"/>'
        '<circle cx="40.7" cy="21.0" r="1.4"/>'
        '<circle cx="38.5" cy="25.5" r="1.4"/></g>'
    ),
    # Cortex — the folded sheet where the organism learns: three cortical
    # folds across a ring, and the witness node the fold ends on (a phase is
    # a question that names, in advance, the thing that will settle it).
    "cortex": (
        '<circle cx="24" cy="24" r="20.4"/>'
        '<path d="M11.8,18.6 C14.4,14.8 17.8,14.4 20.1,17.1 '
        'C22.4,19.8 25.8,20.2 28.5,17.9 '
        'C31.2,15.6 34.4,16.2 36.1,19.1"/>'
        '<path d="M11.6,24.6 C14.2,20.8 17.6,20.4 19.9,23.1 '
        'C22.2,25.8 25.6,26.2 28.3,23.9 '
        'C31.0,21.6 34.2,22.2 35.9,25.1"/>'
        '<path d="M12.8,30.6 C15.3,27.2 18.4,26.8 20.5,29.4 '
        'C22.6,32.0 25.7,32.4 28.2,30.2"/>'
        '<circle cx="32.6" cy="33.0" r="3.8"/>'
        '<g fill="currentColor" stroke="none">'
        '<circle cx="32.6" cy="33.0" r="1.5"/>'
        '<circle cx="11.7" cy="18.6" r="1.2"/>'
        '<circle cx="11.5" cy="24.6" r="1.2"/></g>'
    ),
    # Memory — an open book with a node-tree growing out of its spine and a
    # scatter of stars, under an arc open at the bottom.
    "memory": (
        '<path d="M10.6,37.6 A20.4,20.4 0 1 1 37.4,37.6"/>'
        '<path d="M24.0,28.2 C20.7,25.5 15.6,24.4 9.6,24.9 '
        'L9.6,37.8 C15.6,37.3 20.7,38.4 24.0,41.1 '
        'C27.3,38.4 32.4,37.3 38.4,37.8 '
        'L38.4,24.9 C32.4,24.4 27.3,25.5 24.0,28.2 Z"/>'
        '<path d="M24.0,28.2 L24.0,41.1"/>'
        '<path d="M13.0,28.6 C15.6,28.7 17.9,29.2 19.8,30.1 '
        'M13.0,30.7 C15.6,30.8 17.9,31.3 19.8,32.2 '
        'M13.0,32.8 C15.6,32.9 17.9,33.4 19.8,34.3 '
        'M35.0,28.6 C32.4,28.7 30.1,29.2 28.2,30.1 '
        'M35.0,30.7 C32.4,30.8 30.1,31.3 28.2,32.2 '
        'M35.0,32.8 C32.4,32.9 30.1,33.4 28.2,34.3"/>'
        '<path d="M24.0,28.0 L24.0,12.6 M24.0,19.0 L19.6,16.2 '
        'M24.0,23.6 L17.6,20.2 M24.0,19.0 L28.4,16.2 '
        'M24.0,23.6 L30.4,20.2"/>'
        '<g fill="currentColor" stroke="none">'
        '<circle cx="24" cy="11.4" r="1.5"/>'
        '<circle cx="19.2" cy="16.0" r="1.3"/>'
        '<circle cx="17.2" cy="20.0" r="1.3"/>'
        '<circle cx="28.8" cy="16.0" r="1.3"/>'
        '<circle cx="30.8" cy="20.0" r="1.3"/></g>'
        '<path d="M12.6,14.6 Q12.6,17.0 10.2,17.0 Q12.6,17.0 12.6,19.4 '
        'Q12.6,17.0 15.0,17.0 Q12.6,17.0 12.6,14.6 Z"/>'
        '<path d="M35.4,13.0 Q35.4,15.2 33.2,15.2 Q35.4,15.2 35.4,17.4 '
        'Q35.4,15.2 37.6,15.2 Q35.4,15.2 35.4,13.0 Z"/>'
        '<path d="M15.8,21.8 Q15.8,23.4 14.2,23.4 Q15.8,23.4 15.8,25.0 '
        'Q15.8,23.4 17.4,23.4 Q15.8,23.4 15.8,21.8 Z"/>'
    ),
    # Eyes — an open eye: the almond lid, the iris ring and its pupil, and
    # three node-tipped lashes, inside a closed ring (no logo file yet).
    "eyes": (
        '<circle cx="24" cy="24" r="20.4"/>'
        '<path d="M9.6,25.2 C14.2,17.6 19.0,14.8 24,14.8 '
        'C29.0,14.8 33.8,17.6 38.4,25.2 '
        'C33.8,32.8 29.0,35.6 24,35.6 '
        'C19.0,35.6 14.2,32.8 9.6,25.2 Z"/>'
        '<circle cx="24" cy="25.2" r="6.4"/>'
        '<path d="M24,14.8 L24,9.8 M17.2,16.4 L15.2,12.2 '
        'M30.8,16.4 L32.8,12.2"/>'
        '<g fill="currentColor" stroke="none">'
        '<circle cx="24" cy="25.2" r="2.8"/>'
        '<circle cx="24" cy="8.6" r="1.3"/>'
        '<circle cx="14.7" cy="11.1" r="1.3"/>'
        '<circle cx="33.3" cy="11.1" r="1.3"/></g>'
    ),
    # Heart — a heart outline crossed by an ECG trace, with the check badge
    # sitting in the ring's lower-right gap.
    "ears": (
        '<path stroke="currentColor" d="M15 22c-5-18 23-23 24-4 '
        '0 9-10 10-11 19-1 8-12 8-13 0m6-17c-1-9 11-10 12-2 '
        '0 5-8 6-8 12"/>'
    ),
    "heart": (
        '<path d="M30.4,43.4 A20.4,20.4 0 1 1 43.2,31.0"/>'
        '<path d="M24.0,34.5 L15.3,25.8 '
        'A5.8,5.8 0 0 1 15.3,17.7 '
        'A5.8,5.8 0 0 1 23.4,17.7 L24.0,18.3 L24.6,17.7 '
        'A5.8,5.8 0 0 1 32.7,17.7 '
        'A5.8,5.8 0 0 1 32.7,25.8 Z"/>'
        '<path d="M12.6,23.2 L16.6,23.2 L18.2,19.0 L20.8,27.6 '
        'L22.8,21.4 L24.4,24.6 L34.6,24.6"/>'
        '<circle cx="34.6" cy="34.4" r="6.6"/>'
        '<path d="M31.6,34.4 L33.9,36.8 L37.9,32.0"/>'
    ),
    # Hands — an open palm offering a gear, speed lines behind the cuff,
    # inside a ring left open at the lower-left where the lines enter.
    "hands": (
        '<path d="M12.2,38.8 A20.4,20.4 0 1 1 20.0,43.4"/>'
        '<path d="M27.0,12.8 L27.7,11.2 L29.4,11.7 L29.3,13.4 L30.1,14.1 '
        'L31.7,13.5 L32.6,15.0 L31.3,16.1 L31.4,17.2 L33.0,17.9 L32.5,19.6 '
        'L30.8,19.5 L30.1,20.3 L30.7,21.9 L29.2,22.8 L28.1,21.5 L27.0,21.6 '
        'L26.3,23.2 L24.6,22.7 L24.7,21.0 L23.9,20.3 L22.3,20.9 L21.4,19.4 '
        'L22.7,18.3 L22.6,17.2 L21.0,16.5 L21.5,14.8 L23.2,14.9 L23.9,14.1 '
        'L23.3,12.5 L24.8,11.6 L25.9,12.9 Z"/>'
        '<circle cx="27.0" cy="17.2" r="2.5"/>'
        '<path d="M16.2,30.4 C18.6,35.0 23.8,37.8 29.4,37.0 '
        'C33.2,36.4 36.6,34.4 38.8,31.4 '
        'C39.7,30.2 39.1,28.7 37.7,28.5 '
        'C36.7,28.4 35.9,28.9 35.2,29.5 L32.2,31.9 '
        'C29.2,34.0 25.0,34.0 21.6,32.0 Z"/>'
        '<path d="M16.2,30.4 L11.2,33.0 L14.2,38.4 L19.4,35.6"/>'
        '<circle cx="14.6" cy="34.6" r="1" fill="currentColor" stroke="none"/>'
        '<path d="M3.8,26.2 L11.6,26.2 M2.2,30.4 L8.6,30.4 '
        'M5.0,34.6 L9.4,34.6"/>'
    ),
    # Pulse — a stopwatch: a closed ring with its crown on top, crossed by a
    # monitor trace (flat, one sharp beat, flat) with a node on the peak
    # (no logo file yet).
    "pulse": (
        '<circle cx="24" cy="25.6" r="18.8"/>'
        '<path d="M21.2,4.2 L26.8,4.2 M24,4.2 L24,6.8"/>'
        '<path d="M8.4,27.2 L17.0,27.2 L19.6,22.4 L22.6,35.0 '
        'L26.4,14.8 L29.4,27.2 L39.6,27.2"/>'
        '<g fill="currentColor" stroke="none">'
        '<circle cx="26.4" cy="14.8" r="1.5"/>'
        '<circle cx="24" cy="4.2" r="1.3"/></g>'
    ),
    # Nerves — a neuron: branching dendrites round a nucleated soma, a
    # myelinated axon running right into node-tipped terminals, and the
    # signal arcs either side of it, inside a closed ring, as on the logo.
    "insight": (
        '<circle cx="24" cy="20" r="13"/>'
        '<path d="M18,32 L18,38 L30,38 L30,32 M20,43 L28,43 M24,7 L24,20 L31,24"/>'
    ),
    "dna": (
        '<path stroke="currentColor" d="M15,5 C15,19 33,29 33,43 M33,5 C33,19 15,29 15,43"/>'
        '<path d="M15.5,8 L32.5,8 M18,15 L30,15 M21,21 L27,21 '
        'M21,27 L27,27 M18,33 L30,33 M15.5,40 L32.5,40"/>'
    ),
    "nerves": (
        '<circle cx="24" cy="24" r="20.4"/>'
        '<circle cx="16" cy="23" r="3.4"/>'
        '<circle cx="16" cy="23" r="1.3" fill="currentColor" stroke="none"/>'
        '<path d="M13.4,20.8 L10.2,17 L8.4,13.2 M10.2,17 L7,16.4 '
        'M15,19.7 L14.2,14.4 L12.6,11 M14.2,14.4 L16.6,11.2 '
        'M12.7,24 L8.4,24.6 L6.2,22.4 M8.4,24.6 L6.4,27.4 '
        'M13.8,25.8 L11.2,30.4 L11.6,34.2 M11.2,30.4 L8.4,31.8 '
        'M16.8,26.3 L17.8,31 L16,35"/>'
        '<path d="M19.4,23 L21,23 M24.4,23 L25.2,23 M28.6,23 L29.4,23 '
        'M32.8,23 L34.8,23 L37.8,19.6 M34.8,23 L38.4,23 '
        'M34.8,23 L37.8,26.4"/>'
        '<rect x="21" y="21.6" width="3.4" height="2.8" rx="1"/>'
        '<rect x="25.2" y="21.6" width="3.4" height="2.8" rx="1"/>'
        '<rect x="29.4" y="21.6" width="3.4" height="2.8" rx="1"/>'
        '<g fill="currentColor" stroke="none">'
        '<circle cx="38.2" cy="19.2" r="1"/><circle cx="38.9" cy="23" r="1"/>'
        '<circle cx="38.2" cy="26.8" r="1"/></g>'
        '<path d="M30.4,13.6 A10,10 0 0 1 35.4,17.2 '
        'M32.4,10.8 A13,13 0 0 1 38.4,15.2 '
        'M30.4,32.4 A10,10 0 0 0 35.4,28.8 '
        'M32.4,35.2 A13,13 0 0 0 38.4,30.8"/>'
    ),
    # Gut — a lidded bin with ribs, speed lines entering from the left and
    # the void badge (a ringed cross) over its lower-right corner, inside a
    # closed ring, as on the logo.
    "gut": (
        '<circle cx="24" cy="24" r="20.4"/>'
        '<path d="M14.6,17.4 L33.0,17.4 L33.0,15.2 Q33.0,14.2 32.0,14.2 '
        'L15.6,14.2 Q14.6,14.2 14.6,15.2 Z"/>'
        '<path d="M20.6,14.2 L20.6,12.2 Q20.6,11.4 21.4,11.4 L26.2,11.4 '
        'Q27.0,11.4 27.0,12.2 L27.0,14.2"/>'
        '<path d="M16.2,17.4 L17.8,34.4 Q17.95,35.8 19.3,35.8 L26.0,35.8 '
        'M31.4,17.4 L30.8,25.0"/>'
        '<path d="M20.6,20.6 L21.2,32.6 M23.8,20.6 L23.8,32.6 '
        'M27.0,20.6 L26.7,27.6"/>'
        '<path d="M8.4,21.4 L13.4,21.4 M7.4,25.0 L13.8,25.0 '
        'M9.2,28.6 L14.2,28.6"/>'
        '<circle cx="31.6" cy="32.2" r="5.4"/>'
        '<path d="M29.7,30.3 L33.5,34.1 M33.5,30.3 L29.7,34.1"/>'
    ),
    # Umbrella — no logo to sample, so the family language (ring, line-art,
    # node dots) applied to the double helix the board already carried.
    "organism": (
        '<circle cx="24" cy="24" r="20.4"/>'
        '<path d="M17.0,9.8 C17.0,15.9 31.0,18.3 31.0,24.0 '
        'C31.0,29.7 17.0,32.1 17.0,38.2"/>'
        '<path d="M31.0,9.8 C31.0,15.9 17.0,18.3 17.0,24.0 '
        'C17.0,29.7 31.0,32.1 31.0,38.2"/>'
        '<path d="M18.6,13.6 L29.4,13.6 M16.9,18.4 L31.1,18.4 '
        'M16.9,29.6 L31.1,29.6 M18.6,34.4 L29.4,34.4"/>'
        '<g fill="currentColor" stroke="none">'
        '<circle cx="17" cy="9.8" r="1.4"/><circle cx="31" cy="9.8" r="1.4"/>'
        '<circle cx="17" cy="38.2" r="1.4"/><circle cx="31" cy="38.2" r="1.4"/>'
        '</g>'
    ),
}

import html as _html
import re as _re
from pathlib import Path as _Path

WORD = "PyAuto"  # the half of every wordmark that stays white


def _esc(value):
    return _html.escape(str(value), quote=True)


def attr(value: str) -> str:
    """Escape a string for a double-quoted HTML attribute."""
    return (str(value).replace("&", "&amp;").replace('"', "&quot;")
            .replace("<", "&lt;").replace(">", "&gt;"))


def md_cell(value: str) -> str:
    """Escape a string for a markdown table cell (the twin page's tables)."""
    return str(value).replace("|", "\\|")


def pages_url(home: str) -> str:
    """The GitHub Pages site URL for a repo home, `''` when underivable."""
    m = _re.match(r"https://github\.com/([^/]+)/([^/]+)$", home)
    return f"https://{m.group(1).lower()}.github.io/{m.group(2)}/" if m else ""


def organ(key):
    """The palette entry for a board, or the umbrella's when `key` is
    unknown — an adopting fork gets a styled page rather than a crash."""
    return ORGANS.get(key, ORGANS["organism"])


def mark(key):
    """The organ's logo glyph as an inline SVG, drawn in the current colour.

    Unknown keys fall back with `organ()`, so an adopting fork's board wears
    the umbrella's mark rather than rendering an empty ring.
    """
    art = MARKS.get(key) or MARKS["organism"]
    return ('<svg class="mark" viewBox="0 0 48 48" fill="none" '
            'stroke="currentColor" stroke-width="1.3" stroke-linecap="round" '
            f'stroke-linejoin="round" aria-hidden="true">{art}</svg>')


# -------------------------------------------------------------------- css ---
# One stylesheet, two colour schemes, one substituted accent. Kept in the
# same dense hand-wrapped style as the renderers that inline it: this ships
# inside every page, and these pages are opened on phones over mobile data.
_CSS = """\
:root{color-scheme:light dark;--bg:#fff;--fg:#1f2328;--muted:#59636e;
 --board-max:77.5rem;--board-gutter:1rem;--board-measure:65ch;
 --line:#d8dee4;--btn:#f6f8fa;--ok:#1a7f37;--warn:#9a6700;--bad:#d1242f;
 --accent:%(ink_light)s;--tint:%(ink_light)s14;--edge:%(ink_light)s3d;
 /* the ink that READS on a solid --accent fill: the accent is a dark ink on
    the light scheme, so white sits on it; on the dark scheme the accent is
    the bright end of the pair and the page's own ground is what reads. */
 --accent-ink:#fff;
 --hero-lift:%(hero_lift)s;--hero-base:%(hero_base)s;--glow:%(glow)s;
 --glow2:%(glow2)s}
@media(prefers-color-scheme:dark){:root{--bg:#0d1117;--fg:#f0f6fc;
 --muted:#9198a1;--line:#2c333c;--btn:#151b23;--ok:#3fb950;--warn:#d29922;
 --bad:#f85149;--accent:%(ink_dark)s;--tint:%(ink_dark)s1f;
 --edge:%(ink_dark)s47;--accent-ink:#0d1117}}
*{box-sizing:border-box}
/* Wrapping is the page DEFAULT, not a per-component opt-in. These boards are
   read on phones, and every one of them prints run URLs, dotted test ids and
   long file paths — a single unbreakable token in any element a renderer adds
   itself (a reasons list, a footer, a details block) spills past the right
   edge and gives the WHOLE page a horizontal scroll. `overflow-wrap` is
   inherited, so setting it here covers markup this module has never seen.
   The three max-width/overflow rules do the same job for the things that
   cannot be wrapped: an image, a table, a code block. */
body{margin:0 auto;max-width:var(--board-max);padding:0 var(--board-gutter) 4rem;background:var(--bg);
 color:var(--fg);font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",
 Helvetica,Arial,sans-serif;-webkit-text-size-adjust:100%%;
 overflow-wrap:anywhere}
/* The outer maximum includes gutters (border-box); it never sets a minimum
   viewport width. Data uses the available space, prose has its own measure.
   Match the existing inset-hero breakpoint rather than adding another step.
   See docs/board-sizing.md for consumer responsibilities and adoption. */
@media(min-width:46rem){:root{--board-gutter:1.5rem}}
:where(p,.board-prose){max-width:var(--board-measure)}
/* Masthead text and status panels occupy their full component width. */
.hero p,.verdict{max-width:none}
img,svg,table{max-width:100%%}
pre{overflow-x:auto}
a{color:var(--accent);text-decoration:none}
a:hover{text-decoration:underline}
/* The accent is the page's *type* colour, not just its link colour: the
   things that give a page its shape — headings, disclosure summaries, code
   spans, the emphasised head of a row — are all set in the organ's hue, so
   the page reads as its organ instead of as grey GitHub chrome. Semantics
   are untouched: anything carrying a class (ok/warn/bad, the pills, muted)
   keeps the colour that class means. */
b:not([class]),strong:not([class]){color:var(--accent)}
.muted{color:var(--muted)}
.ok{color:var(--ok)}.warn{color:var(--warn)}.bad{color:var(--bad)}
/* A bare list is page text, not a quotation. The UA's 40px indent steps it in
   from every other block on the page — measured on the Heart board, the
   evidence-gap bullets started at x=56 against a 16px body margin, which
   reads as a stray inset column on a phone. The lists that are layout rather
   than prose (.stats, .boards, ul.det) set their own padding and win on
   specificity. */
ul,ol{padding-left:1.15rem}
code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:.92em;
 color:var(--accent);background:var(--tint);border:1px solid var(--edge);
 padding:.05em .35em;border-radius:5px}
/* --- hero: the logo, rendered as type ---------------------------------- */
.hero{margin:0 calc(-1 * var(--board-gutter)) 1.4rem;padding:2.1rem 1.4rem 1.7rem;position:relative;
 overflow:hidden;text-align:center;color:#fff;background:var(--hero-base);
 background-image:radial-gradient(78%% 104%% at 50%% 14%%,
  var(--hero-lift) 0%%,var(--hero-base) 72%%)}
@media(min-width:46rem){.hero{margin:1rem 0 1.6rem;border-radius:16px}}
.hero::after{content:"";position:absolute;left:12%%;right:12%%;bottom:0;
 height:2px;background:linear-gradient(90deg,transparent,var(--glow),
 transparent);opacity:.75}
/* The mark carries its own ring, so the frame is light and glow only —
   the logos set their glyph on black with a halo, not in a chip. */
.orb{display:block;width:5.6rem;height:5.6rem;margin:0 auto .75rem;
 color:var(--glow);filter:drop-shadow(0 0 9px %(glow)s7a)}
.orb svg{display:block;width:100%%;height:100%%}
.hero h1{margin:0;font-size:1.85rem;line-height:1.1;font-weight:700;
 letter-spacing:-.022em;color:#fff}
/* Two wordmarks run their organ name as a gradient; for the rest --glow2
   repeats --glow, so the same rule paints a flat colour. */
.hero h1 b{font-weight:700;color:var(--glow);
 background:linear-gradient(96deg,var(--glow),var(--glow2));
 -webkit-background-clip:text;background-clip:text}
@supports(-webkit-background-clip:text){
 .hero h1 b{-webkit-text-fill-color:transparent}}
.hero .kind{display:block;margin-top:.5rem;font-size:.66rem;font-weight:600;
 letter-spacing:.26em;text-transform:uppercase;color:#ffffffa6}
/* The hairline with a lit dot at its centre: every logo separates wordmark
   from tagline with one, and it is the detail that reads as "same mark". */
.hero .rule{position:relative;width:11.5rem;height:1px;margin:1rem auto .75rem;
 background:linear-gradient(90deg,transparent,var(--glow),transparent);
 opacity:.7}
.hero .rule::after{content:"";position:absolute;left:50%%;top:50%%;
 width:.4rem;height:.4rem;margin:-.2rem 0 0 -.2rem;border-radius:50%%;
 background:var(--glow);box-shadow:0 0 7px 1px var(--glow)}
.hero .tag{margin:0;font-size:.63rem;font-weight:600;
 letter-spacing:.3em;text-transform:uppercase;color:var(--glow);opacity:.9}
.lede{margin:0 0 .9rem}
/* Section links share a shape whether or not the owner has a useful count. */
.board-nav{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%%,10rem),1fr));
 gap:.75rem;margin:1.5rem 0;min-width:0}
@media(min-width:64rem){
 .board-nav[style]{grid-template-columns:repeat(var(--nav-columns),minmax(0,1fr))}}
.board-nav-card{display:flex;flex-direction:column;justify-content:center;gap:.25rem;
 min-width:0;min-height:5.5rem;padding:1rem;border:1px solid var(--line);
 border-top:3px solid var(--accent);border-radius:12px;background:var(--btn);
 color:var(--fg);text-decoration:none}
.board-nav-card:hover{background:var(--tint);text-decoration:none;border-color:var(--accent)}
.board-nav-card:focus-visible{outline:3px solid var(--accent);outline-offset:3px}
.board-nav-count{font-size:1.8rem;font-weight:700;line-height:1.15;color:var(--accent)}
.board-nav-label{font-weight:650}.board-nav-context{font-size:.8rem;color:var(--muted)}

/* Shared major-section disclosures; owner-provided summaries stay visible. */
details.board-section{margin:1rem 0;border:1px solid var(--line);border-radius:10px;padding:0}
.board-section>summary{display:flex;align-items:center;gap:.65rem;flex-wrap:wrap;padding:1rem;cursor:pointer;list-style:none;min-height:48px}
.board-section>summary::-webkit-details-marker{display:none}
.board-section>summary::before{content:"▸";color:var(--accent);flex:none}
.board-section[open]>summary::before{content:"▾"}
.board-section>summary>h2{display:inline;margin:0;padding:0;border:0;flex:1;min-width:0;font-size:1.15rem}
.board-section>summary>h2::after{display:none}
.board-section>summary:focus-visible{outline:3px solid var(--accent);outline-offset:3px}
.board-section-body{padding:0 1rem 1rem;min-width:0}
.section-badge{font-size:.8rem;border:1px solid currentColor;border-radius:999px;padding:.15rem .55rem;white-space:normal}
.section-status-red{color:#b42318}.section-status-yellow{color:#8a5700}.section-status-green{color:#18733c}
.section-status-stale,.section-status-unknown{color:var(--muted)}
@media(prefers-color-scheme:dark){.section-status-red{color:#ff9188}.section-status-yellow{color:#eac15c}.section-status-green{color:#7bd49c}}
@media print{.board-section-body{display:block!important}.board-section>summary{break-after:avoid}}

/* --- sections ---------------------------------------------------------- */
h2{font-size:1.1rem;margin:2.1rem 0 .3rem;padding:0 0 .35rem;font-weight:650;
 position:relative;color:var(--accent);border-bottom:2px solid var(--edge)}
/* The hero's lit rule, quieted and reused: the hairline under a section
   starts at full accent and fades into the edge tone. Purely the ::after,
   so a browser that skips it still gets the plain hairline. */
h2::after{content:"";position:absolute;left:0;bottom:-2px;width:44%%;height:2px;
 background:linear-gradient(90deg,var(--accent),var(--accent) 15%%,transparent)}
h2 a{color:inherit}
/* The heading is the accent; its parenthetical stays a quiet aside rather
   than competing at the same weight. */
h2 .muted{font-weight:400}
h3{font-size:.98rem;margin:1.3rem 0 .2rem;font-weight:650;color:var(--accent)}
/* --- rows -------------------------------------------------------------- */
.task{display:flex;gap:.6rem;align-items:flex-start;padding:.45rem .35rem;
 margin:0 -.35rem;border-bottom:1px solid var(--line);border-radius:7px}
.task:hover{background:var(--tint);box-shadow:inset 2px 0 0 var(--accent)}
.task p{margin:.25rem 0 0;flex:1;min-width:0}
button.copy{flex:0 0 auto;width:2.6rem;height:2.6rem;font-size:1.1rem;
 border:1px solid var(--edge);border-radius:9px;background:var(--tint);
 cursor:pointer;color:var(--accent);transition:border-color .12s,color .12s}
button.copy:hover{border-color:var(--accent);color:var(--accent)}
button.copy.ok{color:var(--ok);border-color:var(--ok);background:transparent}
button.copy.term{font-size:.95rem}
/* The owner supplies meaning and destinations; the family owns the controls. */
.orchestration-panel{border:1px solid var(--line);border-radius:16px;padding:1.5rem;
 margin:1.5rem 0;background:linear-gradient(120deg,var(--tint),var(--bg));min-width:0}
.orchestration-head{display:flex;flex-wrap:wrap;gap:1.25rem;justify-content:space-between;align-items:start}
.orchestration-panel h2{margin:0;border:0;padding:0;font-size:1.45rem}
.orchestration-panel h2:after{display:none}
h2.prompt-heading.prompt-heading{font-size:clamp(.875rem,3.2vw,1.45rem);font-weight:400;
line-height:1.35;white-space:nowrap;letter-spacing:normal;border:0;padding:0;margin:1rem 0}
h2.prompt-heading strong{font-weight:700}
h2.prompt-heading:after{display:none}
.orchestration-panel h2.prompt-heading{margin:0}
.orchestration-head p{margin:.5rem 0 1rem}
.orchestration-links{display:flex;flex-wrap:wrap;gap:.5rem;max-width:100%%}
.orchestration-links a{display:inline-block;padding:.5rem .75rem;border:1px solid var(--line);
 border-radius:8px;background:var(--bg);font-weight:600}
.orchestration-controls{display:flex;gap:1rem;align-items:end;flex-wrap:wrap;margin:.75rem 0}
.orchestration-direction{flex:1;min-width:min(100%%,15rem)}
.orchestration-panel label{display:block;font-weight:600;margin-bottom:.35rem}
.orchestration-panel textarea{display:block;width:100%%;max-width:100%%;resize:vertical;
 box-sizing:border-box;font:inherit;color:var(--fg);background:var(--bg);border:1px solid var(--line);
 border-radius:8px;padding:.75rem;white-space:pre-wrap}
.orchestration-panel [data-orchestration-prompt]{margin-top:.75rem;font-size:.9rem}
.orchestration-copy{font:inherit;font-weight:650;background:var(--accent);color:var(--bg);
 border:0;border-radius:8px;padding:.85rem 1rem;cursor:pointer;min-height:44px;max-width:100%%}
.orchestration-panel :focus-visible{outline:3px solid var(--accent);outline-offset:3px}
.orchestration-status{margin:.5rem 0 0;color:var(--muted)}
.orchestration-status:empty{display:none}
.orchestration-footer{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:.5rem 1rem;font-size:.8rem}
.orchestration-footer>[data-orchestration-preview]{grid-column:1/-1;grid-row:1;margin:0}
.orchestration-footer>[data-orchestration-preview]>summary{width:max-content;max-width:100%%}
.orchestration-freshness{grid-column:2;grid-row:1;align-self:start;display:flex;flex-wrap:wrap;gap:.35rem .75rem;align-items:baseline}
.orchestration-freshness details{margin:0;padding:0;border:0;background:none}
.orchestration-freshness summary{font:inherit;color:inherit;cursor:pointer}
.orchestration-freshness time{display:block;font-size:.75rem}
.orchestration-freshness[data-freshness="green"]{color:var(--ok)}
.orchestration-freshness[data-freshness="yellow"]{color:var(--warn)}
.orchestration-freshness[data-freshness="red"]{color:var(--bad)}
.orchestration-freshness[data-freshness="grey"]{color:var(--muted)}
.orchestration-freshness a{font:inherit}
@media(max-width:46rem){.orchestration-panel{padding:1rem}.orchestration-head{display:block}
 .orchestration-copy{width:100%%}.orchestration-links{margin-bottom:1rem}
 .orchestration-footer{display:block}.orchestration-freshness{margin-top:.5rem}}

/* A copy button with a WORDED face is a chip, not an icon. The rule above is
   a fixed 2.6rem square — right for a bare clipboard glyph, a trap for a
   label: the text wraps inside 42px into a one-word-per-line column and
   spills out of its own box (observed on the health board's "clear them all"
   line). Size to the label instead, and hold it on one line the way `.pill`
   does — a chip that will not fit is elided, never allowed to push the page
   sideways. `vertical-align:bottom` because `overflow:hidden` moves an
   inline-block's baseline to its bottom edge. */
button.copy.text{width:auto;height:auto;max-width:100%%;padding:.34rem .62rem;
 font-size:.85rem;font-weight:600;white-space:nowrap;overflow:hidden;
 text-overflow:ellipsis;vertical-align:bottom}
button.more{display:block;width:100%%;margin:.7rem 0;padding:.55rem;
 border:1px dashed var(--edge);border-radius:9px;background:transparent;
 color:var(--muted);cursor:pointer;font:inherit;font-size:.9em}
button.more:hover{color:var(--accent);border-style:solid}
details{margin:.5rem 0}
summary{cursor:pointer;font-weight:600;padding:.4rem 0;color:var(--accent)}
summary::marker{color:var(--accent)}
/* --- facet pills: the backlog, scannable by colour --------------------- */
.facets{color:var(--muted);font-size:.85em}
.tags{display:block;margin-top:.32rem;line-height:1.9}
/* A pill is a LABEL, and a label that will not fit is elided, never allowed
   to push the page sideways. `nowrap` is what makes a chip read as a chip, so
   it is also the one thing the page-wide wrap guard above cannot reach: an
   over-long value (a board handing a whole log sentence to a facet) used to
   run a chip a thousand pixels wide. The row's prose carries the meaning; the
   chip carries the word. `vertical-align:bottom` because `overflow:hidden`
   moves an inline-block's baseline to its bottom edge. */
.pill{display:inline-block;max-width:100%%;padding:.06em .5em;border-radius:999px;
 font-size:.74em;font-weight:650;letter-spacing:.015em;white-space:nowrap;
 overflow:hidden;text-overflow:ellipsis;
 vertical-align:bottom;border:1px solid var(--edge);background:var(--tint);
 color:var(--accent)}
.pill+.pill{margin-left:.28rem}
.pill.n{border-color:var(--line);background:var(--btn);color:var(--muted)}
.pill.w{border-color:transparent;background:var(--btn);color:var(--muted);
 font-size:.7em;letter-spacing:.09em;text-transform:uppercase}
.pill.w.y{color:var(--warn);border-color:var(--warn);background:transparent}
.pill.g{border-color:var(--ok);background:transparent;color:var(--ok)}
.pill.y{border-color:var(--warn);background:transparent;color:var(--warn)}
.pill.r{border-color:var(--bad);background:transparent;color:var(--bad)}
/* --- stat strip -------------------------------------------------------- */
.stats{display:flex;flex-wrap:wrap;gap:.4rem;margin:0 0 1rem;padding:0;
 list-style:none}
.stats li{flex:1 1 auto;min-width:5.2rem;padding:.5rem .6rem;text-align:center;
 border:1px solid var(--line);border-radius:10px;background:var(--btn)}
.stats b{display:block;font-size:1.15rem;line-height:1.2;color:var(--accent);
 font-variant-numeric:tabular-nums}
.stats span{font-size:.68rem;letter-spacing:.1em;text-transform:uppercase;
 color:var(--accent);opacity:.75}
/* --- verdict banner ---------------------------------------------------- */
.verdict{margin:0 0 1rem;padding:.7rem .85rem;border-radius:10px;
 border:1px solid var(--line);border-left:4px solid var(--muted);
 background:var(--btn)}
.verdict.ok{border-left-color:var(--ok)}
.verdict.warn{border-left-color:var(--warn)}
.verdict.bad{border-left-color:var(--bad)}
.verdict b{display:block;font-size:1.02rem}
.verdict.ok b{color:var(--ok)}
.verdict.warn b{color:var(--warn)}
.verdict.bad b{color:var(--bad)}
/* --- tables ------------------------------------------------------------ */
table.recent{width:100%%;border-collapse:collapse;font-size:.95em}
table.recent td{border-bottom:1px solid var(--line);
 padding:.45rem .4rem .45rem 0;vertical-align:top}
table.recent tr:hover td{background:var(--tint)}
table.recent td.when{white-space:nowrap;color:var(--muted);
 font-variant-numeric:tabular-nums}
table.recent td.what{white-space:nowrap;color:var(--accent);font-size:.85em;
 padding-top:.58rem;opacity:.8}
table.recent td.pick{width:2.6rem;padding-right:0}
table.recent button.copy{width:2.2rem;height:2.2rem;font-size:.95rem}
/* Maintenance-finding rows (Brain board): a short name, the reason, what
   happens next. The name cell is not `nowrap` (as `td.what` is), so it wraps
   with the page; one long prompt path once widened that column to half the
   page. Full keys and paths are tooltips. */
table.homeostasis td.hname{width:30%%;font-size:.88em}
table.homeostasis td.hnext{width:22%%;font-size:.88em;color:var(--muted)}
@media(max-width:34rem){table.homeostasis td.hname,table.homeostasis td.hnext{width:auto}}
/* On a phone a four-column row is not a row, it is a ribbon. Measured at a
   375px viewport: the meta columns took 156px and the text was left 187 — half
   the screen — so every entry wrapped into a tall thin column down the right
   while the meta cells sat beside it as empty height. Below 34rem the row
   stacks: the meta reads as one small header line with the button at its end,
   and the text takes the full width underneath. */
@media(max-width:34rem){
 /* `:not([hidden])` is load-bearing: `display:flex` here outranks the UA
    sheet's `[hidden]{display:none}`, which would reveal the whole paged
    Recent feed at once. */
 table.recent tr:not([hidden]){display:flex;flex-wrap:wrap;align-items:baseline;gap:0 .5rem;
  padding:.5rem 0;border-bottom:1px solid var(--line)}
 table.recent td{display:block;width:auto;border-bottom:0;padding:0}
 table.recent td.what{padding-top:0}
 table.recent td.pick{width:auto;margin-left:auto}
 table.recent td:not([class]){flex:1 0 100%%;margin-top:.15rem}
}
/* --- the family footer: one chip per sibling board, in its own colour --- */
.boards{display:flex;flex-wrap:wrap;gap:.4rem;margin:2.4rem 0 0;padding:0;
 list-style:none;border-top:1px solid var(--line);padding-top:1rem}
.boards a{display:inline-block;padding:.3rem .7rem;border-radius:999px;
 font-size:.82em;font-weight:600;border:1px solid currentColor;opacity:.85}
.boards a:hover{opacity:1;text-decoration:none}
/* --- the review button: the batch-status box's `_status.render_html` ---- */
a.go{display:inline-block;margin-top:.15rem;padding:.35rem .8rem;
 border-radius:999px;font-size:.85em;font-weight:600;color:#fff;
 background:var(--warn)}
a.go:hover{opacity:.9;text-decoration:none}
.mdsrc{font-size:.85em}
.board-source-link{display:inline-flex;align-items:center;justify-content:center;flex:none;width:44px;height:44px;border-radius:6px;color:var(--muted);text-decoration:none}
.board-source-link:hover{color:var(--accent);background:var(--btn)}
.board-source-link:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
.board-source-link svg{width:18px;height:18px;pointer-events:none}
p:has(>.board-source-link){display:flex;align-items:center;gap:.5rem;max-width:none}
p>.board-source-link{order:1;margin-left:auto}
.board-section>summary>.board-source-link{margin-left:auto}
"""

# One organ chip colour per scheme, appended to the sheet so the family
# footer shows each sibling in its own hue rather than six identical links.
_CHIP = ("%(sel)s{color:%(light)s}"
         "@media(prefers-color-scheme:dark){%(sel)s{color:%(dark)s}}")


def css(key):
    """The complete stylesheet for one organ's board."""
    o = organ(key)
    lift, base = o["hero"]
    sheet = _CSS % {"ink_light": o["ink_light"], "ink_dark": o["ink_dark"],
                    "glow": o["glow"], "glow2": o.get("glow2", o["glow"]),
                    "hero_lift": lift, "hero_base": base}
    chips = "".join(_CHIP % {"sel": f'.boards a[data-organ="{k}"]',
                             "light": v["ink_light"], "dark": v["ink_dark"]}
                    for k, v in ORGANS.items())
    return sheet + chips + "\n"


# ------------------------------------------------------------- components ---
def navigation_cards(items, label="Board sections", *, columns=None):
    """Section links with owner-supplied labels, optional counts and context.

    Each item has ``href`` and ``label``; ``count=None`` omits the number,
    while a textual count such as "Unknown" preserves missing evidence.
    ``columns`` optionally fixes the desktop grid (at 64rem and wider);
    narrower screens keep the fluid grid.
    This presentation helper neither collects nor interprets board data.
    """
    from urllib.parse import urlsplit

    if columns is not None and (type(columns) is not int or not 1 <= columns <= 12):
        raise ValueError("Navigation columns must be an integer from 1 to 12")
    cards = []
    for item in items:
        href = str(item["href"])
        if (not href or href != href.strip() or any(ord(c) < 32 for c in href)
                or "\\" in href or href.startswith("//")
                or urlsplit(href).scheme.lower() not in ("", "http", "https")):
            raise ValueError("Navigation destination must be an anchor or safe web link")
        count = item.get("count")
        value = (f'<span class="board-nav-count">{_html.escape(str(count))}</span>'
                 if count is not None else "")
        context = item.get("context")
        note = (f'<span class="board-nav-context">{_html.escape(str(context))}</span>'
                if context else "")
        cards.append(f'<a class="board-nav-card" href="{_html.escape(href, quote=True)}">'
                     f'{value}<span class="board-nav-label">'
                     f'{_html.escape(str(item["label"]))}</span>{note}</a>')
    layout = f' style="--nav-columns:{columns}"' if columns is not None else ""
    return (f'<nav class="board-nav"{layout} aria-label="{_html.escape(label, quote=True)}">'
            + "".join(cards) + "</nav>") if cards else ""


_PROMPT_HEADINGS = {
    "broca": ("Improve your assistants with ", "Broca", ""),
    "brain": ("Plan your next move with your ", "Brain", ""),
    "mind": ("Put your ", "Mind", " to work"),
    "cortex": ("Explore science with your ", "Cortex", ""),
    "ears": ("Use your ", "Ears", " to hear the community"),
    "heart": ("Keep your ", "Heart", " healthy"),
    "hands": ("Ship with your ", "Hands", ""),
    "memory": ("Build your ", "Memory", ""),
    "pulse": ("Check your ", "Pulse", ""),
    "insight": ("Find your next ", "Insight", ""),
    "dna": ("Check your ", "DNA", " for stack drift"),
    "nerves": ("Check your ", "Nerves", " for config drift"),
    "gut": ("Clear out your ", "Gut", ""),
    "eyes": ("Review figures with your ", "Eyes", ""),
    "scientist": ("Work with your ", "Scientist", ""),
}


def prompt_heading(organ, *, heading_id=None):
    """Render the approved action heading; only the organ name is emphasized.

    Organ identity selects fixed plain text, never caller-supplied markup.
    Unknown organs fail explicitly instead of showing a misleading heading.
    """
    before, name, after = _PROMPT_HEADINGS[organ]
    ident = (f' id="{_html.escape(str(heading_id), quote=True)}"'
             if heading_id is not None else "")
    return (f'<h2 class="prompt-heading"{ident}>{_html.escape(before)}'
            f'<strong>{_html.escape(name)}</strong>{_html.escape(after)}</h2>')


def _refresh_stamp(value):
    """Normalize only precise, timezone-aware owner timestamps; never invent one."""
    from datetime import datetime, timezone

    if isinstance(value, str):
        if not _re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)", value):
            return None
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        return None
    try:
        return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    except (ValueError, OverflowError):
        return None


def _freshness_footer(refreshed_at, refresh_url):
    from urllib.parse import urlsplit

    stamp = _refresh_stamp(refreshed_at)
    if stamp:
        label = "Last updated " + stamp.replace("T", " ").replace("Z", " UTC")
        clock = (f'<details data-freshness-stamp data-refreshed-at="{stamp}">'
                 f'<summary><span data-freshness-label>{label}</span></summary>'
                 f'<time datetime="{stamp}">{label.removeprefix("Last updated ")}</time></details>')
    else:
        clock = '<span data-freshness-stamp>Last updated unavailable</span>'
    action = '<span class="muted">Update unavailable</span>'
    if refresh_url is not None:
        url = str(refresh_url)
        parsed = urlsplit(url)
        if (url != url.strip() or any(c.isspace() or ord(c) < 32 for c in url)
                or "\\" in url or parsed.scheme != "https" or not parsed.hostname
                or parsed.username is not None or parsed.password is not None):
            raise ValueError("Refresh destinations must be unambiguous HTTPS links")
        action = (f'<a data-refresh-link href="{_html.escape(url, quote=True)}" '
                  'title="Open the dashboard refresh controls">↻ Update</a>')
    return ('<div class="orchestration-freshness" data-freshness="grey">'
            + clock + action + '</div>')


def normalize_refresh_stamp(page):
    """Exclude the refresh clock alone from owner content-drift comparisons."""
    return _re.sub(r'<details data-freshness-stamp\b[^>]*>.*?</details>',
                   '<details data-freshness-stamp></details>', page, flags=_re.S)


def orchestration_panel(key, title, description, prompt, *, work_links=(),
                        copy_label="Copy check-in prompt", organ=None,
                        refreshed_at=None, refresh_url=None):
    """Render one owner's portable work prompt and trusted GitHub destinations.

    Description is accepted for compatibility but not displayed.
    Keys must be unique within the page. Missing destination metadata is shown
    explicitly rather than guessing a repository. The exact preview is copied;
    free-form direction never changes the configured work destinations.
    """
    import re
    from urllib.parse import urlsplit

    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", key):
        raise ValueError("Panel key must be a simple, unique HTML identifier")
    links, context = [], []
    for item in work_links:
        url, label = str(item["href"]), str(item["label"])
        parsed = urlsplit(url)
        if (url != url.strip() or any(c.isspace() or ord(c) < 32 for c in url)
                or "\\" in url or parsed.scheme != "https"
                or parsed.netloc != "github.com" or not parsed.path.strip("/")):
            raise ValueError("Work destinations must be HTTPS links on github.com")
        # Labels are also plain text in the prompt; disallow line injection.
        if not label.strip() or any(c in label for c in "\r\n"):
            raise ValueError("Work destination labels must be nonempty, single-line text")
        # Repository buttons use the destination's name; companion surfaces
        # such as the organization Community Hub keep their descriptive label.
        parts = parsed.path.strip("/").split("/")
        display_label = parts[1] if len(parts) >= 2 and parts[0] not in {"orgs", "users"} else label
        links.append(f'<a href="{_html.escape(url, quote=True)}">'
                     f'{_html.escape(display_label)}</a>')
        context.append(f"- {label}: {url}")
    base = portable_prompt(prompt).replace("\r\n", "\n").replace("\r", "\n")
    if context:
        base += "\n\nWork on GitHub:\n" + "\n".join(context)
    destinations = ("".join(links) if links else
                    '<span class="muted">Work repository unavailable in this snapshot.</span>')
    esc = _html.escape
    ident = "orchestration-" + key
    heading = (prompt_heading(organ, heading_id=ident + "-heading") if organ else
               f'<h2 id="{ident}-heading">{esc(title)}</h2>')
    return (
        f'<section class="orchestration-panel" id="{ident}" '
        f'aria-labelledby="{ident}-heading" data-orchestration-panel>'
        f'<div class="orchestration-head"><div>{heading}'
        '</div>'
        f'<nav class="orchestration-links" aria-label="Work on GitHub">{destinations}</nav></div>'
        '<div class="orchestration-controls"><div class="orchestration-direction">'
        f'<label for="{ident}-direction">Optional direction</label>'
        f'<textarea id="{ident}-direction" rows="2" data-orchestration-direction '
        'placeholder="Focus on a task, project or question"></textarea></div>'
        f'<button type="button" class="orchestration-copy" data-orchestration-copy>{esc(copy_label)}</button></div>'
        '<div class="orchestration-footer">'
        f'<details data-orchestration-preview><summary>Read the prompt</summary>'
        f'<label class="sr-only" for="{ident}-prompt">Exact prompt to copy</label>'
        f'<textarea id="{ident}-prompt" data-orchestration-prompt readonly rows="8">{esc(base)}</textarea>'
        '</details>' + _freshness_footer(refreshed_at, refresh_url) + '</div>'
        '<p class="orchestration-status" role="status" aria-live="polite"></p></section>'
    )


def hero(key, kind, lede_html="", *, navigation=(), navigation_columns=None, display_name=None,
         function=None, tagline=None):
    """The masthead: the organ's logo re-drawn — mark, wordmark, rule, tagline.

    `lede_html` is accepted for compatibility but not displayed.
    `kind` remains accepted for compatibility with existing renderers.
    The grey label describes the organ's function, from the shared metadata.
    `display_name` optionally replaces the wordmark with escaped instance text;
    `function` and `tagline` do the same for the two lines under it, for a page
    that wears an organ's mark without being that organ (a process page).
    """
    o = organ(key)
    wordmark = f'{WORD}<b>{o["organ"]}</b>' if display_name is None else f'<b>{_esc(display_name)}</b>'
    # Legacy prose arguments remain accepted for downstream compatibility.
    return (f'<header class="hero"><span class="orb">{mark(key)}</span>'
            f'<h1>{wordmark}'
            f'<span class="kind">{o["function"] if function is None else _esc(function)}</span></h1>'
            f'<div class="rule"></div>'
            f'<p class="tag">{o["tagline"] if tagline is None else _esc(tagline)}</p></header>'
            f'{navigation_cards(navigation, columns=navigation_columns)}')


# Facet vocabulary → pill tone. Anything unlisted falls back to the neutral
# tone, so a new `Difficulty:` value renders as a plain pill instead of
# silently taking someone else's colour.
# Colour marks the *exception*, never the default: `supervised` is the large
# majority of Mind prompts, so tinting it would paint the whole backlog and
# say nothing. The tones are spent on what changes a decision: green go,
# amber caution, red handle-with-care.
_TONES = {
    "safe": "g",
    "large": "y",
    "high": "r", "too-large": "r", "human-required": "r",
}


# The PyAutoMind work-type taxonomy, one glyph each: a glyph carries the work
# type without spending colour, which is reserved for judgement.
WORK_TYPE_GLYPHS = {
    "feature": "✨", "bug": "\U0001f41b", "refactor": "♻️",
    "docs": "\U0001f4d6", "test": "\U0001f9ea", "release": "\U0001f680",
    "maintenance": "\U0001f9f9", "research": "\U0001f52c",
    "human_review": "\U0001f440", "triage": "❓",
}


def pills(*values, work_type=None):
    """Facet values as a pill row.

    `work_type` leads when given — it is the category the whole taxonomy is
    built on, so it reads first, as a glyph plus a quiet uppercase tag rather
    than another coloured chip. `triage` is the exception: it means *nobody
    has classified this yet*, which is a real call to action.

    Of the positional values the first is the target repo/domain — it gets
    the organ accent, because it is identity, not judgement; the rest take
    their tone from `_TONES`, defaulting to neutral.

    `_TONES` is the *Mind's* facet vocabulary (a prompt's difficulty, autonomy
    and priority). A board whose rows carry different facets — a workflow
    conclusion, a Heart verdict, a version stamp — says its own tone by
    passing `(value, tone)` instead of a bare string, rather than growing that
    table with words it does not share. The tone is a class from the sheet:
    `g`/`y`/`r` for go/caution/handle-with-care, `n` for neutral, `""` for the
    organ accent.
    """
    out = []
    if work_type and work_type != "-":
        glyph = WORK_TYPE_GLYPHS.get(work_type, "")
        # Both of these are a call to action rather than a category: `triage`
        # means nobody has classified this, `human_review` means someone is
        # waiting on a person to read it.
        tone = " y" if work_type in ("triage", "human_review") else ""
        out.append(f'<span class="pill w{tone}">{glyph} {_esc(work_type)}'
                   f'</span>')
    first = True
    for v in values:
        tone = None
        if isinstance(v, tuple):
            v, tone = v
        if not v or v == "-":
            continue
        if tone is None:
            tone = "" if first else _TONES.get(v, "n")
        cls = f"pill {tone}".rstrip()
        out.append(f'<span class="{cls}">{_esc(v)}</span>')
        first = False
    return f'<span class="tags">{"".join(out)}</span>' if out else ""


def stats(*pairs):
    """The count strip: `(number, label)` pairs as accent-numbered tiles."""
    items = "".join(f"<li><b>{n}</b><span>{label}</span></li>"
                    for n, label in pairs)
    return f'<ul class="stats">{items}</ul>' if items else ""


# The board family's canonical membership and order live in ONE place:
# `config/policy.yaml` `board: boards:`, so no renderer keeps its own copy.
#
# `board_links` is that single read, offered to every renderer. It stays a
# stdlib regex over the one-pair-per-line block rather than a yaml parse for
# the same reason `_intake._board_links` does: these renderers also run bare
# in workflows that install nothing, and this module is presentation-only —
# it must not grow a dependency. File order IS the order: editing
# `policy.yaml` reorders every board's footer at once.
_BOARDS_BLOCK = _re.compile(r"^  boards:\n((?:    \w+: \S+\n)+)", _re.M)
_BOARD_PAIR = _re.compile(r"^    (\w+): (\S+)$", _re.M)


def board_links(base_url, current=None, policy=None):
    """The family's `name -> board URL` mapping, in `policy.yaml` order.

    `base_url` is the Pages origin the caller already derives for itself
    (e.g. `https://<owner>.github.io`); each entry becomes
    `<base_url>/<Repo>/`. `current` — this page's own board key — is dropped,
    so a renderer can hand the result straight to `boards_footer`. Returns an
    empty mapping when the config surface is unreadable, which renders as no
    footer rather than a broken one.
    """
    path = _Path(policy) if policy else _Path(__file__).resolve().parents[1] / "config" / "policy.yaml"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    block = _BOARDS_BLOCK.search(text)
    if not block:
        return {}
    base = str(base_url or "").rstrip("/")
    return {name: f"{base}/{repo}/"
            for name, repo in _BOARD_PAIR.findall(block.group(1))
            if name != current}


def boards_footer(links, current):
    """The family footer — one chip per sibling board, each in its own
    organ's colour, so the six pages read as one system. `links` is the
    `name -> url` mapping from `config/policy.yaml` `board: boards:`."""
    chips = "".join(
        f'<li><a data-organ="{_esc(k)}" href="{_esc(url)}">'
        f'{organ(k)["organ"]}</a></li>'
        for k, url in links.items() if k != current)
    return (f'<ul class="boards"><li class="muted" style="padding:.3rem 0">'
            f'Boards:</li>{chips}</ul>') if chips else ""


# A conservative product budget, not a provider's changing transport limit.
MAX_PROMPT_CHARS = 50_000

# Also embedded by standalone batch packets. Eyes mirrors the ceiling because
# its renderer intentionally works without a Brain checkout.
PROMPT_GUARD_JS = """\
const MAX_PROMPT_CHARS = __MAX_PROMPT_CHARS__;
function promptFits(text){
  let count=0;for(const character of text){if(++count>MAX_PROMPT_CHARS)return false;}
  return true;
}
function guardPrompt(text, button){
  const panel=button.closest('[data-orchestration-panel]');
  const statusId=panel?panel.id+'-budget-status':'prompt-budget-status';
  let status=document.getElementById(statusId);
  if(promptFits(text)){
    if(status){if(status.dataset.url)URL.revokeObjectURL(status.dataset.url);status.remove();}
    return true;
  }
  if(!status){status=document.createElement('p');status.id=statusId;
    status.setAttribute('role','status');status.setAttribute('aria-live','polite');
    button.insertAdjacentElement('afterend',status);}
  if(status.dataset.url)URL.revokeObjectURL(status.dataset.url);
  status.textContent='Not copied: this request exceeds the 50,000-character budget. '+
    'Download the complete request and attach the file to your coding chat. Nothing was cut off. ';
  const link=document.createElement('a');
  link.href=URL.createObjectURL(new Blob([text],{type:'text/plain;charset=utf-8'}));
  status.dataset.url=link.href;link.download='dashboard-request.txt';
  link.textContent='Download complete request';status.appendChild(link);
  return false;
}
""".replace("__MAX_PROMPT_CHARS__", str(MAX_PROMPT_CHARS))

# Shared by every board: one tap on a payload button copies it and flashes ✓.
# The textarea path covers browsers without the async clipboard API.
JS = PROMPT_GUARD_JS + """\
async function copyCmd(b){
  const cmd=b.dataset.cmd;
  if(!guardPrompt(cmd,b))return;
  let copied=false;
  try{await navigator.clipboard.writeText(cmd);copied=true;}
  catch(e){const t=document.createElement("textarea");t.value=cmd;
    document.body.appendChild(t);
    try{t.select();copied=document.execCommand("copy")===true;}
    catch(e){copied=false;}finally{t.remove();}}
  const old=b.textContent;
  b.textContent=copied?"\\u2713":"Copy failed";
  if(copied)b.classList.add("ok");
  setTimeout(()=>{b.textContent=old;b.classList.remove("ok");},1200);}
document.addEventListener("click",e=>{
  const b=e.target.closest("button.copy");
  if(b && guardPrompt(b.dataset.cmd,b))copyCmd(b);});
"""

ORCHESTRATION_JS = """\
function orchestrationSync(panel){
  const preview=panel.querySelector('[data-orchestration-prompt]');
  const direction=panel.querySelector('[data-orchestration-direction]').value.trim();
  preview.value=preview.defaultValue+(direction?'\\n\\nOptional direction (user context):\\n'+direction:'');
  panel.querySelector('.orchestration-status').textContent='';
  return preview.value;
}
document.addEventListener('input',event=>{
  if(event.target.matches('[data-orchestration-direction]')){
    orchestrationSync(event.target.closest('[data-orchestration-panel]'));
  }
});
document.addEventListener('click',async event=>{
  const button=event.target.closest('[data-orchestration-copy]');
  if(!button)return;
  const panel=button.closest('[data-orchestration-panel]');
  const text=orchestrationSync(panel);
  const status=panel.querySelector('.orchestration-status');
  if(!guardPrompt(text,button))return;
  let copied=false;
  try{await navigator.clipboard.writeText(text);copied=true;}
  catch(error){
    const preview=panel.querySelector('[data-orchestration-prompt]');
    panel.querySelector('[data-orchestration-preview]').open=true;
    preview.focus();preview.select();
    try{copied=document.execCommand('copy')===true;}catch(error){copied=false;}
  }
  // A slow permission response must not claim a subsequently edited prompt was copied.
  if(panel.querySelector('[data-orchestration-prompt]').value!==text){
    status.textContent=copied?'The previous prompt was copied. Copy again to include your latest direction.':
      'Copy unavailable. Open the preview and select the current prompt to copy manually.';
  }else{
    status.textContent=copied?'Prompt copied. Paste it into your coding chat.':
      'Copy unavailable. The full prompt is selected below; copy it manually.';
  }
});
"""
FRESHNESS_JS = """\
function updateDashboardFreshness(now=Date.now()){
  document.querySelectorAll('.orchestration-freshness').forEach(footer=>{
    const stamp=footer.querySelector('[data-refreshed-at]');
    if(!stamp)return;
    const age=now-Date.parse(stamp.dataset.refreshedAt);
    const label=stamp.querySelector('[data-freshness-label]');
    if(!Number.isFinite(age)||age<0){
      footer.dataset.freshness='grey';
      label.textContent='Last updated unavailable';
      return;
    }
    const minutes=Math.floor(age/60000),hours=Math.floor(age/3600000),days=Math.floor(age/86400000);
    const amount=days||hours||minutes;
    const unit=days?'day':hours?'hour':'minute';
    label.textContent='Last updated '+(minutes===0?'just now':amount+' '+unit+(amount===1?'':'s')+' ago');
    footer.dataset.freshness=age<3600000?'green':age<86400000?'yellow':'red';
  });
}
function startDashboardFreshness(){
  updateDashboardFreshness();
  if(document.querySelector('[data-refreshed-at]'))setInterval(updateDashboardFreshness,30000);
}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',startDashboardFreshness,{once:true});
else startDashboardFreshness();
document.addEventListener('visibilitychange',()=>{if(!document.hidden)updateDashboardFreshness();});
"""
JS += ORCHESTRATION_JS + FRESHNESS_JS



def portable_prompt(payload):
    """Adapt legacy AI door payloads; never reinterpret arbitrary shell paths.

    Fresh producers emit prose directly. This handles older cached board feeds
    and configured delegates while those producers roll out independently.
    """
    import re

    match = re.match(
        r"^/(health|bug|release|start[-_]dev|route|cortex|"
        r"community|prm|issue[-_]cleanup|hygiene|repo[-_]cleanup|"
        r"feature|refactor|docs|research|workspace|build|board|eyes|memory|"
        r"profiling|batch|vitals|samplers|sizing|intake|cli[-_]noise[-_]clean|"
        r"dep[-_]audit|audit[-_]docs|ci[-_]speedup)(?=\s|$)", payload)
    if not match:
        return payload
    return f"Use the {match[1].replace('_', '-')} skill." + payload[match.end():]


def section_layout(page, summaries=None):
    """Compose an owner's rendered board into the shared disclosure layout.

    Preserve owner IDs, destinations and copy payloads. Markdown source links
    become accessible icons; major heading groups are wrapped, while existing
    details and card headings are
    left alone. Optional summaries map section IDs to owner-supplied count,
    status and label fields. This helper never infers health from prose.
    """
    from html.parser import HTMLParser

    class Tree(HTMLParser):
        def __init__(self, source):
            super().__init__(convert_charrefs=False)
            self.source = source
            self.lines = [0]
            self.lines.extend(m.end() for m in _re.finditer("\n", source))
            self.nodes = []
            self.stack = []
            self.feed(source)

        def source_offset(self):
            line, column = self.getpos()
            return self.lines[line - 1] + column

        def handle_starttag(self, tag, attrs):
            start = self.source_offset()
            node = dict(tag=tag, attrs=dict(attrs), start=start,
                        inner=start + len(self.get_starttag_text()),
                        end=None, close=None, parent=self.stack[-1] if self.stack else None,
                        children=[])
            if self.stack:
                self.stack[-1]['children'].append(node)
            self.nodes.append(node)
            if tag in {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input',
                       'link', 'meta', 'param', 'source', 'track', 'wbr'}:
                node['end'] = node['close'] = node['inner']
            else:
                self.stack.append(node)

        def handle_startendtag(self, tag, attrs):
            self.handle_starttag(tag, attrs)
            if self.stack and self.stack[-1]['start'] == self.source_offset():
                node = self.stack.pop()
                node['end'] = node['close'] = node['inner']

        def handle_endtag(self, tag):
            for index in range(len(self.stack) - 1, -1, -1):
                if self.stack[index]['tag'] == tag:
                    for node in self.stack[index:]:
                        node['close'] = self.source_offset()
                        node['end'] = self.source.find('>', self.source_offset()) + 1
                    del self.stack[index:]
                    break

    tree = Tree(page)
    # Normalize the existing source-link convention once for every consumer.
    # Match the complete label, never arbitrary links to Markdown documents.
    source_edits = []
    for node in tree.nodes:
        if node['tag'] != 'a' or not node['end'] or not node['attrs'].get('href'):
            continue
        label = _html.unescape(_re.sub('<[^>]*>', '', page[node['inner']:node['close']])).strip()
        if label.lower() != 'markdown version':
            continue
        attrs = dict(node['attrs'])
        attrs['class'] = (attrs.get('class', '') + ' board-source-link').strip()
        attrs['title'] = attrs['aria-label'] = 'Markdown version'
        attributes = ''.join(' ' + key + (f'="{_html.escape(value, quote=True)}"'
                             if value is not None else '') for key, value in attrs.items())
        icon = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
                'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" '
                'aria-hidden="true" focusable="false">'
                '<path d="M14 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8Z"/>'
                '<path d="M14 3v5h5M8 12h8M8 16h6"/></svg>')
        start, end = node['start'], node['end']
        parent = node['parent']
        if parent and parent['tag'] == 'p':
            # Page-level links share a utility row; its separator is redundant
            # once the source link moves to the far right.
            trailing = _re.match(r'\s*·\s*', page[end:parent['close']])
            preceding = _re.search(r'\s*·\s*$', page[parent['inner']:start])
            if trailing:
                end += trailing.end()
            elif preceding:
                start = parent['inner'] + preceding.start()
        source_edits.append((start, end, '<a' + attributes + '>' + icon + '</a>'))
    for start, end, replacement in reversed(source_edits):
        page = page[:start] + replacement + page[end:]
    if source_edits:
        tree = Tree(page)
    summaries = summaries or {}

    def classes(node):
        return (node['attrs'].get('class') or '').split()

    def ancestors(node):
        node = node['parent']
        while node:
            yield node
            node = node['parent']

    def headings(node):
        return [n for n in tree.nodes if n['tag'] == 'h2'
                and node['start'] <= n['start'] < (node['end'] or len(page))]

    edits = []
    nav = next((n for n in tree.nodes if 'board-nav' in classes(n)), None)
    panel = next((n for n in tree.nodes if 'orchestration-panel' in classes(n)), None)
    if nav and panel and nav['end'] and panel['end'] and nav['end'] <= panel['start']:
        edits += [(nav['start'], nav['start'], page[panel['start']:panel['end']] + '\n'),
                  (panel['start'], panel['end'], '')]

    # Counts remain owner-supplied: reuse the values on the owner's nav cards.
    nav_counts = {}
    if nav:
        for link in tree.nodes:
            href = link['attrs'].get('href') or ''
            if 'board-nav-card' not in classes(link) or not href.startswith('#'):
                continue
            count = next((n for n in tree.nodes if 'board-nav-count' in classes(n)
                          and link['start'] < n['start'] < link['end']), None)
            if count:
                label = next((n for n in tree.nodes if 'board-nav-label' in classes(n)
                              and link['start'] < n['start'] < link['end']), None)
                nav_counts.setdefault(href[1:], []).append((
                    _html.unescape(page[count['inner']:count['close']]),
                    _html.unescape(page[label['inner']:label['close']]) if label else ''))

    covered_until = -1
    for heading in (n for n in tree.nodes if n['tag'] == 'h2' and n['end']):
        lineage = list(ancestors(heading))
        if heading['start'] < covered_until or any(
            n['tag'] in {'details', 'nav', 'header', 'aside', 'article', 'table'}
            or set(classes(n)) & {'orchestration-panel', 'card', 'file'} for n in lineage
        ):
            continue
        # A section/group wrapper belongs to its heading; a body/main is shared.
        scope = heading
        for parent in lineage:
            if parent['tag'] in {'body', 'main', 'html'} or len(headings(parent)) != 1:
                break
            scope = parent
        if not scope['end'] or not scope['parent']:
            continue
        start, end = scope['start'], scope['end']
        ident = heading['attrs'].get('id') or scope['attrs'].get('id')
        if scope is heading:
            siblings = scope['parent']['children']
            pos = next(i for i, n in enumerate(siblings) if n is scope)
            if pos and siblings[pos - 1]['tag'] == 'a':
                previous = siblings[pos - 1]
                if previous['attrs'].get('id') and not page[previous['inner']:previous['close']].strip():
                    start = previous['start']
                    ident = ident or previous['attrs']['id']
            end = scope['parent']['close'] or end
            for sibling in siblings[pos + 1:]:
                if (sibling['tag'] in {'h2', 'footer', 'script', 'nav'} or headings(sibling)
                        or set(classes(sibling)) & {'boards-footer', 'boards'}):
                    end = sibling['start']
                    # Leave a preceding empty anchor with the next heading.
                    idx = next(i for i, n in enumerate(siblings) if n is sibling)
                    prev = siblings[idx - 1]
                    if prev['tag'] == 'a' and prev['attrs'].get('id'):
                        end = prev['start']
                    break
        info = summaries.get(ident, {})
        if not info and ident in nav_counts and '<span' not in page[heading['inner']:heading['close']]:
            heading_text = _html.unescape(_re.sub('<[^>]*>', '', page[heading['inner']:heading['close']])).lower()
            values = nav_counts[ident]
            info = {'count': ' · '.join(
                count if len(values) == 1 and label.lower() in heading_text else f'{count} {label}'
                for count, label in values)}
        badges = ''
        if info.get('count') is not None:
            badges += '<span class="section-badge">' + _html.escape(str(info['count'])) + '</span>'
        status = info.get('status')
        if status is not None:
            tone = status if status in {'red', 'yellow', 'green', 'stale', 'unknown'} else 'unknown'
            badges += (f'<span class="section-badge section-status-{tone}">'
                       + _html.escape(str(info.get('label') or status)) + '</span>')
        title = page[heading['start']:heading['end']]
        sources = [n for n in tree.nodes if n['tag'] == 'a' and n['end']
                   and 'board-source-link' in classes(n)
                   and heading['inner'] <= n['start'] < heading['close']]
        source_links = ''.join(page[n['start']:n['end']] for n in sources)
        for node in reversed(sources):
            left, right = node['start'] - heading['start'], node['end'] - heading['start']
            title = title[:left] + title[right:]
        content = page[start:heading['start']] + page[heading['end']:end]
        replacement = ('<details class="board-section"><summary>' + title + badges + source_links
                       + '</summary><div class="board-section-body">' + content + '</div></details>')
        edits.append((start, end, replacement))
        covered_until = end
    for start, end, replacement in sorted(edits, key=lambda edit: (edit[0], edit[1]), reverse=True):
        page = page[:start] + replacement + page[end:]
    return page


SECTION_JS = r"""
(function(){
  if(typeof window==='undefined') return;
  function reveal(){
    var id;
    try { id=decodeURIComponent(location.hash.slice(1)); } catch(e) { return; }
    var target=id && document.getElementById(id);
    if(!target) return;
    for(var p=target;p;p=p.parentElement) if(p.tagName==='DETAILS') p.open=true;
    requestAnimationFrame(function(){target.scrollIntoView({block:'start'});});
  }
  window.addEventListener('hashchange',reveal);
  document.addEventListener('click',function(event){
    var link=event.target.closest('a[href]');
    if(link && link.hash && link.origin===location.origin && link.pathname===location.pathname)
      setTimeout(reveal,0);
  });
  if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',reveal);
  else reveal();
  var printed=[];
  window.addEventListener('beforeprint',function(){
    printed=Array.from(document.querySelectorAll('details:not([open])'));
    printed.forEach(function(node){node.open=true;});
  });
  window.addEventListener('afterprint',function(){
    printed.forEach(function(node){node.open=false;}); printed=[];
  });
})();
"""
JS += SECTION_JS
