# Labels (draft 0.1, 2026-11-29)

This file defines the labels of the KyrText + apertium-kir pipeline. A possible
KyrText-cleaned release would publish these labels, so each label has one meaning and
one rule, and the rules are versioned.

## Principles

1. **Facts first.** The analyser run stores facts: counts, analyses and labels for each
   word and row. Cleaning decisions are rules over these facts. A rule can change
   without a new analyser run.
2. **A label routes; it does not delete.** If a rule removes a row from a cleaned
   subset, the row stays listed with the reason.
3. **Heuristics and models are not ground truth.** A "may_be" label is a hint. A
   person checks a random sample of each label, and the release reports the result.
4. **The row key is (file, row).** `row` is the 0-based row number in the KyrText
   parquet file. KyrText `id` values are not unique: there are 2,307,363 ids for
   2,334,281 rows, and (source, id) still repeats 9 times.
5. **Pinned inputs.** Each output records the KyrText revision, the apertium-kir
   commit and the image digest.

## Analyser output fix (implemented)

hfst-proc sometimes returns one unknown unit for several words, for example
`^кабыл алгыч/*кабыл алгыч$`, when a multiword entry (кабыл ал-) starts to match and
then fails. Whether it does depends on the position of the words in the input stream,
so the same row gave different results in 1M- and 3M-character batches. The pipeline
analyses each word of such a unit again on its own (`apertium._resplit_multiword_unknowns`).
After this fix, both batch sizes give identical rows. The first full run did not have
this fix: it has 30,227 unknown types with a space (241,753 tokens).

A smaller effect remains. hfst-proc sometimes splits an unknown word into a known start
and an unknown rest ("актыны" → "ак" + "тыны"), also depending on the stream position.
In the KyrText test split (7.16M words), 22 of 23,815 rows differed between 1M- and
3M-character batches, by 7 words in total. The same input stream always gives the same
output, so the batch size is part of the provenance (`batch_chars` in the coverage
summary).

## Word labels (implemented)

Each word token gets exactly one label. "Word" means an analyser unit that has a letter.

| Label | Meaning | Lexicon list |
|---|---|---|
| `known` | apertium-kir has an analysis | no |
| `repaired:<steps>` | unknown, but a repaired form is known (see below) | no |
| `candidate` | unknown, Cyrillic, no other label | **yes** |
| `candidate_legacy_font` | unknown, typed in a legacy font; `repaired_as` is the Kyrgyz spelling | **yes** |
| `may_be_kazakh` | unknown, Kazakh letters (ә ұ һ, or і with қ/ғ), or the row decided | no |
| `may_be_uzbek_tajik` | unknown, Uzbek/Tajik letters (ҳ ҷ ӣ ӯ), or the row decided | no |
| `may_be_ukrainian` | unknown, ґ, or ї/є outside a legacy-font row, or the row decided | no |
| `may_be_kazakh_or_uzbek_tajik` | unknown, only қ/ғ, and the row does not decide | no |
| `may_be_kazakh_or_ukrainian` | unknown, only і, and the row does not decide | no |
| `all_caps`, `caps_with_suffix` | abbreviations and names (БРИКС, КЖКнын) | later |
| `roman_numeral` | a well-formed Roman numeral apertium does not know | no |
| `single_letter_or_initials`, `number_abbreviation`, `placeholder`, `latin`, `mixed_script`, `other_script`, `with_digits`, `glued_suffix` | noise for the lexicon | no |

Repair steps, tried in this order. Letter-level steps add up, for example
`repaired:invisible_char+legacy_font`:

| Step | What it does |
|---|---|
| `spaced_letters` | joins a run of 3+ single capitals (Т А П Т Ы → ТАПТЫ) |
| `roman_numeral` | Cyrillic Х / Ukrainian І to Latin, well-formed numerals only (ХХI → XXI) |
| `invisible_char` | removes U+00AD, U+200B, U+200C, U+200D, U+2060, U+FEFF inside a word |
| `legacy_font` | ѳ ɵ є ј → ө; ї џ ʏ γ → ү; ӊ ў њ ѕ ü → ң; і → ү only with another of these letters |
| `lookalike` | Latin look-alikes to Cyrillic in a mixed-script word (Cот → Сот) |
| `number_prefix` | cuts a number or placeholder prefix (10-сентябрында → сентябрында) |

The language rules for weak letters use the row. A row with 2 or more
`legacy_font` repairs is a legacy-font row (`coverage.LEGACY_ROW_MIN`).
`normalize.letter_evidence` and `coverage.language_labels` have the details.

## Row facts (implemented, `parts/*.rows.parquet`)

| Column | Meaning |
|---|---|
| `file`, `row` | the row key |
| `id`, `source` | as in KyrText |
| `chars`, `words` | characters; word tokens |
| `known`, `covered` | words apertium-kir knows; known or repaired |
| `labels` | map: word label → tokens |
| `mismatch` | true if the text rebuilt from the analyser output is not the row text |
| `formfeed`, `soft_hyphen`, `zero_width`, `bidi`, `other_control` | odd characters |

`parts/*.row_words.parquet` has one line per unknown (row, form, label), with `count`
and `start` (character offset of the first occurrence). Later evidence, for example
from apertium-kaz, joins on `form` and gives per-row counts without a new run.

## Row labels for KyrText-cleaned (proposal, not implemented)

| Label | Rule (thresholds to be set from the data) |
|---|---|
| `lang` | `kir`, `kir_mixed`, `kaz`, `uzb_tgk`, `ukr`, `rus`, `eng`, `other`: from the share of words known or repaired by apertium-kir, and the share known only by apertium-kaz, -uzb, -ukr, -rus, plus the share of Latin words |
| `legacy_font` | 2+ `legacy_font` repairs |
| `low_coverage` | covered / words below a limit |
| `short` | fewer words than a limit |
| `control_chars` | form feeds or other control characters |
| `boilerplate` | repeated page text: needs a pass over repeated lines (for example "выш выбор", which is in about 231k web rows) |
| `duplicate` | an exact or near copy of another row: needs a separate pass |
| `mismatch` | the analyser text check failed (0 rows in the first run) |

Text fixes that a cleaned text could apply. Each fix is listed per row:

- remove invisible characters inside words;
- replace legacy-font letters in words where the repaired form is known, and in
  legacy-font rows;
- replace Latin look-alikes in mixed-script words where the repaired form is known.

Spelling (for example a missing ө, ү or ң typed as о, у, н) is not fixed. Such a fix
needs a decision for each word, so it stays a label.

## Open decisions

1. Remove non-Kyrgyz rows, or keep all rows with labels and add a default clean subset?
2. Change the text (the fixes above), or only label it?
3. Thresholds for `lang`, `low_coverage` and `short`.
4. **Licence.** The KyrText dataset card states no licence. A derived release needs
   the authors' permission or a licence first.
5. **Personal data.** Court decisions name people (often by initials). Check this
   before a release.
