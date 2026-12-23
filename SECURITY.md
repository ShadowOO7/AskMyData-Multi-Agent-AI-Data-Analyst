# Running AskMyData privately

Streamlit opens without sign-in by default. Public sessions cannot select PostgreSQL. Anyone with access can use configured model credits. Set spending caps and gateway rate limits before sharing. Set ASKMYDATA_PRIVATE=true to enable private UI roles. API authentication always applies.

Keep the services on loopback. Restart after configuration changes. On a fresh installation, run `python -m app.security` from the project root to create a mode-0600 .env. Existing files are never overwritten. Store independent random tokens in a password manager and rotate them by editing .env and restarting both processes. Do not send credentials to the model.

| Environment variable | Scope |
| --- | --- |
| ASKMYDATA_UI_TOKEN | Sample and uploads in Streamlit |
| ASKMYDATA_POSTGRES_TOKEN | Streamlit with access to the entire configured PostgreSQL view |
| ASKMYDATA_API_TOKEN | Bearer token for POST /ask on sample data |

These are shared role tokens. Missing credentials or tokens shorter than 32 characters fail closed. Use a restricted read-only database account. The health endpoint is public. Use private networking, TLS, an identity-aware proxy, gateway request limits and independent tenant isolation before exposing the service outside a trusted machine.

Idle UI sessions expire after 30 minutes, checked each minute while connected and on interaction. Disconnected session retention is set to 60 seconds. History keeps eight turns. Sign out to clear the session. Browser downloads, previous CLI traces and files already on disk remain. The application keeps one prepared export at a time. Analysis admission is limited to two concurrent workers and 12 requests per minute per process. Upload admission shares those slots and has a separate six-per-minute limit. Login attempts are limited globally within each process. Multiple replicas require a shared limiter. Streamlit receives uploads before application checks. The parser worker has a 20-second timeout per file and a Linux address-space limit. It is not a complete sandbox.

Model requests may include questions, schema, generated queries and follow-up context. Custom table summaries are computed locally. Use local models only for sensitive data and verify the model server's own egress settings. API remote access requires ALLOW_REMOTE_MODEL=true. The UI allows visitors to select OpenAI or NVIDIA directly and overrides the CLI setting. Langfuse callbacks require ALLOW_EXTERNAL_TRACING=true and credentials. Keep other SDK tracing disabled. CLI logs retain operational metrics only. Review generated queries before relying on results.

## Dependency checks

Runtime pins are in requirements.lock. Regenerate with the uv command at its top. Run `pip-audit -r requirements.lock --no-deps --disable-pip` after changes. The audit checks the pinned runtime separately from functional tests. The current audit reports Pillow 13.0.0 CVE-2026-137940 with no fix version listed. The affected ImageMath operation is outside the CSV and XLSX workflow. Keep image inputs disabled, monitor for a fixed release and rescan before deployment. CI publishes the complete scan and warns on this specific advisory while there is no fixed version. Other findings and an available fix block the audit job.
