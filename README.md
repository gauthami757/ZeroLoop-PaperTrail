# PaperTrail (ZeroLoop)

An autonomous bill, renewal, and contract governance system built for Life Admin workflows.

**End-to-End Pipeline:**  
`Document -> Security -> Analysis -> Evidence -> Action Draft -> Human Approval -> Audit`

PaperTrail inspects incoming bills, renewals, and notices (`.txt`, `.json`, and multi-page `.pdf`), neutralizes prompt injections, checks vendor history and arithmetic rules, attaches source evidence to every flag, and prepares human-reviewable action packages in `outbox/` without ever sending emails or initiating payments automatically.

---

## Key Capabilities

- **Payment Fraud & Invoice Integrity:** Flags changed payment account/QR references (`PAYMENT_DETAILS_CHANGED`), line-item/tax mismatches (`ARITHMETIC_MISMATCH`), duplicate invoice numbers even across renamed files (`DUPLICATE_INVOICE`), price jumps (`PRICE_HIKE`), negative amounts, missing due dates, and malformed currencies.
- **Multi-Page PDF Support:** Extracts text page-by-page, splits multi-invoice PDFs into separate items, and flags low-text/scanned PDFs (`SCANNED_PDF_OCR_REQUIRED`).
- **Prompt Injection Defense & Secret Redaction:** Strips instruction-hijacking patterns from untrusted documents before drafting responses and masks long sensitive numeric strings.
- **Evidence-Linked Action Drafts:** Links every anomaly flag to the relevant field, page number, and source snippet inside `outbox/` drafts and `traces/` JSON files.
- **Human-in-the-Loop Gate & Kill Switch:** Outbound actions stay `PENDING_HUMAN_APPROVAL` until reviewed in the Web UI or CLI (`--review`). Creating a `STOP` file (or clicking **Arm Kill Switch** in the dashboard) halts execution immediately.
- **Tamper-Evident Audit Chain:** Records lifecycle events (`DOCUMENT_RECEIVED`, `ANOMALY_DETECTED`, `HUMAN_DECISION_RECORDED`, `PROCESSING_INTERRUPTED`, `CASE_RESUMED`) in an append-only SQLite `audit_events` table protected by SHA-256 hash chaining and `UPDATE`/`DELETE` database triggers.

---

## Quick Start (Offline Mock Mode — No API Key Required)

1. **Clone and enter the repository:**
   ```bash
   git clone [https://github.com/gauthami757/ZeroLoop-PaperTrail.git](https://github.com/gauthami757/ZeroLoop-PaperTrail.git)
   cd ZeroLoop-PaperTrail
