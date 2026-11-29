# Malformed data files

- Count columns per row: `awk -F, '{print NF}' data.csv | sort | uniq -c` — the rare counts are the bad rows.
- Locate them: `awk -F, 'NF!=7 {print NR": "$0}' data.csv | head`.
- Check encodings / stray characters: `grep -nP '[^\x00-\x7F]' file | head`.
- Empty or whitespace-only fields: `grep -nE ',,|, ,|,$' data.csv | head`.
- Fix the parser to handle the case robustly (skip + report, or coerce) as the task requires; do not hand-edit the data
  unless the task asks for it.
