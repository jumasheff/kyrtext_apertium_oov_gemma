-- Words typed with substitute letters, here the old fonts that drew ї, є, ў (and џ, ј,
-- њ) as Kyrgyz ү, ө, ң.
--   uvx --from duckdb-cli duckdb -init queries/views.sql < queries/substitute_letters.sql

-- 1. Unknown words with ї, most rows first, with what they become.
SELECT type, substitute_to_kyrgyz(type) AS kyrgyz, label, tokens, rows, sources
FROM oov() WHERE type LIKE '%ї%'
ORDER BY rows DESC LIMIT 20;

-- 2. KyrText rows with ї, by source (reads all parquet files: about 20 s).
SELECT source, count(*) AS rows FROM corpus WHERE regexp_matches(text, '[їЇ]')
GROUP BY source ORDER BY rows DESC;

-- 3. The rows with the most substitute-letter words.
SELECT id, source, len(words_with(text, 'їєўџ')) AS substitute_words,
       len(regexp_extract_all(text, '[^\s]+')) AS words,
       substr(regexp_replace(text, '\s+', ' ', 'g'), 1, 80) AS start
FROM corpus WHERE regexp_matches(text, '[їЇ]')
ORDER BY substitute_words DESC LIMIT 10;
