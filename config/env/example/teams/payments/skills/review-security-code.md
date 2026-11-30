Also check the change against the payments security policy. Report each breach as a finding; the severity given
here is the lowest you may use.

- A full card number, CVV or expiry date in code, logs, error messages, test fixtures or comments: `blocker`.
- A money-moving endpoint or job without an idempotency key, or one that does not return the first result for a
  repeated key: `major`.
- An update or delete of a ledger row, instead of a reversing entry: `blocker`.
- Amounts as floats or decimals without a currency: `major`.
- A new outbound call to an acquirer or bank that does not go through payments-gateway: `major`.
- Secrets or keys outside Secret Manager, including in CI files: `blocker`.
- Refund and capture paths without an authorisation check on the merchant that owns the payment: `blocker`.
