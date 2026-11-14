# Agent Note: Document QA visualization choice and manual audit table retirement

Status: proposed

English | [中文](2026-11-13-qa-visualization-and-retire-manual-audit-table.zh.md)

> Decided in discussion on 2026-11-13: the document-batch-qa batch pipeline is verified in production; focus shifts to UI/interaction polish and retiring the manual audit table. This note freezes those conclusions so future sessions do not re-derive them. Sketch: `qa-visual-draft.png` at the repo root.

## Decision 1: process visualization uses Option A (compose existing plugins)

Zero development; visibility for the six-stage pipeline comes from plugins already mounted in the Web bundle:

- `tool-todo` + `ui-plan`: a live plan bar for the seven stages (confirm inputs → start → poll → download → audit → correct → deliver);
- `tool-jobs` + `ui-jobs`: batch polling streamed as a background job;
- `tool-present` + `ui-deliverables`: per-stage artifacts (qa-report.json, batch.zip, delivery-manifest.json) declared as deliverable cards with SHA-256;
- `office-to-pdf` + `ui-sidebar-documentpreview`: complaint docx rendered as PDF, case-info xlsx opened in-browser, report JSON as text.

## Decision 2: primary effort goes to retiring the manual audit table

The manual table carries four functions; retirement means splitting the functions and swapping the baseline, not deletion:

| Function | Today | After retirement |
| --- | --- | --- |
| Unstructured-to-structured bridge | Hand transcription of contract/order screenshots per case | Platform connectors pull fields with per-field citations |
| Reconciliation verdict | Parenthesized header qualifiers (fossils like "includes buyout, deposit deducted") | Billing line items + explicit formulas recorded in the report |
| Accountability anchor | Transcribing the table counts as sign-off | The QA report present card becomes the sign-off artifact; humans adjudicate blockers only |
| Legacy path dependency | Materials folder predates the pipeline | "Machine-filled table" keeps the manual table's format; gradual replacement |

**Baseline migration**: reorder the four-tier authority scale in `references/api.md` — contract OCR text (with citations) and rule computation become the baseline; the manual table degrades to a cross-check. The audit changes from "generated vs manual table" to "generated vs source citations".

## Decision 3: structured extraction via the materials channel (the normal route when platforms are unusable)

When platform anti-scraping, missing access, or messy formats block the connector route, structured data comes back from the messy materials pile. Positioning: a **parallel-normal** channel with Decision 2 — at recon time every platform lands on some channel (connector/screenshots/pure materials); this is not a spare tire. Existing parts already cover ~70% (PaddleOCR pipeline, server-side extraction, the preview→override→confirm correction loop); what is missing is the evidence-chain layer:

**Cleaning-first principle** (added 2026-11-14): what is handed to the model must be clear and unambiguous — cleaning is the pipeline's only purely deterministic stage (rules/hashes/regexes, unit-testable and auditable); quality over throughput, keeping uncertainty out of the LLM. The cleaning output is a **lint-enforced model input contract** (a standard per-case directory: contract.pdf/idcard/bills/meta.json), six steps: unpack (identify real types by magic bytes) → case clustering (order id/ID card/name; conflicts go to a manual sorting bin, never guessed) → dedup (**perceptual hashing** pHash; WeChat-forward compression defeats byte dedup; keep the sharpest in each group and record the rest) → normalization (EXIF transpose, OCR direction classification, contract pages merged to PDF — the generalization of 341c) → classification + quality tagging (blurry/glare/cropped/incomplete screenshot; **quality tags replace guessing**, low_quality fields go straight to the human queue) → contract validation (fail the gate, no extraction — a quality gate isomorphic with b947). meta.json records provenance/pHash/tags/clustering basis; replayable and diffable, and isomorphic with the sources[] citation structure.

1. **Field-level evidence**: output schema `{value, confidence, method, sources:[{file, verbatim quote, location}]}`; a field without a source is unresolved and must not enter generation. Generalize the "jurisdiction clause must quote the original" red line to every field.
2. **Layered extraction**: ID/amount/date fields via OCR + rule checks (line-item sums, date logic); clause fields via LLM with mandatory quotes — never one-size-fits-all.
3. **Multi-source cross-validation** (the core replacement for manual auditing): same field agreeing across materials passes; conflicts are blockers; single-source fields are low-confidence and queue for humans; amounts get arithmetic checks.
4. **Screenshot channel**: platform blocked ≠ back to full manual — screenshot → OCR → cross-validation → humans only adjudicate conflicts; people shift from producing data to pressing the shutter and ruling on red items.
5. **The correction loop is calibration data**: every override is an (original text, corrected value) sample; per-platform/per-field error rates tune thresholds; human involvement drops from "check everything" to "red only" — that ratio is the retirement progress bar for the manual table.
6. **Isomorphic with Decision 2**: all three channels produce the same "machine-filled manual table" (with sources); the downstream audit and the b947 hardening are reused wholesale.

**Call-granularity decision (added 2026-11-15)**: structured extraction uses **whole-case context** (all materials of one case in a single call after OCR), not per-file calls — cross-file field complementarity, reconciliation disambiguation, and missing-page self-healing raise accuracy, upgrading cross-validation from post-hoc script comparison to a two-layer model-internal + script design. **Two-stage architecture**: stage one, an OCR parsing model (candidate: Baidu Unlimited-OCR-2, hosted on Qianfan at `qianfan.baidubce.com/v2`, OpenAI-compatible, roughly ¥0.02-0.04/case, 128K context, MIT) does faithful transcription only (with file-boundary markers); stage two, an extraction LLM fills JSON from the transcript against the schema and reconciliation rules (value/sources/confidence); for arithmetic fields the model only locates numbers — computation stays in code. Three preconditions: clean inputs (e5f2 gate first), importance-ordered files against middle-of-context dilution, no source no generation against hallucination. The eval must include an A/B: per-file baseline vs whole-case two-stage (field accuracy / citation accuracy / conflict detection rate).

## Key facts and field-source mapping

The client platforms are many and mutually inconsistent, but **their backends are reachable by login** (customer-authorized). Field sourcing: order id/device/serial/name/ID card/phone/contract and overdue dates/billing line items all come from platforms (~70% of fields); buyout price partially; penalty = contract clause + formula; **the jurisdiction court's only source is the contract's jurisdiction clause**.

Contract acquisition ladder (probe each platform in order; four questions per platform: where is the entry / what format / batch export possible / platform-signed or third-party e-sign):

1. Backend contract PDF download (best; feeds the OCR pipeline directly);
2. H5 preview page (browser automation renders to PDF; equivalent);
3. Third-party e-sign provider export (eQiyabo/Fadada/etc.);
4. Platform cannot export (paper/WeChat photos) → fall back to WeChat collection and archival.

**Hard dependency**: for platforms without contracts, jurisdiction falls back to statutory default (defendant's domicile), which changes the filing court — a business decision that needs its own card and must never be silently defaulted by the technical side.

## Battle plan (five steps)

1. Contract recon: run the ladder and four questions per platform; produce a tiered list;
2. Platform adapter layer: one connector per platform, unified output in the "machine-filled manual table" shape with citations (screenshot/page path) per field;
3. Formulaic reconciliation: pull billing line items, compute amounts by explicit formulas in the report; platform summary numbers become cross-checks;
4. Audit baseline switch: generated vs platform data + contract citations;
5. Sign-off loop: QA report flows through the present deliverable card; humans see only blockers and low-confidence fields.

## Alternatives considered

- **Option B (board.json status-board file)**: deferred. Its data structure is to be designed as Option C's host event structure; revive if Option A's visibility proves insufficient, reusing it directly.
- **Option C (dedicated plugin pair: qa_batch_status tool + sidebar panel)**: deferred; invest after Option A surfaces real pain points.
- **Deleting the manual table outright**: rejected. The accountability function cannot vanish through automation; it can only change form (the sign-off artifact).

## Acceptance criteria

- Contract recon done; platforms tiered by ladder level; platforms without contracts have a recorded jurisdiction decision;
- Connector output schema finalized (fields + citation structure); at least two platforms working end to end;
- After the baseline switch the manual table is a cross-check only; human involvement drops from "fill the full table up front" to "adjudicate blockers after the fact".

## Risks

- Platform risk control/anti-scraping makes connectors brittle; keep a manual fallback channel;
- Platform billing口径 may differ from litigation口径 — always recompute from line items, never trust platform totals;
- An unresolved jurisdiction decision for a contract-less platform blocks delivery of that platform's entire caseload.

## Related

- Task cards: kanban project `ai-legal-doc-assistant`, `b947` (document-batch-qa audit hardening) and `341c` (idcard-merge-pdf EXIF/batch);
- Skills: `.agents/skills/document-batch-qa` (the carrier for this proposal); `.agents/skills/ocr-auto-rename` (contract OCR dependency).
