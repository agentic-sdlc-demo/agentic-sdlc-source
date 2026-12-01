# sdlc_logging

Structured JSON logging for every service, in the format Cloud Logging reads from stdout, and audit records
([Observability](../../spec/components/observability.md), [Audit Log](../../spec/components/audit-log.md);
NFR-AUD-001, NFR-AUD-002).

```mermaid
flowchart LR
  S[Service code] -- "logging.getLogger(...)" --> F[JSON formatter<br/>severity, message, service, fields]
  S -- "audit(event, **fields)" --> A[log_type: sdlc_audit]
  F & A --> O[stdout] --> CL[(Cloud Logging)]
```

- `configure_logging(service)`: one JSON object per line on stdout, with `service` on every entry.
- `audit(event, **fields)`: an audit record tagged `log_type: sdlc_audit`, so one filter selects every audit record.
  Never pass tokens, secrets or tool argument values.

| Variable | Default | Meaning |
|---|---|---|
| `LOG_LEVEL` | `INFO` | Minimum level written |

Query audit records: `gcloud logging read 'jsonPayload.log_type="sdlc_audit"' --freshness 1h`.

## Build and test

```sh
cd libs/sdlc_logging && uv run pytest
```

A library of the uv workspace: not deployed on its own. It ships inside the images (and engines) of the components
that depend on it, so a change here needs those rebuilt and redeployed: every Python service and job.
