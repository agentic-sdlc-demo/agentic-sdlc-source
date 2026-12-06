# The event gateway on Cloud Run and the event runner job (component event-gateway; DEC-0015, DEC-0019). The gateway
# is public: GitHub's webhooks carry no Google identity, so every delivery is verified by its signature, and /simulate
# and /a2a need a declared caller's ID token. Runs are executions of the event runner job, from the gateway's image,
# which follow the run on its agent's engine to its end (AGENT_URLS: ci_workflow_agent's, and operations_agent's once
# deployed; DEC-0030). Cloud Monitoring's alerts arrive at /webhooks/google_cloud, checked against
# WEBHOOK_SECRET_GOOGLE_CLOUD once ops_alerts_enabled is set. Created once event_gateway_image is set and
# ci_workflow_agent is deployed.

locals {
  event_gateway_on  = var.event_gateway_image != "" && local.ci_workflow_agent_on
  event_gateway_url = local.run_url["event-gateway"]
  event_runner_name = "${local.prefix}-event-runner"
  event_runner_job  = "projects/${var.project_id}/locations/${var.region}/jobs/${local.event_runner_name}"

  # The same variables for the service and the runner job; secrets are added in each.
  event_gateway_env = {
    SDLC_ENV      = var.env
    CONFIG_SOURCE = local.config_source
    PUBLIC_URL    = local.event_gateway_url
    EVENTS_BUCKET = google_storage_bucket.artifacts.name
    RUNNER_JOB    = local.event_runner_job
    AGENT_URL     = "${local.agent_api}/${local.ci_workflow_agent_name}"
    # One engine per agent (DEC-0030); AGENT_URL stays ci_workflow_agent's.
    AGENT_URLS = join(",", concat(
      ["ci_workflow_agent=${local.agent_api}/${local.ci_workflow_agent_name}"],
      local.operations_agent_on ? ["operations_agent=${local.agent_api}/${local.operations_agent_name}"] : [],
    ))
  }
}

resource "google_project_iam_member" "event_gateway_vertex" {
  project = var.project_id
  role    = "roles/aiplatform.user" # start and follow runs on the engine
  member  = "serviceAccount:${local.sa["event_gateway"]}"
}

resource "google_storage_bucket_iam_member" "event_gateway_config" {
  bucket = google_storage_bucket.config.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${local.sa["event_gateway"]}"
}

# Deliveries and runs under events/ of the artifact bucket.
resource "google_storage_bucket_iam_member" "event_gateway_events" {
  bucket = google_storage_bucket.artifacts.name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${local.sa["event_gateway"]}"
  condition {
    title       = "event-gateway-events"
    description = "Only the objects under events/"
    expression = join(" || ", [
      "resource.type == \"storage.googleapis.com/Bucket\"", # listing the runs in progress (DEC-0019)
      "resource.name.startsWith(\"${local.artifact_objects}/events/\")",
    ])
  }
}

# The gateway starts executions of the event runner, which runs as the gateway's own account.
resource "google_service_account_iam_member" "event_gateway_acts_as_itself" {
  service_account_id = google_service_account.component["event_gateway"].name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${local.sa["event_gateway"]}"
}

resource "google_cloud_run_v2_service" "event_gateway" {
  count               = local.event_gateway_on ? 1 : 0
  name                = "event-gateway"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false

  template {
    service_account = local.sa["event_gateway"]
    timeout         = "300s" # webhooks, simulations and requests are answered at once; runs are the job's

    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }

    containers {
      image = var.event_gateway_image
      resources {
        limits = { cpu = "1", memory = "512Mi" }
      }
      dynamic "env" {
        for_each = local.event_gateway_env
        content {
          name  = env.key
          value = env.value
        }
      }
      env {
        name = "SYSTEM_TOKEN_GITHUB" # reads pull requests for simulated events (FR-TRIG-006, DEC-0016)
        value_source {
          secret_key_ref {
            secret  = local.secret_id["system-pat-github"]
            version = "latest"
          }
        }
      }
      env {
        name = "WEBHOOK_SECRET_GITHUB"
        value_source {
          secret_key_ref {
            secret  = local.secret_id["webhook-github"]
            version = "latest"
          }
        }
      }
      dynamic "env" { # only once the secret has a version: Cloud Run refuses a revision naming an empty secret
        for_each = var.ops_alerts_enabled ? [1] : []
        content {
          name = "WEBHOOK_SECRET_GOOGLE_CLOUD" # Cloud Monitoring's webhook channel (operations_agent.tf)
          value_source {
            secret_key_ref {
              secret  = local.secret_id["webhook-google-cloud"]
              version = "latest"
            }
          }
        }
      }
      startup_probe {
        http_get {
          path = "/healthz"
        }
      }
    }
  }

  depends_on = [
    google_secret_manager_secret_iam_member.readers,
    google_storage_bucket_iam_member.event_gateway_config,
    google_storage_bucket_iam_member.event_gateway_events,
  ]
}

resource "google_cloud_run_v2_service_iam_member" "event_gateway_public" {
  count    = local.event_gateway_on ? 1 : 0
  name     = google_cloud_run_v2_service.event_gateway[0].name
  location = var.region
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# One execution per run, started only by the gateway with RUN_JOB as its only override; a failed run exits non-zero
# and is retried. The packaged image starts the gateway's main(), so `run-job` is its only argument.
resource "google_cloud_run_v2_job" "event_runner" {
  count               = local.event_gateway_on ? 1 : 0
  name                = local.event_runner_name
  location            = var.region
  deletion_protection = false

  template {
    task_count = 1
    template {
      service_account = local.sa["event_gateway"]
      timeout         = "1800s" # a run's 25 minutes and its finishing steps
      max_retries     = 2

      containers {
        image = var.event_gateway_image
        args  = ["run-job"]
        resources {
          limits = { cpu = "1", memory = "512Mi" }
        }
        dynamic "env" {
          for_each = local.event_gateway_env
          content {
            name  = env.key
            value = env.value
          }
        }
        env {
          name = "SYSTEM_TOKEN_GITHUB" # reads the pull request a follow-on review is for
          value_source {
            secret_key_ref {
              secret  = local.secret_id["system-pat-github"]
              version = "latest"
            }
          }
        }
      }
    }
  }

  depends_on = [
    google_secret_manager_secret_iam_member.readers,
    google_storage_bucket_iam_member.event_gateway_config,
    google_storage_bucket_iam_member.event_gateway_events,
  ]
}

resource "google_cloud_run_v2_job_iam_member" "event_runner_starter" {
  count    = local.event_gateway_on ? 1 : 0
  name     = google_cloud_run_v2_job.event_runner[0].name
  location = var.region
  role     = "roles/run.jobsExecutorWithOverrides"
  member   = "serviceAccount:${local.sa["event_gateway"]}"
}
