---
name: taking-notes
description: Use when asked to take notes, make study notes, turn a chapter or reading into notes, or write point-form notes on a topic from a source such as a textbook PDF, article, handout or transcript. Produces a dated .md of the notes a strong student would write by hand: headings, lowercase fragment bullets and common shorthand (b/c, w/, →, =, vs.). Also use when the request only says "notes on X from these chapters" or "take notes on this reading".
---

# Taking Notes

Turn a source into the kind of notes a strong high-school student would write by hand: organized under headings, every bullet a fragment, dense with shorthand, and nothing in them that the source doesn't say.

## 1. Pin down the ask

From the request, get:

- **source(s)**: file paths, chapters, URLs
- **topic and scope**: what to cover, and what *not* to. A request like "only the culture of the Mughal empire" means drop politics and economy entirely, even if the source has a lot of it. Narrow scope beats completeness.
- **output location**: wherever the user says. If they don't say, write to the current working directory. Don't ask unless the destination is genuinely unclear.
- **reader**: pitch vocabulary at the reader's level.
- **downstream assignment**: if the notes are meant to feed an assignment sheet or organizer, read it first and shape the notes to its columns or prompts (ex. a "Dated Events" timeline when the organizer asks for events per journal entry). Leave the parts the student must supply themselves, like feelings, interpretation or persona choices, out of the notes.
- **source title for the header**: take it from the file path or folder name, or from the front matter if the path doesn't give it.

## 2. Read the source

- PDFs: `pdftotext -layout "<file>" <tmpfile>`, where tmpfile is a temporary file (for example one made with `mktemp`), then search for the topic. `pdftotext` ships with poppler (`brew install poppler` or `apt install poppler-utils`). If the command is not found, errors, or the text file comes out empty, treat the PDF as photos of pages (common for scanned handouts) and read it as images with the Read tool's `pages` parameter instead, up to 20 pages per call. Search the text with `grep -n -i "<term>"`.
- Read the relevant passages in full, with surrounding context, not just the keyword hits. Captions on images and maps often hold usable facts (dates, names, what a painting shows).
- Check chapter intros, summaries and "big picture" boxes for framing points about the topic.

**Facts come only from the source.** No outside names, dates, numbers or claims, even correct ones. If the source doesn't say it, it doesn't go in. Students are often graded on using the assigned text, and outside facts can't be cited back to it.

## 3. File and header

Filename: `YYYY-MM-DD <Topic> Notes.md`, dated today.

```markdown
# <Topic> Notes (YYYY-MM-DD)

Source: *<Book title>* (<edition/volume>), Ch. N "<Chapter title>"

## <Theme heading>

### <Subheading>
- bullet
  - sub-bullet

## Key Takeaways
- ...
```

- organize by **theme** (ex. Religion, Architecture & Art), not page order. Group by chapter only when the chapters cover clearly different things the user wants kept apart.
- use `##` for main themes, `###`/`####` for subtopics. Headings are title case; they're labels, not bullets.
- end with **Key Takeaways**: 5–8 bullets that tie the themes together. These are the bullets a student reviews the night before a test.
- one unbroken line per bullet, with no hard wrapping.

## 4. Bullet style

The core of the skill.

**No complete sentences.** Practical test: a bullet must not contain a subject plus a finite verb standing as an independent clause.

| ✗ sentence | ✓ fragment |
|---|---|
| Mughals paid little attention to commerce | little Mughal attention to commerce |
| peasants took advantage of weak rule | peasants taking advantage of weak rule |
| most Muslims saw Europeans as barbarians | Europeans = rude barbarians in the eyes of most Muslims |

Tools for turning a sentence into a fragment: noun phrases, `-ing` participles, `=`, `→`, `vs.`, a colon. Subordinate clauses inside a fragment are fine. Bullets with no subject at all ("translated Sanskrit texts into Persian") are fine too.

**Lowercase start** unless the first word is a proper noun (Akbar, Taj Mahal, Hindus) or an acronym.

**Shorthand**, used naturally and not forced into every line:

| shorthand | meaning |
|---|---|
| `→` | leads to / becomes / results in |
| `=` | is / means / defined as |
| `↑` / `↓` | increase / decrease |
| `vs.` | contrast |
| `b/c` | because |
| `w/`, `w/o` | with, without |
| `b/w` | between |
| `&` | and |
| `ex.` | for example (never `e.g.`) |
| `incl.` | including |
| `esp.` | especially |
| `c.` | circa (`c. 1618`) |
| `yrs`, `c.` (century: `17th c.`), `N.`/`S.` | years, century, north/south |

**One arrow per bullet.** `→`, `↑` and `↓` all count as arrows. Chains like `A → B → C` or `→ ↑ territory` pack several steps into one line, and the reader can't tell which arrow does what. If a point has two steps, split it into two bullets, or replace one arrow with words ("gaining territory → more resources").

- ✗ `foreign trade → more silver → advanced money economy`
- ✓ `foreign trade bringing in more silver → advanced money economy`

**Arrows are the point of the shorthand, so use them.** Wherever the source gives cause and effect or change over time, show it with `→` instead of writing it out ("gave", "led to", "caused", "resulted in"). A page of notes with no arrows has missed the cause-and-effect points. Not every bullet needs one.

**Compress, don't copy.** Cut the source's phrasing to its core words. "perhaps among the finest illuminated manuscripts in world history" is the textbook's sentence; "among the finest illuminated manuscripts ever" is a note. Most bullets should be under ~12 words.

**Glosses:** add a short definition in brackets only for a term the reader likely won't know, and only using the source's own wording or a plain synonym (`bhakti (devotional)`). Don't add outside explanation.

**Comparisons with other topics** go in only when the source uses them to explain this topic (ex. enclosed Mughal palaces vs. open Safavid buildings). Keep them to one bullet or sub-bullet.

**Each bullet should mean exactly one thing.** If a bullet could be read two ways (does the conflict cause the growth, or does one side cause it?), rewrite it. When the source gives an example, quote, or image caption that backs up a point, put it in a sub-bullet starting with `ex.` (never `e.g.`).

## 5. Check before handing over

Run these checks on the finished file and fix every hit:

```bash
# bullets with more than one arrow
awk '/^ *- / {n=gsub(/→|↑|↓/,"&"); if(n>1) print NR": "$0}' "<file>"
# bullets with no shorthand symbol at all: the likeliest to be full sentences
awk '/^ *- / && !/→|=|:|↑|↓|&|w\/|b\/c|b\/w|vs\./' "<file>"
# arrow count: near zero on a page of notes means cause-and-effect got written out in words
grep -c "→" "<file>"
# "e.g." anywhere: examples use "ex."
grep -n "e\.g\." "<file>"
```

The second list is a shortlist, not a verdict. Read each line against the sentence test and fix the real sentences. Fragments in it are fine. Also check that the file covers the requested scope, includes nothing outside it, and has no facts that aren't in the source.

## 6. Report

Tell the user where the file is, what sections it has, and anything you left out on purpose (ex. "Ch. 13 is all politics and trade, so nothing from it made the culture notes"). Keep the notes themselves in the file and don't paste them into chat.
