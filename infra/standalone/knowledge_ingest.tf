# The knowledge ingest job (component ingest-pipeline; DEC-0011, DEC-0026): one execution per refresh, by hand or on
# its schedule. It ingests the active configuration's sources, starting from the published store, and publishes the
# new store to the knowledge bucket only when every source succeeded. Created once knowledge_ingest_image is set.

locals {
  knowledge_ingest_on = var.knowledge_ingest_image != ""
}

resource "google_storage_bucket_iam_member" "knowledge_ingest" {
  bucket = google_storage_bucket.knowledge.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${local.sa["knowledge_ingest"]}"
}

resource "google_storage_bucket_iam_member" "knowledge_ingest_config" {
  bucket = google_storage_bucket.config.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${local.sa["knowledge_ingest"]}"
}

resource "google_project_iam_member" "knowledge_ingest_vertex" {
  project = var.project_id
  role    = "roles/aiplatform.user" # embeddings and concept extraction
  member  = "serviceAccount:${local.sa["knowledge_ingest"]}"
}

# Its /tmp is memory: the previous and the new store, and the git checkouts, are held there.
resource "google_cloud_run_v2_job" "knowledge_ingest" {
  count               = local.knowledge_ingest_on ? 1 : 0
  name                = "${local.prefix}-knowledge-ingest"
  location            = var.region
  deletion_protection = false

  template {
    task_count = 1
    template {
      service_account = local.sa["knowledge_ingest"]
      timeout         = "3600s"
      max_retries     = 0

      containers {
        image = var.knowledge_ingest_image
        resources {
          limits = { cpu = "2", memory = "4Gi" }
        }
        env {
          name  = "SDLC_ENV"
          value = var.env
        }
        env {
          name  = "CONFIG_SOURCE"
          value = local.config_source
        }
        env {
          name  = "KNOWLEDGE_STORE"
          value = "gs://${google_storage_bucket.knowledge.name}"
        }
        env {
          name  = "EMBEDDINGS"
          value = "vertex"
        }
        env {
          name  = "GOOGLE_CLOUD_PROJECT"
          value = var.project_id
        }
        env {
          name  = "VERTEX_LOCATION"
          value = var.region
        }
      }
    }
  }

  depends_on = [
    google_project_iam_member.knowledge_ingest_vertex,
    google_storage_bucket_iam_member.knowledge_ingest,
    google_storage_bucket_iam_member.knowledge_ingest_config,
  ]
}

# Who may start a refresh by hand (gcloud run jobs execute); the schedule calls as the job's own account.
resource "google_cloud_run_v2_job_iam_member" "knowledge_refreshers" {
  for_each = local.knowledge_ingest_on ? toset(concat(var.knowledge_refreshers, ["serviceAccount:${local.sa["knowledge_ingest"]}"])) : toset([])
  name     = google_cloud_run_v2_job.knowledge_ingest[0].name
  location = var.region
  role     = "roles/run.invoker"
  member   = each.value
}

resource "google_cloud_scheduler_job" "knowledge_refresh" {
  count     = local.knowledge_ingest_on && var.knowledge_refresh_schedule != "" ? 1 : 0
  name      = "${local.prefix}-knowledge-refresh"
  region    = var.region
  schedule  = var.knowledge_refresh_schedule
  time_zone = var.knowledge_refresh_time_zone

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs/${google_cloud_run_v2_job.knowledge_ingest[0].name}:run"
    oauth_token {
      service_account_email = local.sa["knowledge_ingest"]
    }
  }

  depends_on = [google_project_service.apis, google_cloud_run_v2_job_iam_member.knowledge_refreshers]
}
