Payments designs also answer, under Security and privacy or Design:

- **PCI scope.** Does the change touch card data, or a system that does? If so, which data, where it is stored, and
  how it stays tokenised.
- **Idempotency.** For every operation that moves money: its idempotency key, how long keys are kept, and what a
  repeated request returns.
- **Ledger.** The ledger entries each flow writes, as a table of account, debit and credit; how a failure part way
  is reversed.
- **Reconciliation.** How the change shows up in the daily settlement reconciliation, and what an operator sees if
  it does not match.
- **APIs.** Follow the payments API standards: resources in plural nouns, amounts as `amount_minor` and
  `currency`, errors as `{code, message, retryable}`, and a new version for any breaking change.
