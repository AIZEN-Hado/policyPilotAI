# PDF review benchmark

Run from the repository root with Poppler, Tesseract and prlimit on PATH.

```sh
python evaluation/pdf_review/score.py
```

[Labels](labels.json) were transcribed from the synthetic schedules, claim forms, discharge records, and endorsement before running the scorer. Each label records the expected review status, resolved value and required document/page/value citations. A fourth run replaces the SYN-C003 schedule with a 900-pixel grayscale scan of the same page. Its four schedule fields should remain unresolved pending visual verification. The scorer uses the same PDF review code as the application.

| Scenario | Correct status | Correctly resolved | Expected abstentions | Missed resolutions | Wrong resolutions | Required cited sources | Valid returned offsets |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| SYN-C001 | 6/6 | 5 | 1 | 0 | 0 | 7/7 | 15/15 |
| SYN-C002, room limit conflict | 6/6 | 5 | 1 | 0 | 0 | 9/9 | 17/17 |
| SYN-C003, admission conflict and scanned bill | 4/6 | 3 | 1 | 2 | 0 | 8/8 | 14/14 |
| SYN-C003 with lower-resolution schedule | 6/6 | 1 | 5 | 0 | 0 | 8/8 | 14/14 |

In SYN-C003, the parser found the right policy and member IDs on the native schedule. Matching OCR candidates on the scanned bill caused both IDs to stay unresolved. The lower-resolution schedule still yielded the annotated evidence and required verification before using its values.

The three case families are existing development exemplars. The scan variant reuses one family. These results measure the checked synthetic documents and may vary with OCR versions. The benchmark does not establish accuracy on real claims or layouts from outside the fixture set. A valid offset proves the quote occurs in extracted text. The independently annotated sources check that the required document, page and value were present.
