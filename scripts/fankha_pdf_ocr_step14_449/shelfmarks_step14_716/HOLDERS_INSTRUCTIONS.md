# Is this copy's shelfmark right? Check it in the library's own catalogue

Each row of `batch_N.json` is a manuscript copy on our site (`work`, `author`, `date`, `size`, `extent`, the Fankha
line describing it, `citation` = the catalogue volume and page Fankha cites) whose shelfmark is `holder_shelfmark`.
Another copy of the same library (`corrected_copy`) was just given the same shelfmark, confirmed from its catalogue
page. Two different works may share a number legitimately (treatises bound in one collection, «مجموعه»), but often one
of the two numbers is a misprint or misreading.

Open the page images in `catalogue_pages` (Read tool) and find THIS copy: the entry of the same work (title and
author), matching date, size, extent or incipit. Its shelfmark is often at the head or the end of the entry, or, for a
treatise in a bound collection, at the head of the collection a page or more earlier, with the part number.

Verdict:
- **CONFIRMED**: the catalogue gives `holder_shelfmark` for this copy (main number and part, if any).
- **OTHER**: it gives a different number; put it in `catalogue_shelfmark`.
- **NOT_FOUND**: the entry or its shelfmark is not on these pages.

Also say `same_volume`: yes if this copy and `corrected_copy` are parts of the same bound volume (same main number),
no, or unknown.

Write `verdict_N.json` next to the batch: a list of {"n", "verdict", "catalogue_shelfmark", "same_volume", "note"}
(note at most 15 words, English, with the page where you saw it). Be careful with Persian/Arabic digits and with
digits that look alike in print (2/3, 7/8, 4/6, 0/5). Do not guess: if unsure say NOT_FOUND and explain.
