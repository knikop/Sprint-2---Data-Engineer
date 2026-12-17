# Deployment evidence

Collected with the commands in [`../deploy_guide.md`](../deploy_guide.md). **Before committing, open every file and
check that no connection string, password or API key appears in it.**

| File | What it proves | Status |
|---|---|---|
| `pathA_crontab.txt` | Path A schedule (`crontab -l`) | ☐ |
| `pathA_ok.log` | A scheduled run on the VM: `MongoDB Atlas`, `Neon PostgreSQL`, `gold: {…}`, `done in`, `exit=0` | ☐ |
| `pathA_failed.log` | The fake-header file stops the scheduled run: `PIPELINE STOPPED`, `exit=1` | ☐ |
| `pathA_idempotency.txt` | Same counts before and after two scheduled runs | ☐ |
| `pathB_scheduler.yaml` | Cloud Scheduler job (`gcloud scheduler jobs describe`) | ☐ |
| `pathB_ok.log` | A Cloud Run execution: `pulled … bronze files`, `MongoDB Atlas`, `Neon PostgreSQL`, `done in` | ☐ |
| `pathB_failed.log` | The fake-header file: `PIPELINE STOPPED`, execution marked failed | ☐ |
| `pathB_idempotency.txt` | Same counts before and after two executions | ☐ |
| `pathB_alert_policy.png`, `pathB_incident.png` | Alert policy on failed executions and the incident it opened | ☐ |
| `atlas_collections.png` | Atlas collections (no connection string visible) | ☐ |
| `real_data/real_2021.log`, `real_2023.log`, `real_2024.log` | Real seasons: rows per file, times, `exit=0` | ☐ |
| `real_data/real_drift_2021_2023.log`, `real_drift_2023_2024.log` | Drift reports on real data | ☐ |

