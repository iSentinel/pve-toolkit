# Country prefix V1 execution and caret review

Base `192ade2d92f90e0a2c86d73f1a1b723a5b153f93`: 15 manifest entries, 794 tracked archive files, Git fsck, clean worktree, 135 pinned synthetic checks PASS. Exact transport reached Gateway (47297 encoded / 140537 decoded bytes, all 15 inputs). Approved V1 plan consumed once, `job_01M9E8A23C00K4TRYZNTG74E05` exit 2. EULA and disk Next independently reviewed and acknowledged; no Country key attempted or returned, no country intent created. Regional page showed empty focused Country, Europe/Vienna and U.S. English. Three raw frames at 2.135 / 8.138 / 20.133 s were OFF/OFF/ON, failing the original identical-frame gate. Runner stopped VM. No retry.

Independent readback `job_01M9E8KAVN00WSS8H0W8X1Z8GH` exit 0: 14 records, 9 unique PNG hashes, four exact receipts, no country intent, same stopped VM, same observed config/argv/ISO/volume inventory/storage and other configs, no target runtime/process/temp paths. Original PNG bytes remain in host receipt.

Independent PNG decoding `job_01M9E8MRYW00M7JHRA927X2504` exit 0: 1280x800 RGB8, validated PNG chunk CRCs and raw hashes, exactly 17 differing pixels from x=595, y=621..637 inclusive; white `ffffff` versus caret `2e3436`. All other pixels identical. Thus caret visibility is the observed cause of V1 raw mismatch, not a demonstrated change of field state.

## Held next stage

`qa_graphical_country_caret_review.py` validates metadata for only these two exact empty-field PNG hashes and sizes. Eight three-frame combinations, unknown hash/size/dimension/time rejection, authority and evidence mutation tests. This is a metadata validator, not a PNG decoder or live input authority. It does not mask any pixels. All action flags remain false. No assumption about caret variants after typing. V2 must retain raw exact frame checks for all other screens and separately review every fresh Country input state. A bounded separately reviewed raw-frame set may be appropriate if a later prefix also has two caret phases; unknown content must stop. No broad region masking or tolerant image similarity. New exact runner, synthetic validation and one-attempt approval including EULA required. No Country selection, timezone change, additional Next, credentials or installation under V1.

No runtime changes; no full regression refresh. Full isolation, hard watchdog, protected credentials, native admission, rights and publication remain HOLD. No disk-content integrity claim.
