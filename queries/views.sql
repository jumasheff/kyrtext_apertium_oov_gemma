-- DuckDB views over KyrText and the full-run outputs. From the repo root:
--   uvx --from duckdb-cli duckdb -init queries/views.sql
-- then, for example:
--   SELECT * FROM oov() WHERE type LIKE '%ї%' ORDER BY rows DESC LIMIT 20;
-- The run outputs are table macros (call them with ()), so this file loads even before
-- a run has written them.

-- KyrText rows, straight from the downloaded parquet files (data/raw/kyrtext).
-- (file, row) is the row key: KyrText ids are not unique.
CREATE OR REPLACE VIEW corpus AS
SELECT parse_filename(filename) AS file, file_row_number AS row, id, source, text
FROM read_parquet('data/raw/kyrtext/data/*.parquet', filename = true, file_row_number = true);

-- Full run (data/processed/full_v2, see src/kyrtext_oov/full.py).
-- Every (lowercased type, label); forms, analyses and contexts are JSON.
CREATE OR REPLACE MACRO types(dir := 'data/processed/full_v2') AS TABLE
SELECT * FROM read_csv(dir || '/kyrtext_full.types.tsv.gz',
    delim = '\t', quote = '', escape = '', header = true,
    columns = {'type': 'VARCHAR', 'label': 'VARCHAR', 'tokens': 'BIGINT', 'rows': 'BIGINT',
               'sources': 'VARCHAR', 'repaired_as': 'VARCHAR', 'forms': 'JSON',
               'analyses': 'JSON', 'contexts': 'JSON'});

-- The words apertium-kir does not know.
CREATE OR REPLACE MACRO oov(dir := 'data/processed/full_v2') AS TABLE
SELECT * EXCLUDE (analyses) FROM types(dir := dir) WHERE label <> 'known';

-- Lexicon candidates seen in 2+ rows, by rows; form is the spelling to use.
CREATE OR REPLACE MACRO candidates(dir := 'data/processed/full_v2') AS TABLE
SELECT * FROM read_csv(dir || '/kyrtext_full.candidates.tsv',
    delim = '\t', quote = '', escape = '', header = true,
    columns = {'type': 'VARCHAR', 'label': 'VARCHAR', 'form': 'VARCHAR', 'tokens': 'BIGINT',
               'rows': 'BIGINT', 'sources': 'VARCHAR', 'context': 'VARCHAR',
               'contexts': 'JSON'});

-- One line per KyrText row: counts, labels (a map label -> tokens), odd characters.
CREATE OR REPLACE MACRO rows(dir := 'data/processed/full_v2') AS TABLE
SELECT * FROM read_parquet(dir || '/parts/*.rows.parquet');

-- One line per unknown (row, form, label): count, and the offset of the first one.
CREATE OR REPLACE MACRO row_words(dir := 'data/processed/full_v2') AS TABLE
SELECT * FROM read_parquet(dir || '/parts/*.row_words.parquet');

-- The first full run (data/processed/full, 2026-11-29): unknown types only.
CREATE OR REPLACE MACRO oov_run1() AS TABLE
SELECT * FROM read_csv('data/processed/full/kyrtext_full.oov.tsv.gz',
    delim = '\t', quote = '', escape = '', header = true,
    columns = {'type': 'VARCHAR', 'label': 'VARCHAR', 'tokens': 'BIGINT', 'rows': 'BIGINT',
               'sources': 'VARCHAR', 'repaired_as': 'VARCHAR', 'row_id': 'VARCHAR',
               'context': 'VARCHAR'});

-- The words of a text that contain one of the given letters: words_with(text, 'їєў').
CREATE OR REPLACE MACRO words_with(t, letters) AS
    regexp_extract_all(t, '[^\s]*[' || letters || '][^\s]*');

-- Substitute letters back to Kyrgyz (as in normalize.SUBSTITUTE_LETTERS, without і and
-- without the letters with two readings): ѳ ɵ θ є ј -> ө, ї џ ʏ γ υ -> ү,
-- ӊ ӈ ҥ ў њ ѕ -> ң, җ -> ж.
CREATE OR REPLACE MACRO substitute_to_kyrgyz(w) AS
    translate(w, 'ѳɵθєјїџʏγυӊӈҥўњѕҗѲƟΘЄЈЇЏΥӉӇҤЎЊЅҖ', 'өөөөөүүүүүңңңңңңжӨӨӨӨӨҮҮҮҢҢҢҢҢҢЖ');

-- Candidates that may be typed without ө ү ң (written by kyrtext-oov-suggest).
CREATE OR REPLACE MACRO missing_letters(dir := 'data/processed/full_v2') AS TABLE
SELECT * FROM read_csv(dir || '/kyrtext_full.missing_letters.tsv',
    delim = '\t', quote = '', escape = '', header = true, all_varchar = true);
