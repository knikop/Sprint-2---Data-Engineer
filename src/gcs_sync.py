"""
gcs_sync.py — copy one season's bronze files from gs://<GCS_BUCKET>/bronze/ to data/bronze/.

Used by Path B (Cloud Run Job): the container's disk starts empty and data/ is not in the image.
Only the season asked for is downloaded, because Cloud Run's disk lives in memory.
Station files (Stations_2019.csv) and weather files (open-meteo_2024-06.json) carry the year in
their names, so the season filter keeps them.

    gcloud storage cp -r data/bronze gs://<bucket>/       # once, from your machine

AI-assisted (Claude) — reviewed and adapted by Konstantinos Nikopoulos
"""
from __future__ import annotations

from . import config


def pull_bronze(season: int | None = None) -> int:
    from google.cloud import storage   # imported here: only needed on GCP

    n = 0
    for blob in storage.Client().list_blobs(config.GCS_BUCKET, prefix="bronze/"):
        if blob.name.endswith("/") or (season and str(season) not in blob.name):
            continue
        dest = config.DATA / blob.name                      # bronze/bixi/x.csv -> data/bronze/bixi/x.csv
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            blob.download_to_filename(str(dest)); n += 1
    return n
