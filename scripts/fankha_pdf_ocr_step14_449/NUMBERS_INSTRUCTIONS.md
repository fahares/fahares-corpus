# Judging numbers where the Fankha text and the print differ

Fankha (فهرستگان نسخه‌های خطی ایران) is a printed union catalogue of manuscripts. Our text of it was made by OCR. The
typeset PDF has the printed digits, and a check against libraries' own catalogues showed that where the two differ the
print is usually right (the OCR changed «877» to «872», «220» to «2200»). The print has slips of its own too, such as
«1058-1999ق» for an Ottoman sultan who died in 1099.

Each row of `judge_NN.tsv`: `id`, `kind` (shelfmark, citation, year, heading, other), `text_number` (our text),
`print_number` (the print), `text_line` (our line), and `line_with_print_number` (our line with the printed number put
in place of ours, exactly as it would be written).

Decide, row by row, by reading it yourself:

- **PRINT**: put the printed number in. Choose it when the printed number is plausible where it stands and
  `line_with_print_number` reads well: a shelfmark, a folio or page count, a citation, a year that fits the century,
  the hijri/solar calendar, the person's dates and the other dates on the line.
- **TYPO**: the printed number is an obvious slip of the print and ours is right: a year outside any possible range
  (a hijri year after 1450, a death before birth), a range whose end is before its start, a count that contradicts the
  line (a folio range «1-80» with «800 گ»).
- **BROKEN**: putting the printed number in spoils the line's structure: a compound shelfmark («901/10ط» where the print
  has «۱۰/۹۰/۱ط») loses or merges a part, or the number pairs with the wrong number of the line.
- **UNSURE**: you cannot tell.

When the printed number is plausible, choose PRINT: the print is the authority for this text.

Write `verdict_NN.tsv` next to the batch, header `id\tverdict\tnote`, one row per input row, every id once. `note` at
most ten words, for TYPO, BROKEN and UNSURE. Read the rows in two or three chunks so that no field is cut; use a script
only to write the file and check it. Reply only with the counts of each verdict.
