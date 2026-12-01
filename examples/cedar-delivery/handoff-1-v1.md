# Cedar invoice integration

Handoff H-1 · C-1 · v1 · schema 1

[Open the accepted agreement](http://127.0.0.1:8000/w/1/handoffs/1/versions/1/)

- Account: Cedar Retail
- Account ID: 1
- Opportunity reference: NORTH-017
- Owner: Maya
- Implementation lead: Daniel
- Customer reviewer: Priya

## Customer outcome · O-1

Cedar Retail receives the invoices it needs for daily reconciliation.

## Scope

### R-17 · Invoice delivery frequency and volume

- Decision: In scope
- Rationale: The clarified SOW commits Northline to a nightly export of up to 500 invoices.
- Owner: Maya

#### AC-17 · Nightly invoice reconciliation

- Operating conditions: Stage 500 representative invoices by 01:00 UTC.
- Verification procedure: Run the nightly export and compare source and destination invoice IDs.
- Pass condition: All 500 unique IDs appear exactly once by 02:00 UTC and totals match.
- Verification owner: Daniel

#### N-1 · Exclusion

- Description: Near-real-time invoice sync is excluded from delivery.
- Status: Recorded

#### N-2 · Dependency

- Description: Cedar provides representative invoice data.
- Status: Open
- Owner: Priya
- Action: Provide representative invoices to Daniel.
- Due point: Before user acceptance testing
- Consequence: Verification cannot start until the data arrive.

#### Evidence references

- S-1/REV-1 · Contradicts: Reference only
- S-2/REV-2 · Qualifies: Reference only
- S-3/REV-4 · Supports: Reference only
- S-4/REV-5 · Supports: Nightly export of up to 500 invoices. Near-real-time sync is excluded.

## POC dispositions

### POC-2

- Criterion: AC-17

## Go-live definition · GL-1

Go live after Cedar supplies the representative data and AC-17 passes.

- Criteria: AC-17
- Dependencies: N-2

## Approval receipts

- D-1 · Approved for delivery · Daniel · 2026-12-01T05:44:05.341960+00:00 · C-1
- D-2 · Acknowledged in full · Priya · 2026-12-01T05:44:05.469392+00:00 · C-1
