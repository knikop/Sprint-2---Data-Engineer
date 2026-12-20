# Deployment evidence

Collected with the commands in [`../deploy_guide.md`](../deploy_guide.md). 

| File | What it proves | Status |
|---|---|---|
| `pathA_crontab.txt` | Path A schedule (`crontab -l`) | ✓ |
| `pathA_ok.log` | A scheduled run on the VM: `MongoDB Atlas`, `Neon PostgreSQL`, `gold: {…}`, `done in`, `exit=0` | ✓ |
| `pathA_failed.log` | The fake-header file stops the scheduled run: `PIPELINE STOPPED`, `exit=1` | ✓ |
| `pathA_idempotency.txt` | Same counts before and after two scheduled runs | ✓ |
| `pathB_scheduler.yaml` | Cloud Scheduler job (`gcloud scheduler jobs describe`) | ✓ |
| `pathB_ok.log` | A Cloud Run execution: `pulled … bronze files`, `MongoDB Atlas`, `Neon PostgreSQL`, `done in` | ✓ |
| `pathB_failed.log` | The fake-header file: `PIPELINE STOPPED`, execution marked failed | ✓ |
| `pathB_idempotency.txt` | Same counts before and after two executions | ✓ |
| `pathB_executions.txt` | Executions list: manual run, scheduler runs, failed run | ✓ |
| `pathB_alert_policy.png`, `pathB_incident.png` | Alert policy on failed executions and the incident it opened | ✓ |
| `atlas_collections.png` | Atlas collections (no connection string visible) | ☐ |
| `real_data/real_2021.log`, `real_2023.log`, `real_2024.log` | Real seasons: rows per file, times, `exit=0` | ✓ |
| `real_data/real_2023_gate_failed.log` | The first 2023 run, stopped by the not-null gate on rides with no start station (real defect) | ✓ |
| `real_data/real_drift_2021_2023.log`, `real_drift_2023_2024.log` | Drift reports on real data | ✓ |

## Comparison table

*AI-assisted using Claude. Using data and logs gathered during the deployment session*

| | Path A (VM + cron) | Path B (Cloud Run Job + Scheduler) |
|---|---|---|
| Steps done by hand | 9: enable Compute API, create VM, SSH, install packages, `git clone` with a GitHub token, venv + `pip install`, write `.env`, grant the VM bucket read access, `crontab -e` | 9: enable APIs, 2 secrets, secret access for the service account, Cloud Build roles for the service account (the first deploy failed without them), deploy, `run.invoker`, Cloud Scheduler job, alert policy |
| Time to redeploy after a code change | SSH, `git pull`, `pip install` if requirements changed: about 1–2 min (not timed) | `gcloud run jobs deploy --source .`: 2 min 56 s (measured with `time`) |
| Run time, one month (2024-06 sample) | 12.0 s | 11.0–11.6 s |
| What runs when idle, and the cost | the whole VM, billed per hour while it is on (e2-medium ≈ 25–27 USD/month if left running; stopped after the tests) | nothing; billed per execution of about 11 s |
| Where the secrets live | `.env` on the VM disk | Secret Manager, injected as environment variables at run time, not in the image |
| How you learn a run failed | only by reading `data/logs/cron.log` (`exit=1`) | the execution shows ✗ in the console, and the alert policy emailed within minutes (`pathB_incident.png`) |
| Retries | none: cron waits for next month | `--max-retries=1`: the failed task ran twice, both stopped at the gate |
| What breaks if the host's Python changes | the venv (an OS upgrade can break it) | nothing: the image pins `python:3.12-slim` |
| My choice for the City, and why | | **Path B.** It costs nothing between monthly runs, keeps the connection strings out of any disk, tells someone when a run fails, and is rebuilt from the repo in under 3 minutes. Path A is simpler to debug by hand, but a forgotten VM costs money every hour and a failed run goes unnoticed. |