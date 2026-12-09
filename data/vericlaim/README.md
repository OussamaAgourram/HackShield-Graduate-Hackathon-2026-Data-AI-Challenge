# VeriClaim additions to the starter data

* `policies-extra.json` - registers `POL-SYN-001`, the policy referenced by the starter demo claim
  `data/sample-claim/claim.json` (coverage "dommages collision", deductible 300 EUR). The starter
  `policies.json` does not contain it, so the demo claim could not be looked up. Effective dates
  (2026-01-01 to 2026-12-31) are our assumption, copied from `POL-SYN-AUTO-001`.
