# Deploying the pipeline on GCP: two paths

*Written with Claude from the actual deployment (17 Dec 2026), including every error hit on the way and its fix.
Edited by Konstantinos Nikopoulos.*

The pipeline is a **batch job**. It runs one month, loads the marts, writes its run log, and exits with code 0 (ok) or
1 (stopped by schema drift, a quality gate, or an unreachable store). Each scheduler alerts on that exit code.

| | Path A | Path B |
|---|---|---|
| Runs on | Compute Engine VM (Debian 12), Python venv | Cloud Run Job (container built from the `Dockerfile`) |
| Started by | `cron` on the VM | Cloud Scheduler |
| Bronze files | pulled from the GCS bucket at run time (`GCS_BUCKET` set) | same |
| Secrets | `.env` on the VM, `chmod 600` | Secret Manager, injected as environment variables |
| Failure signal | `exit=1` in `data/logs/cron.log` | failed execution in the console + alert email |

## Ground rules that saved time

- **Run every `gcloud` command in Google Cloud Shell** (the `>_` button at the top of the console). It is a Linux shell
  with `gcloud` and `git` already logged in to your project.
- **Paste one line at a time.** Multi-line pastes into Cloud Shell and SSH windows lost or queued lines.
- **Re-set the variables after Cloud Shell restarts** (it forgets them after about 20 minutes idle):
  ```bash
  PROJECT=$(gcloud config get-value project)
  REGION=northamerica-northeast1
  SA=$(gcloud projects describe $PROJECT --format='value(projectNumber)')-compute@developer.gserviceaccount.com
  ```
  `SA` is the project's default compute service account. Both the VM and the Cloud Run job run as it.
- **Never paste a connection string into a terminal, a log or a screenshot.** Put it in `.env` or Secret Manager only.

## 0. Once: bucket and bronze files

```bash
gcloud storage buckets create gs://$PROJECT-mobilite --location=$REGION
```

Upload the bronze files from your laptop. In the console, go to **Cloud Storage → Buckets → `<project>-mobilite` →
Create folder `bronze`**, open it, and use **Upload folder** for `data/bronze/bixi` and `data/bronze/weather`. The bucket
must end up with `bronze/bixi/…` (7 CSV files for the stand-in sample) and `bronze/weather/…` (20 JSON files), and
never `_mongo_fallback`.

**Atlas network access.** Atlas → **Network Access** must allow the servers. The VM's external IP and Cloud Run's
outgoing IPs change, so this project uses `0.0.0.0/0` (protected by the database user's password).

---

## Path A: Compute Engine VM + cron (no Docker)

### A1. Create the VM

```bash
gcloud services enable compute.googleapis.com
```
If the console asks "API [compute.googleapis.com] not enabled … enable?", answer **y**. It takes about a minute.

```bash
gcloud compute instances create mobilite-etl --machine-type=e2-medium --zone=$REGION-a --image-family=debian-12 --image-project=debian-cloud --scopes=storage-ro
```

The scope alone is not enough. The VM's service account also needs read access on the bucket. Without it, the run
fails with `403 … does not have storage.objects.list access`:

```bash
gcloud storage buckets add-iam-policy-binding gs://$PROJECT-mobilite --member=serviceAccount:$SA --role=roles/storage.objectViewer
```

### A2. Install the pipeline on the VM

Open an SSH window (**Compute Engine → VM instances → SSH**, or `gcloud compute ssh mobilite-etl --zone=$REGION-a`).
On the VM, one line at a time:

```bash
sudo apt-get update && sudo apt-get install -y python3-venv git
cd ~
git clone https://github.com/knikop/Sprint-2---Data-Engineer.git
cd Sprint-2---Data-Engineer
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

- GitHub no longer accepts passwords. When `git clone` asks for a password, paste a **personal access token**
  (GitHub → Settings → Developer settings → Personal access tokens, read access to the repository).
- Run `pip install` **inside** the repository folder. From `~`, it fails with "Could not open requirements file".

### A3. The `.env` on the VM

```bash
nano .env
```

Type these four lines, with your own values and no quotes:

```
MONGODB_URI=mongodb+srv://…
DATABASE_URL=postgresql+psycopg://…
GCS_BUCKET=<project-id>-mobilite
REQUIRE_REMOTE=1
```

Save with **Ctrl+O**, then **Enter**, and exit with **Ctrl+X**. Then run `chmod 600 .env`.

- `GCS_BUCKET` is the bucket **name** only (`<project-id>-mobilite`), not `gs://…` and not a URL. A wrong value fails
  with a "bucket name" error. Get the project id with `gcloud config get-value project`.
- `REQUIRE_REMOTE=1` makes an unreachable Atlas or Neon fail the run instead of silently writing to local files.

### A4. One run by hand

```bash
.venv/bin/python -m src.run_pipeline --season 2024 --month 6; echo "exit=$?"
```

Expected: `bronze store: MongoDB Atlas`, `pulled 6 bronze files from the GCS bucket`, `gold store: Neon PostgreSQL`,
`gold: {…}`, `done in …s`, `exit=0`. Result on 17 Dec: daily_rides 30, station_day 1,793, hourly_profile 24,
weather_daily 30, weather_hourly 14,683.

### A5. Schedule it with cron

```bash
crontab -e
```

Pick `nano` if asked. Paste the evidence line first (every 10 minutes), with absolute paths, because cron has no `cd`
and no `$USER`:

```cron
*/10 * * * * cd /home/<vm-user>/Sprint-2---Data-Engineer && .venv/bin/python -m src.run_pipeline --season 2024 --month 6 >> data/logs/cron.log 2>&1; echo "exit=$? $(date -Is)" >> data/logs/cron.log
```

`<vm-user>` is the name before `@` in the SSH prompt (`echo $HOME` shows the full path). Wait for the next multiple
of 10 minutes, then check it:

```bash
tail -n 20 data/logs/cron.log
```

The course version used `--season $(date +%Y) --month <last month>`. From December to April there is no BIXI month to
load, so it would fail every winter, and `%` must be escaped as `\%` in a crontab. A fixed month is used instead.

### A6. Evidence

```bash
crontab -l > ~/pathA_crontab.txt
tail -n 12 data/logs/cron.log > ~/pathA_ok.log
```

**Gated failure.** Put a file with an unknown header next to the rides files, wait for the next cron run, save the
log, then delete the file:

```bash
python3 -c "import pandas as pd; pd.DataFrame({'ride_id':[1],'started_at':['2024-06-01 08:00']}).to_csv('data/bronze/bixi/000_fake_newformat_2024.csv', index=False)"
```
After the next run:
```bash
tail -n 5 data/logs/cron.log > ~/pathA_failed.log
rm data/bronze/bixi/000_fake_newformat_2024.csv
```

The log must show `PIPELINE STOPPED: 000_fake_newformat_2024.csv: header ['ride_id', 'started_at'] matches no
registered era …` and `exit=1`. Trim the file so it holds only the failed run.

**Idempotency.** Compare two ok runs of the same month: the `gold: {…}` counts in `cron.log` and the Neon query in
[Idempotency check](#idempotency-check-both-paths) must be identical. Save as `pathA_idempotency.txt`.

To download a file, click the gear (⚙) or **Download file** in the SSH window, give its full path
(`/home/<vm-user>/pathA_ok.log`), then copy it into `docs/deploy_evidence/`.

### A7. Back to monthly, then stop the VM

`crontab -e` again. Replace the `*/10` line with the monthly line (06:15 UTC on the 1st):

```cron
15 6 1 * * cd /home/<vm-user>/Sprint-2---Data-Engineer && .venv/bin/python -m src.run_pipeline --season 2024 --month 6 >> data/logs/cron.log 2>&1; echo "exit=$? $(date -Is)" >> data/logs/cron.log
```

Then, from Cloud Shell, stop the VM so it stops billing (start it again with `start` when needed):

```bash
gcloud compute instances stop mobilite-etl --zone=$REGION-a
```

---

## Path B: Cloud Run Job + Cloud Scheduler (Docker)

### B1. APIs, code and secrets

```bash
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com cloudscheduler.googleapis.com monitoring.googleapis.com
```

Get the code into Cloud Shell (paste a personal access token as the password):

```bash
cd ~ && git clone https://github.com/knikop/Sprint-2---Data-Engineer.git
cd ~/Sprint-2---Data-Engineer && git pull
```

**Secrets.** Create them in the console so the values never appear in a terminal. Go to **Security → Secret Manager →
Create secret**:

| Name | Secret value |
|---|---|
| `mobilite-mongo` | the full `MONGODB_URI` (`mongodb+srv://…`) |
| `mobilite-pg` | the full `DATABASE_URL` (`postgresql+psycopg://…`) |

Paste only the value, without `MONGODB_URI=` and without quotes. Leave the other options at their defaults.

Let the service account read them:

```bash
gcloud secrets add-iam-policy-binding mobilite-mongo --member=serviceAccount:$SA --role=roles/secretmanager.secretAccessor
gcloud secrets add-iam-policy-binding mobilite-pg --member=serviceAccount:$SA --role=roles/secretmanager.secretAccessor
```

### B2. Build permissions (needed before the first deploy)

`gcloud run jobs deploy --source .` builds the image with Cloud Build, **as the default compute service account**. On
a new project, that account cannot read the uploaded source, and the first deploy fails with:
`PERMISSION_DENIED: Build failed because the default service account is missing required IAM permissions`.
Grant it the build roles once, then wait 1–2 minutes:

```bash
gcloud projects add-iam-policy-binding $PROJECT --member=serviceAccount:$SA --role=roles/cloudbuild.builds.builder --condition=None
gcloud projects add-iam-policy-binding $PROJECT --member=serviceAccount:$SA --role=roles/artifactregistry.writer --condition=None
gcloud projects add-iam-policy-binding $PROJECT --member=serviceAccount:$SA --role=roles/logging.logWriter --condition=None
```

Each command prints the whole policy, which is normal. The bucket read access from step A1 is also needed here.

### B3. Deploy and run once

From the repository folder in Cloud Shell:

```bash
time gcloud run jobs deploy mobilite-etl --source . --region $REGION --set-secrets MONGODB_URI=mobilite-mongo:latest,DATABASE_URL=mobilite-pg:latest --set-env-vars GCS_BUCKET=$PROJECT-mobilite,REQUIRE_REMOTE=1 --args="--season,2024,--month,6" --task-timeout=30m --memory=2Gi --max-retries=1
```

`time` measures the redeploy time for the comparison table: **2 min 56 s** on 17 Dec. Then:

```bash
gcloud run jobs execute mobilite-etl --region $REGION --wait
```

Expected: `Execution [mobilite-etl-xxxxx] has successfully completed`. Save its log in time order:

```bash
gcloud logging read 'resource.type="cloud_run_job" AND resource.labels.job_name="mobilite-etl"' --freshness=1h --order=asc --limit 200 --format='value(textPayload)' > pathB_ok.log
tail -n 30 pathB_ok.log
```

It must show `bronze store: MongoDB Atlas`, `pulled 6 bronze files from the GCS bucket`, `gold store: Neon PostgreSQL`,
the same `gold: {…}` counts as Path A, `done in 11.6s` and `Container called exit(0)`.

### B4. Schedule it

```bash
gcloud run jobs add-iam-policy-binding mobilite-etl --region $REGION --member=serviceAccount:$SA --role=roles/run.invoker
gcloud scheduler jobs create http mobilite-etl-monthly --location $REGION --schedule="15 6 1 * *" --time-zone="America/Toronto" --uri="https://$REGION-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/$PROJECT/jobs/mobilite-etl:run" --http-method POST --oauth-service-account-email $SA
```

Fire it once now instead of waiting for the 1st, then check that a new execution appeared:

```bash
gcloud scheduler jobs run mobilite-etl-monthly --location $REGION
gcloud run jobs executions list --job mobilite-etl --region $REGION
gcloud scheduler jobs describe mobilite-etl-monthly --location $REGION > pathB_scheduler.yaml
```

Executions started by the scheduler show the service account under `RUN BY`. The manual run shows your own account.

Save the list with your email address masked:

```bash
gcloud run jobs executions list --job mobilite-etl --region $REGION | sed 's/[A-Za-z0-9._%+-]*@gmail\.com/<my account>/' > pathB_executions.txt
```

**Idempotency.** Three executions of 2024-06 (one manual, two by the scheduler) left the same counts in Neon. Run the
[Neon query](#idempotency-check-both-paths) and save it as `pathB_idempotency.txt`. `ops.dq_results` grows by 2 rows
per run (117 → 119 → 121), which is expected, because it is the audit log.

### B5. Gated failure

```bash
python3 -c "import pandas as pd; pd.DataFrame({'ride_id':[1],'started_at':['2024-06-01 08:00']}).to_csv('000_fake_newformat_2024.csv', index=False)"
gcloud storage cp 000_fake_newformat_2024.csv gs://$PROJECT-mobilite/bronze/bixi/
gcloud scheduler jobs run mobilite-etl-monthly --location $REGION
```

Wait about 2 minutes. With `--max-retries=1`, the failed task runs twice. Then:

```bash
gcloud run jobs executions list --job mobilite-etl --region $REGION --limit 2
```

The newest execution shows `X` and `COMPLETE: 0 / 1`. Save only that execution's log (replace `xxxxx` with its name):

```bash
gcloud logging read 'resource.type="cloud_run_job" AND labels."run.googleapis.com/execution_name"="mobilite-etl-xxxxx"' --order=asc --limit 100 --format='value(textPayload)' > pathB_failed.log
```

It shows `pulled 7 bronze files`, `PIPELINE STOPPED: 000_fake_newformat_2024.csv: header … matches no registered era`
and `Container called exit(1)`, twice. **Remove the fake file**, or every scheduled run fails:

```bash
gcloud storage rm gs://$PROJECT-mobilite/bronze/bixi/000_fake_newformat_2024.csv
```

### B6. Alert on failed executions

Console → **Monitoring → Alerting → Create policy**:

1. **Select a metric**: Cloud Run Job → Job → **Completed Executions**
   (`run.googleapis.com/job/completed_execution_count`), then **Apply**.
2. **Add filter**: `result = failed`.
3. **Transform data**: rolling window 5 min, function **sum**. Then **Next**.
4. **Configure trigger**: Threshold, any time series violates, **Above threshold**, value **0**. Then **Next**.
5. **Notifications**: Notification channels → **Manage notification channels** → Email → **Add new**: your email, display
   name `mobilite-alert`. Back in the first tab, refresh the list and tick `mobilite-alert`.
6. Name the policy `mobilite-etl failed`, then **Create policy**.

Screenshot the policy page as `pathB_alert_policy.png`. The alert only fires for failures **after** the policy exists,
so repeat B5 once (upload the fake file, fire the scheduler, wait about 3 minutes, remove the file). Within about
5–10 minutes, the email "Cloud Run Job - Completed Executions is above threshold of 0 … result: failed" arrives.
Screenshot it as `pathB_incident.png`, with no email address visible.

### B7. Download the evidence from Cloud Shell

```bash
zip pathB_evidence.zip pathB_ok.log pathB_failed.log pathB_scheduler.yaml pathB_executions.txt
cloudshell download pathB_evidence.zip
```

Or use **⋮ (More) → Download** in Cloud Shell and give the path. Unzip it into `docs/deploy_evidence/`. Closing Cloud
Shell stops nothing: the job, the scheduler and the alert keep working.

---

## Idempotency check (both paths)

Run the same month twice. In the Neon SQL Editor, before and after:

```sql
SELECT 'daily_rides' AS mart, count(*) AS n, sum(rides) AS total FROM gold.daily_rides WHERE season = 2024 AND month = 6
UNION ALL SELECT 'station_day', count(*), sum(departures) FROM gold.station_day WHERE season = 2024 AND month = 6
UNION ALL SELECT 'hourly_profile', count(*), sum(rides) FROM gold.hourly_profile WHERE season = 2024
UNION ALL SELECT 'weather_hourly', count(*), count(DISTINCT ts) FROM gold.weather_hourly;
```

Result on 17 Dec, after 2 runs on Path A and 3 on Path B: 30 / 5,168 · 1,793 / 5,168 · 24 / 25,477 · 14,683 / 14,683,
the same as after one run. Gold rewrites each (season, month) with delete-insert, and `weather_hourly` is upserted on `ts`.

## Troubleshooting: every error hit during the deployment

| Symptom | Cause | Fix |
|---|---|---|
| `API [compute.googleapis.com] not enabled … enable?` | new project | answer `y` (or `gcloud services enable compute.googleapis.com`) |
| `git clone`: "Password authentication is not supported" | GitHub needs a token | paste a personal access token as the password |
| `git clone https://github.com/<you>/…` fails | the placeholder was pasted literally | use the real `knikop/Sprint-2---Data-Engineer` URL |
| `Could not open requirements file` | `pip install` run from `~` | `cd Sprint-2---Data-Engineer` first |
| GCS error about the bucket name | `GCS_BUCKET` was not a bare bucket name | `GCS_BUCKET=<project-id>-mobilite`, no `gs://` |
| `403 … storage.objects.list` | the VM's service account cannot read the bucket | `roles/storage.objectViewer` on the bucket (A1) |
| `DefaultCredentialsError` on the laptop | `GCS_BUCKET` set in the laptop's `.env` | blank `GCS_BUCKET=` outside GCP, or sample files from the bucket would mix with local files |
| `PERMISSION_DENIED: Build failed because the default service account is missing required IAM permissions` | Cloud Build runs as the compute service account | the three roles in B2, wait 1–2 min, deploy again |
| Pasted lines missing or run out of order | multi-line paste into Cloud Shell / SSH | paste one line at a time |
| Scheduled runs fail after the gated-failure test | fake file left in the bucket or on the VM | `gcloud storage rm …/000_fake_newformat_2024.csv` (or `rm` on the VM) |
