# Knowledge (components ingest-pipeline, knowledge-store, knowledge-search; NFR-ARCH-004, DEC-0011, DEC-0026).
#
# A refresh is one execution of the knowledge ingest job, by hand or on its schedule, as the knowledge_ingest
# service account: it ingests the active configuration's sources, starting from the published store, and publishes
# the new store to the knowledge bucket (stores/<id>/, then current.json) only when every source succeeded.
# Knowledge Search reads current.json from the bucket and loads a newly published store without a restart; its
# image holds no knowledge. It has internal ingress only and admits user_agent_mcp's service account.

locals {
  knowledge_search_name = "knowledge-search"
  knowledge_search_url  = "https://${local.knowledge_search_name}-${data.google_project.this.number}.${var.region}.run.app"
  knowledge_callers     = ["user_agent_mcp"] # event_agent_mcp joins with the event path
  ingest                = google_service_account.component["knowledge_ingest"]
}

# Published stores (stores/<id>/) and current.json naming the one Knowledge Search serves; the job keeps the
# newest three. The next run starts from the current store, so only changed files are embedded again.
resource "google_storage_bucket" "knowledge" {
  name                        = "${var.project_id}-${local.prefix}-knowledge"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  depends_on                  = [google_project_service.apis]
}

resource "google_storage_bucket_iam_member" "knowledge_ingest" {
  bucket = google_storage_bucket.knowledge.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${local.ingest.email}"
}

# Ingest reads the active configuration's sources.
resource "google_storage_bucket_iam_member" "config_ingest" {
  bucket = google_storage_bucket.config.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${local.ingest.email}"
}

# Embeddings (ingest and queries) and concept extraction (ingest) on Vertex AI.
resource "google_project_iam_member" "knowledge_vertex" {
  for_each = toset(["knowledge_ingest", "knowledge_search"])
  project  = var.project_id
  role     = "roles/aiplatform.user"
  member   = "serviceAccount:${google_service_account.component[each.value].email}"
}

# Knowledge Search reads the published stores.
resource "google_storage_bucket_iam_member" "knowledge_search" {
  bucket = google_storage_bucket.knowledge.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.component["knowledge_search"].email}"
}

# The ingest job. Its /tmp is memory: the previous and the new store, and the git checkouts, are held there.
resource "google_cloud_run_v2_job" "knowledge_ingest" {
  count               = var.knowledge_ingest_image == "" ? 0 : 1
  name                = "${local.prefix}-knowledge-ingest"
  location            = var.region
  deletion_protection = false

  template {
    task_count = 1
    template {
      service_account = local.ingest.email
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
          value = "gs://${google_storage_bucket.config.name}"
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
    google_project_iam_member.knowledge_vertex,
    google_storage_bucket_iam_member.knowledge_ingest,
    google_storage_bucket_iam_member.config_ingest,
  ]
}

# Who may start a refresh by hand (gcloud run jobs execute), and the schedule, which calls as the job's own account.
resource "google_cloud_run_v2_job_iam_member" "knowledge_refreshers" {
  for_each = var.knowledge_ingest_image == "" ? toset([]) : toset(concat(var.knowledge_refreshers, ["serviceAccount:${local.ingest.email}"]))
  name     = google_cloud_run_v2_job.knowledge_ingest[0].name
  location = var.region
  role     = "roles/run.invoker"
  member   = each.value
}

resource "google_cloud_scheduler_job" "knowledge_refresh" {
  count     = var.knowledge_ingest_image == "" || var.knowledge_refresh_schedule == "" ? 0 : 1
  name      = "${local.prefix}-knowledge-refresh"
  region    = var.region
  schedule  = var.knowledge_refresh_schedule
  time_zone = var.knowledge_refresh_time_zone

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs/${google_cloud_run_v2_job.knowledge_ingest[0].name}:run"
    oauth_token {
      service_account_email = local.ingest.email
    }
  }

  depends_on = [google_project_service.apis, google_cloud_run_v2_job_iam_member.knowledge_refreshers]
}

resource "google_cloud_run_v2_service" "knowledge_search" {
  count               = var.knowledge_search_image == "" ? 0 : 1
  name                = local.knowledge_search_name
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_INTERNAL_ONLY"
  deletion_protection = false

  template {
    service_account = google_service_account.component["knowledge_search"].email

    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }

    containers {
      image = var.knowledge_search_image

      resources {
        limits = { cpu = "1", memory = "1Gi" }
      }

      env {
        name  = "SDLC_ENV"
        value = var.env
      }
      env {
        name  = "PUBLIC_URL"
        value = local.knowledge_search_url
      }
      env {
        name  = "ALLOWED_CALLERS"
        value = join(",", [for c in local.knowledge_callers : google_service_account.component[c].email])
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
      env {
        name  = "KNOWLEDGE_STORE"
        value = "gs://${google_storage_bucket.knowledge.name}"
      }
      env {
        name  = "KNOWLEDGE_REFRESH_SECONDS"
        value = tostring(var.knowledge_refresh_seconds)
      }

      startup_probe {
        http_get {
          path = "/healthz"
        }
      }
      liveness_probe {
        http_get {
          path = "/healthz"
        }
      }
    }
  }

  depends_on = [google_project_iam_member.knowledge_vertex, google_storage_bucket_iam_member.knowledge_search]
}

resource "google_cloud_run_v2_service_iam_member" "knowledge_search_invokers" {
  for_each = var.knowledge_search_image == "" ? toset([]) : toset(local.knowledge_callers)
  name     = google_cloud_run_v2_service.knowledge_search[0].name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.component[each.value].email}"
}
