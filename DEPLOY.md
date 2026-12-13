> **Start with `HOSTING.md`.** It covers free hosting from GitHub (Streamlit Community Cloud, Hugging Face Spaces). This file keeps the
> Google Cloud Run notes. The Dockerfile now uses the lean `requirements.txt`, bring-your-own-key mode and keyword memory by default.

# Deploying to Google Cloud Run (UNTESTED template)

I could not run Docker or GCP from where I wrote this. Treat every command as a starting point and verify. If cost or time
gets tight: record a demo video and delete the Cloud Run wording from the resume.

Ollama cannot run on Cloud Run, so the container uses an API provider. Cost exposure is the main risk: keep **max-instances low**,
keep `MAX_SPEND_USD` low, rely on the in-app rate limits, and set a budget alert. Note that GCP budget alerts **notify, they do not
stop spending**; the app's own spending cap and rate limits are what actually limit cost.

```bash
PROJECT=your-project; REGION=asia-south1
gcloud config set project $PROJECT
gcloud services enable run.googleapis.com secretmanager.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com

# secrets (never in the image or the repo)
printf %s "$OPENAI_API_KEY" | gcloud secrets create openai-api-key --data-file=-

gcloud run deploy datapilot --source . --region $REGION \
  --max-instances 2 --min-instances 0 --concurrency 4 --cpu 1 --memory 2Gi --timeout 300 \
  --set-env-vars LLM_PROVIDER=openai,OPENAI_MODEL=gpt-4o-mini,MAX_SPEND_USD=3,RATE_LIMIT_SESSION_PER_MIN=5,RATE_LIMIT_GLOBAL_PER_MIN=20 \
  --set-secrets OPENAI_API_KEY=openai-api-key:latest
# the service account needs roles/secretmanager.secretAccessor on that secret
```
Public access (`--allow-unauthenticated`) exposes a paid API to the internet; prefer authenticated access, or accept the risk only
with the caps above. For the NVIDIA provider use `LLM_PROVIDER=nvidia`, secret `NVIDIA_API_KEY`, and verify `NVIDIA_MODEL` / `NVIDIA_BASE_URL`.

Budget alert (console: Billing > Budgets & alerts) at a low amount with 50/90/100% thresholds.

Notes: the image bakes in the datasets, the read-only DuckDB files and the embedding model + Chroma collections (the Docker build needs
network). The spend ledger is a file inside the instance, so it resets on cold start - per-instance cap, not a global one.
Langfuse is intentionally not part of the deployment; the resume should only claim the JSON tracing.
