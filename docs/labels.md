# Labels (draft 0.2, 2026-11-29)

This file defines the labels of the KyrText + apertium-kir pipeline. A possible
KyrText-cleaned release would publish these labels, so each label has one meaning and
one rule, and the rules are versioned.

Changes in 0.2: `legacy_font` is now `substitute_letter` (Greek θ υ and Tatar җ are
substitutes, not legacy-font letters); more substitute letters; letters with two
readings; mojibake; `may_be_other_cyrillic`; Roman numerals with Greek Χ Ι and Ӏ;
Cyrillic and ө/ү/ң counts per row; missing ө/ү/ң suggestions after the run.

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
   commit, the image digest, the batch size and the git commit of the code.
6. **A label must earn its place.** It changes what happens to a word or row (lexicon
   list, repair, review, exclusion), its rule detects it reliably, and the class is
   large enough to be worth a reviewed sample. See "Not labelled" below.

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
| `candidate_substitute_letter` | unknown, typed with substitute letters; `repaired_as` is the Kyrgyz spelling (two spellings joined by "\|" when a letter has two readings) | **yes** |
| `may_be_kazakh` | unknown, Kazakh letters (ә ұ һ, or і with қ/ғ), or the row decided | no |
| `may_be_uzbek_tajik` | unknown, Uzbek/Tajik letters (ҳ ҷ ӣ ӯ), or ў outside a substitute-letter row, or the row decided | no |
| `may_be_ukrainian` | unknown, ґ, or ї/є outside a substitute-letter row, or the row decided | no |
| `may_be_other_cyrillic` | unknown, letters of other Cyrillic alphabets (Bashkir ҡ ҙ, Serbian ћ ђ, Chuvash ӑ ӗ, old Cyrillic ѣ, ...), or җ outside a substitute-letter row | no |
| `may_be_kazakh_or_uzbek_tajik` | unknown, only қ/ғ, and the row does not decide | no |
| `may_be_kazakh_or_ukrainian` | unknown, only і, and the row does not decide | no |
| `all_caps`, `caps_with_suffix` | abbreviations and names (БРИКС, КЖКнын) | later |
| `roman_numeral` | a well-formed Roman numeral apertium does not know | no |
| `mojibake` | text decoded with the wrong code page ("Ðîññèÿ"); `repaired_as` is the re-decoded form, which must be plain Kyrgyz/Russian letters | no |
| `single_letter_or_initials`, `number_abbreviation`, `placeholder`, `latin`, `mixed_script`, `other_script`, `with_digits`, `glued_suffix` | noise for the lexicon | no |

Repair steps, tried in this order. Letter-level steps add up, for example
`repaired:invisible_char+substitute_letter`:

| Step | What it does |
|---|---|
| `spaced_letters` | joins a run of 3+ single capitals (Т А П Т Ы → ТАПТЫ) |
| `roman_numeral` | Cyrillic Х, Ukrainian І, palochka Ӏ, Greek Χ Ι to Latin, well-formed numerals only (ХХI → XXI) |
| `mojibake` | re-decodes cp1251 read as Latin-1 (Ðîññèÿ → Россия) or UTF-8 read as cp1251 |
| `invisible_char` | removes U+00AD, U+200B, U+200C, U+200D, U+2060, U+FEFF inside a word |
| `substitute_letter` | in a word with a Cyrillic letter: ѳ ɵ θ є ј → ө; ї џ ʏ γ υ → ү; ӊ ӈ ҥ ў њ ѕ → ң; җ → ж; small capitals ᴩ ᴦ ɜ ᴧ ᴄ → Cyrillic; і → ү only with another substitute; ѵ (у or ү) and ü (ү or ң) have two readings, and the repair counts only if exactly one reading is known |
| `lookalike` | Latin look-alikes to Cyrillic in a mixed-script word (Cот → Сот) |
| `number_prefix` | cuts a number or placeholder prefix (10-сентябрында → сентябрында) |

The language rules for weak letters use the row. A row with 2 or more
`substitute_letter` repairs is a substitute-letter row (`coverage.SUBSTITUTE_ROW_MIN`).
`normalize.letter_evidence` and `coverage.language_labels` have the details.

Counts behind the substitute letters, from the first full run (unknown types, tokens;
how many became known with the substitution):

| Letters | Tokens | Became known |
|---|---|---|
| ѳ ӊ and Latin look-alikes (first run's `repaired:lookalike`) | 684,847 | all (repaired) |
| ѳ ӊ ɵ ʏ γ ї џ є ј ў њ, in words the first run did not repair (і with another substitute) | 301,127 | 188,608 |
| θ υ (Greek) | 2,215 | 1,668 |
| җ | 2,043 | 1,776 |
| ѵ | 90 | 56 (with у only; now both readings) |
| ӈ ҥ | 42 | 31 |
| small capitals | 41 | 38 |
| Greek α ο ρ κ τ ε η | 38 | 7: not mapped, because they turn symbols such as the blood group Оα into Kyrgyz words; a Cyrillic word with such a letter is `mixed_script` |
| mojibake | 637 | 44 |

## Review list after the run (implemented, `kyrtext-oov-suggest`)

`may_be_missing_letters`: a candidate in 2+ rows that becomes a known word when some of
its о, у, н are read as ө, ү, ң (кенешинин → кеңешинин). In the first run's top 30,000
candidates: 952 types (1.87M tokens) with one known reading, 208 types (467k tokens)
with several. It is a review list, not a repair: the original can be a real word that
the lexicon lacks (тынымсыз → тыңымсыз, ансыз → аңсыз). The output
(`kyrtext_full.missing_letters.tsv`) gives the reading with the fewest changes and the
others. Row facts help the review: a long row with `kyrgyz_letters` = 0 was typed
without ө/ү/ң.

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
| `cyrillic_letters`, `kyrgyz_letters` | Cyrillic letters (U+0400–U+04FF); ө ү ң among them |

`parts/*.row_words.parquet` has one line per unknown (row, form, label), with `count`
and `start` (character offset of the first occurrence). Later evidence, for example
from apertium-kaz or apertium-rus, joins on `form` and gives per-row counts without a
new run.

## Row labels for KyrText-cleaned (proposal, not implemented)

| Label | Rule (thresholds to be set from the data) |
|---|---|
| `lang` | `kir`, `kir_mixed`, `kaz`, `uzb_tgk`, `ukr`, `rus`, `eng`, `other`: from the share of words known or repaired by apertium-kir, the share known only by apertium-kaz, -uzb, -ukr, -rus, and the share of Latin words |
| `substitute_letters` | 2+ `substitute_letter` repairs |
| `no_kyrgyz_letters` | `kyrgyz_letters` = 0 in a row with many Cyrillic letters |
| `mojibake` | `mojibake` or `repaired:mojibake` words |
| `low_coverage` | covered / words below a limit |
| `short` | fewer words than a limit |
| `control_chars` | form feeds or other control characters |
| `boilerplate` | repeated page text: needs a pass over repeated lines (for example "выш выбор", which is in about 231k web rows) |
| `duplicate` | an exact or near copy of another row: needs a separate pass |
| `mismatch` | the analyser text check failed (0 rows in the first run) |

Text fixes that a cleaned text could apply. Each fix is listed per row:

- remove invisible characters inside words;
- replace substitute letters in words where the repaired form is known, and in
  substitute-letter rows;
- replace Latin look-alikes in mixed-script words where the repaired form is known;
- re-decode mojibake.

Spelling (for example a missing ө, ү or ң typed as о, у, н) is not fixed. Such a fix
needs a decision for each word, so it stays a review list.

## Not labelled, and why

| Class | Evidence | Reason |
|---|---|---|
| Mongolian | Mongolian Cyrillic has no letter that Kyrgyz lacks. 146 rows contain 1–4 Mongolian function words (байна, энэ, бөгөөд, ...); the only row with more is a Kyrgyz court decision. | Letters cannot detect it, and KyrText has almost none. The row `lang` step would catch it. |
| Russian (for now) | No letter that Kyrgyz lacks. | Needs apertium-rus (`may_be_russian`, planned). |
| Tatar, Bashkir, Serbian, Chuvash, ... separately | Each under 200 tokens (ҡ 138, ҙ 110, ћ 32, ӕ 20, ӑ 6). | One shared label, `may_be_other_cyrillic`. |
| Greek words | Mostly etymologies in wiki articles (λόγος). | `other_script` already. |
| Kyrgyz in Arabic script | 187 rows with ڭ ۅ ۇ ۉ ٸ ە ې (also Uyghur). | Too small; `other_script`. |

## To measure later

- Kyrgyz in Latin script (kırğız, Qïrġïzdardïn, ķeñeşinin): transliterate to Cyrillic
  and check with apertium-kir, which separates it from Turkish.
- Line-break hyphenation from PDFs ("сиг- налын").
- Words glued without a space ("ырайыкүтүлүп").
- OCR noise with Latin letters for Cyrillic ("Ргосеззез").

## Open decisions

1. Remove non-Kyrgyz rows, or keep all rows with labels and add a default clean subset?
2. Change the text (the fixes above), or only label it?
3. Thresholds for `lang`, `low_coverage`, `short` and `no_kyrgyz_letters`.
4. **Licence.** The KyrText dataset card states no licence. A derived release needs
   the authors' permission or a licence first.
5. **Personal data.** Court decisions name people (often by initials). Check this
   before a release.
