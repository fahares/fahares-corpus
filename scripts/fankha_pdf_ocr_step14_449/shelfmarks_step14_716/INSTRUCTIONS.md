# Which shelfmark does the library's own catalogue give?

Fankha (a union catalogue) gives a copy's shelfmark. Our OCR text of Fankha read it one way (`text_shelfmark`), the
printed Fankha another (`print_shelfmark`), and the printed number already belongs, on our site, to another copy of
the same library (`other_copy`). The library's own printed catalogue settles it. Each row of `batch_N.json` has the
copy (work, author, date, size, the Fankha line, `citation` = the catalogue volume and page Fankha cites) and
`catalogue_pages`: images of that catalogue page and of the pages just before and after it.

For each row, open the page images (Read tool) and find this copy: the entry of the same work (title and author),
matching the date, size or incipit. Its shelfmark is often at the head of the entry, or, for a treatise in a bound
collection («مجموعه»), at the head of the collection a page or more earlier, with the treatise's part number.

Verdict:
- **PRINT**: the catalogue gives `print_shelfmark` (its main number, and the part if any).
- **TEXT**: the catalogue gives `text_shelfmark`.
- **OTHER**: it gives a third number; put it in `note`.
- **NOT_FOUND**: the entry or its shelfmark is not on these pages.

Also say whether `other_copy` is the same physical copy (`same_copy`: yes, no, unknown): the same collection and
part, or the same entry.

Write `verdict_N.json` next to the batch: a list of {"n", "verdict", "catalogue_shelfmark", "same_copy", "note"} (note
at most 15 words, in English: the page and what it says). Judge every row from the images yourself. Reply only with the
counts of each verdict.
