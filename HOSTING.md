# Put SQL for Everybody online for free

Hosting is free on the options below. The only thing that can cost money is the language model, and the recommended setup
avoids even that: **every visitor brings their own API key**, so your site costs you nothing to run.

Everything here is a plan I could not run from my side: I have not deployed this app to any host. Platform screens and free-tier
limits change, so treat button names as approximate and check each platform's current documentation.

## 0. Pick one path

| | Streamlit Community Cloud | Hugging Face Spaces (Docker) |
|---|---|---|
| Connected to git, redeploys on push | **Yes, straight from GitHub** | Yes, from a git push to the Space |
| Setup effort | Lowest: about 5 minutes | A bit more: a Docker build |
| Memory on the free tier | Small (about 1 GB, check current docs) | Larger (about 16 GB, check current docs) |
| Good for | A demo link for your resume | Bigger uploads, heavier use |

If you only want a link to share: **use Streamlit Community Cloud** (section 2). If uploads are large or the app runs out of memory: Hugging Face Spaces (section 3).

## 1. Before you deploy (15 minutes, on your machine)

```bash
pip install -r requirements-dev.txt
pytest                                   # should be green; this also checks DuckDB and MCP on your machine
streamlit run streamlit_app.py           # try: sample data, then "My own file" with a CSV and an Excel file
```

If something fails here, fix it here. It is much easier than debugging on a host. Then push to GitHub:

```bash
# New repo:
cd sql-for-everybody
git init -b main
git add .
git status                               # CHECK: .env and .streamlit/secrets.toml must NOT be listed
git commit -m "SQL for Everybody"
git remote add origin https://github.com/<your-username>/sql-for-everybody.git
git push -u origin main

# Already have the older DataPilot repo? Copy the new files over it instead of starting again:
rsync -av --exclude .git --exclude outputs --exclude chroma_data --exclude TESTING.md ./sql-for-everybody/ ./your-existing-repo/
cd your-existing-repo && git status && git add . && git commit -m "SQL for Everybody: uploads, charts on request, new design" && git push
```

## 2. Streamlit Community Cloud (recommended)

1. Go to **share.streamlit.io** and sign in with GitHub. Allow access to the repository.
2. Click **Create app** and choose to deploy from an existing GitHub repository.
3. Fill in: **Repository** = your repo, **Branch** = `main`, **Main file path** = `streamlit_app.py`.
4. Open **Advanced settings**:
   - **Python version**: 3.11 (3.12 should also work).
   - **Secrets**: paste the block below (it is also in `.streamlit/secrets.toml.example`).
   - Optionally choose a custom subdomain, for example `sql-for-everybody` for `sql-for-everybody.streamlit.app`.
5. Click **Deploy**. The first build installs `requirements.txt` and takes a few minutes. Watch the log.

Secrets for the free, no-cost-to-you setup:

```toml
DATAPILOT_REQUIRE_USER_KEY = "1"
DATAPILOT_MEMORY_BACKEND = "keyword"
DATAPILOT_MAX_UPLOAD_MB = "5"
DATAPILOT_MAX_UPLOAD_ROWS = "50000"
```

`REQUIRE_USER_KEY` means the site never uses any key of yours; visitors paste their own OpenAI or NVIDIA key in the sidebar.
The two upload limits keep a free small-memory host from being overwhelmed by one big file.

**Updating the site later:** edit, commit, `git push`. Streamlit Community Cloud redeploys the app from the branch automatically.
To roll back, `git revert` the bad commit and push. Use **Manage app** (bottom right of your app) for logs and **Reboot app**.

Free-tier realities: apps go to sleep after a period without visitors and wake when someone opens the link (a short delay);
memory is limited, which is why the upload limits above are set low; the repository must be reachable by Streamlit
(a public repo is simplest; check their current rules for private repos).

## 3. Hugging Face Spaces (Docker), if you need more memory

1. Create an account at **huggingface.co**, then **New Space**: choose the **Docker** SDK, a blank template, and the free **CPU** hardware.
2. Add this block to the very top of `README.md` (Spaces reads it; GitHub will show it as a small table, which is harmless):

   ```yaml
   ---
   title: SQL for Everybody
   sdk: docker
   app_port: 8080
   ---
   ```
3. Push the code to the Space (a second git remote):

   ```bash
   git remote add space https://huggingface.co/spaces/<your-username>/sql-for-everybody
   git push space main
   ```
4. In the Space: **Settings > Variables and secrets**. The Dockerfile already sets `DATAPILOT_REQUIRE_USER_KEY=1` and keyword memory.
   Add `DATAPILOT_MAX_UPLOAD_MB` and `DATAPILOT_MAX_UPLOAD_ROWS` as variables if you want different limits.
5. If file upload fails with a 403 error inside the Space (a known issue with Streamlit inside the Spaces frame), add
   `--server.enableXsrfProtection=false` to the `CMD` line of the `Dockerfile` and push again.

Every `git push space main` rebuilds the Space. Free Spaces may sleep when idle.

## 4. Google Cloud Run (optional)

It has a free monthly allowance but needs a billing account and a card. Steps are in `DEPLOY.md`. Choose this only if you
already use Google Cloud; the two options above need no card.

## 5. If you want the site to provide the model (you pay)

Only do this if you accept the cost. In the secrets, instead of the block above:

```toml
DATAPILOT_REQUIRE_USER_KEY = "0"
LLM_PROVIDER = "nvidia"          # or "openai"
NVIDIA_API_KEY = "nvapi-..."
NVIDIA_MODEL = "<check NVIDIA's current model list; names change>"
MAX_SPEND_USD = "1"
RATE_LIMIT_SESSION_PER_MIN = "4"
RATE_LIMIT_GLOBAL_PER_MIN = "12"
```

NVIDIA's API catalog gives free development credits and OpenAI is pay-as-you-go with cents per question; check both current terms.
The app enforces a soft spending cap (it can overshoot by one question) and rate limits, but a provider-side budget is the real
hard stop. Visitors can still choose **Use my own API key** to bypass the shared limits.

## 6. Check it after deploying (10 minutes)

1. Open the link. You should see the graph-paper page titled **SQL for Everybody**.
2. Switch the sidebar to **My own file**. With `REQUIRE_USER_KEY` on, it asks for an API key: paste yours, then pick **Sample data** and ask
   "What is the total revenue across all sales?". Expect an answer card with a **Checked** stamp.
3. Ask "Show total sales by region". Expect the answer first, then "This result can be shown as a bar chart. Would you like to see it?"
   and a button. The chart appears only after you click.
4. Upload a small CSV, then an Excel file with two sheets (you should be asked which sheet). Ask a question about each.
5. Ask "What is our profit margin?" on the sales sample. Expect **Couldn't answer** with an honest explanation, not an invented number.
6. Try a file over the size limit and a `.exe`. Both should give a plain-language message, not an error screen.
7. Open the app on your phone.

## 7. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Build fails with "No matching distribution" or a version error | Read the log line. Check `requirements.txt`; the `mcp` package must stay `<2.0.0`. |
| `ModuleNotFoundError: No module named 'app'` | The main file path must be `streamlit_app.py` at the repository root. |
| Page loads but every question says "needs your own API key" | Expected with `REQUIRE_USER_KEY=1`. Paste a key in the sidebar. |
| "Something went wrong ... DuckDB" or a tool error on the first question | Open the logs. This is the part I could not run: tell me the error text. |
| Upload gives a 403 (Hugging Face) | See step 5 of section 3. |
| The app restarts or shows "out of memory" | Lower `DATAPILOT_MAX_UPLOAD_MB` and `DATAPILOT_MAX_UPLOAD_ROWS`, or move to Hugging Face Spaces. |
| Fonts look plain | The page loads its fonts from Google Fonts. If blocked, it falls back to Georgia and a system font; everything still works. |
| Buttons or inputs do not look like the design | Streamlit changed its markup. The selectors are in `app/ui_theme.py` (`THEME_CSS`); inspect the element in your browser and adjust. |

## 8. Safety and privacy for a public site

- Never commit `.env` or `.streamlit/secrets.toml` (both are in `.gitignore`). Put secrets only in the host's Secrets box.
- Keep `DATAPILOT_REQUIRE_USER_KEY = "1"` unless you really want to pay for visitors' questions.
- A visitor's question, the column names and the result rows go to the model provider whose key they use. The sidebar says so; keep that text.
- Uploaded files live in a private temp folder, are opened read-only, expire after an hour (`DATAPILOT_UPLOAD_TTL_S`) and are deleted when replaced.
  Nothing from an upload is written to the trace folder. Free hosts have temporary disks, so nothing survives a restart anyway.
- Only SELECT queries run. The guardrail layers and their measured results are in `README.md`; that evidence is self-authored,
  so do not promise visitors "unhackable". Do not advertise the site for confidential data.
