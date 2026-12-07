# The event path of phase 5a (DEC-0007, DEC-0015): event_gateway (public, webhooks verified by signature), a Cloud
# Tasks queue, the event agents' Agent Runtime engine (deployed by event_based_agents/ci_workflow_agent/deploy.py),
# event_agent_mcp (the system identity's tools) and the Code Workspace job. Each service is created once its image
# (and, for the gateway, the engine) is set, so this file can be applied step by step.

locals {
  event_agent_mcp_name = "event-agent-mcp"
  event_agent_mcp_url  = "https://${local.event_agent_mcp_name}-${data.google_project.this.number}.${var.region}.run.app"
  event_gateway_name   = "event-gateway"
  event_gateway_url    = "https://${local.event_gateway_name}-${data.google_project.this.number}.${var.region}.run.app"
  code_workspace_name  = "${local.prefix}-code-workspace"
  code_workspace_job   = "projects/${var.project_id}/locations/${var.region}/jobs/${local.code_workspace_name}"

  event_agent_mcp_on = var.event_agent_mcp_image != ""
  event_gateway_on   = var.event_gateway_image != "" && var.event_agent_engine != ""
  # The event runner (DEC-0019): one execution per run, from the gateway's image; no Cloud Tasks.
  event_runner_name = "${local.prefix}-event-runner"
  event_runner_job  = "projects/${var.project_id}/locations/${var.region}/jobs/${local.event_runner_name}"
  code_workspace_on = var.code_workspace_image != ""

  # One Code Workspace execution; a run (25 minutes at most) needs room for a few (DEC-0015).
  workspace_timeout_seconds = 900
  # The run's prefix of the artifact bucket the Code Workspace reads requests from and writes results to.
  workspace_prefix = "artifacts/system/runs/"
}

# The system identity: the event agents' engine runs as it, calls Gemini and event_agent_mcp.
resource "google_project_iam_member" "event_agents_vertex" {
  project = var.project_id
  role    = "roles/aiplatform.user"
  member  = "serviceAccount:${google_service_account.component["event_agents"].email}"
}

# Sessions on Agent Runtime: granted outright beside aiplatform.user, after the engines were refused their own
# session store (403 on aiplatform.sessions.*, from 2026-12-05) although aiplatform.user includes those permissions.
resource "google_project_iam_member" "event_agents_sessions" {
  project = var.project_id
  role    = "roles/aiplatform.sessionUser"
  member  = "serviceAccount:${google_service_account.component["event_agents"].email}"
}

# The gateway starts runs on the engine (:query, :streamQuery) and reads the configuration.
resource "google_project_iam_member" "event_gateway_vertex" {
  project = var.project_id
  role    = "roles/aiplatform.user"
  member  = "serviceAccount:${google_service_account.component["event_gateway"].email}"
}

resource "google_storage_bucket_iam_member" "event_gateway_config" {
  bucket = google_storage_bucket.config.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.component["event_gateway"].email}"
}

# Deliveries and runs under events/ of the artifact bucket (create-if-absent objects), deleted after 7 days.
resource "google_storage_bucket_iam_member" "event_gateway_events" {
  bucket = google_storage_bucket.artifacts.name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${google_service_account.component["event_gateway"].email}"
  condition {
    title       = "event-gateway-events"
    description = "Only the objects under events/"
    expression = join(" || ", [
      "resource.type == \"storage.googleapis.com/Bucket\"", # listing the runs in progress (DEC-0019)
      "resource.name.startsWith(\"${local.artifact_objects}/events/\")",
    ])
  }
}

# The gateway starts executions of the event runner, which runs as the gateway's own account (DEC-0019).
resource "google_service_account_iam_member" "event_gateway_acts_as_itself" {
  service_account_id = google_service_account.component["event_gateway"].name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.component["event_gateway"].email}"
}

# The Code Workspace reads requests and writes results under artifacts/system/runs/ only.
resource "google_storage_bucket_iam_member" "code_workspace_runs" {
  bucket = google_storage_bucket.artifacts.name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${google_service_account.component["code_workspace"].email}"
  condition {
    title       = "code-workspace-runs"
    description = "Only the objects under ${local.workspace_prefix}"
    expression = join(" || ", [
      "resource.type == \"storage.googleapis.com/Bucket\"",
      "resource.name.startsWith(\"${local.artifact_objects}/${local.workspace_prefix}\")",
      "resource.name.startsWith(\"${local.artifact_folders}/${local.workspace_prefix}\")",
    ])
  }
}

# event_agent_mcp ---------------------------------------------------------------------------------------------------

resource "google_cloud_run_v2_service" "event_agent_mcp" {
  count               = local.event_agent_mcp_on ? 1 : 0
  name                = local.event_agent_mcp_name
  location            = var.region
  ingress             = var.event_agent_mcp_ingress
  deletion_protection = false

  template {
    service_account       = google_service_account.component["event_agent_mcp"].email
    execution_environment = "EXECUTION_ENVIRONMENT_GEN2"
    timeout               = "${local.workspace_timeout_seconds + 300}s" # workspace_run waits for the job
    labels = {
      store-access = substr(sha1(google_storage_bucket_iam_member.artifact_prefixes["event_agent_mcp"].condition[0].expression), 0, 12)
    }

    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }

    # GitHub and the other systems through Cloud NAT (network.tf).
    vpc_access {
      egress = "ALL_TRAFFIC"
      network_interfaces {
        network    = google_compute_network.platform.id
        subnetwork = google_compute_subnetwork.platform.id
      }
    }

    containers {
      image = var.event_agent_mcp_image
      resources {
        limits = { cpu = "1", memory = "512Mi" }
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
        name  = "STORE_MOUNT_PATH"
        value = "/data/store"
      }
      env {
        name  = "PUBLIC_URL"
        value = local.event_agent_mcp_url
      }
      env {
        name  = "WORKSPACE_MODE"
        value = local.code_workspace_on ? "job" : ""
      }
      env {
        name  = "WORKSPACE_JOB"
        value = local.code_workspace_job
      }
      env {
        name  = "WORKSPACE_TIMEOUT_SECONDS"
        value = tostring(local.workspace_timeout_seconds)
      }
      env {
        name = "SYSTEM_TOKEN_GITHUB"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.platform["system-pat-github"].secret_id
            version = "latest"
          }
        }
      }
      env {
        name = "SYSTEM_TOKEN_JIRA_CLOUD" # the system Jira account's API token: finding tasks (DEC-0018)
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.platform["system-pat-jira"].secret_id
            version = "latest"
          }
        }
      }
      volume_mounts {
        name       = "artifacts-system"
        mount_path = "/data/store/artifacts/system"
      }
      volume_mounts {
        name       = "artifacts-teams" # incident and bug records, written as the system identity (DEC-0030)
        mount_path = "/data/store/${trimsuffix(local.team_artifacts_prefix, "/")}"
      }
      # Cloud Storage FUSE mounts can take 15-20 s before the app starts (docs/gcp-deployment.md, Known issues):
      # allow up to 2 minutes instead of the default 30 s.
      startup_probe {
        period_seconds    = 10
        timeout_seconds   = 3
        failure_threshold = 12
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

    volumes {
      name = "artifacts-system"
      gcs {
        bucket        = google_storage_bucket.artifacts.name
        read_only     = false
        mount_options = ["only-dir=artifacts/system"]
      }
    }
    volumes {
      name = "artifacts-teams"
      gcs {
        bucket        = google_storage_bucket.artifacts.name
        read_only     = false
        mount_options = ["implicit-dirs", "only-dir=${trimsuffix(local.team_artifacts_prefix, "/")}"]
      }
    }
  }

  depends_on = [
    google_secret_manager_secret_iam_member.readers,
    google_storage_bucket_iam_member.artifact_prefixes,
    google_storage_bucket_iam_member.config_readers,
  ]
}

# Only the event agents' engine calls it; the app then checks the ID token against identity.callers.event_agents.
resource "google_cloud_run_v2_service_iam_member" "event_agent_mcp_invoker" {
  count    = local.event_agent_mcp_on ? 1 : 0
  name     = google_cloud_run_v2_service.event_agent_mcp[0].name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.component["event_agents"].email}"
}

# The Code Workspace job --------------------------------------------------------------------------------------------

resource "google_cloud_run_v2_job" "code_workspace" {
  count               = local.code_workspace_on ? 1 : 0
  name                = local.code_workspace_name
  location            = var.region
  deletion_protection = false

  template {
    task_count = 1
    template {
      service_account       = google_service_account.component["code_workspace"].email
      execution_environment = "EXECUTION_ENVIRONMENT_GEN2"
      timeout               = "${local.workspace_timeout_seconds}s"
      max_retries           = 0 # a failed execution is a result for the agent

      vpc_access {
        egress = "ALL_TRAFFIC"
        network_interfaces {
          network    = google_compute_network.platform.id
          subnetwork = google_compute_subnetwork.platform.id
        }
      }

      containers {
        image = var.code_workspace_image
        resources {
          limits = { cpu = "2", memory = "4Gi" }
        }
        env {
          name  = "STORE_MOUNT_PATH"
          value = "/data/store"
        }
        env {
          name  = "WORKSPACE_TIMEOUT_SECONDS"
          value = tostring(local.workspace_timeout_seconds - 60)
        }
        env {
          name = "SYSTEM_TOKEN_GITHUB"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.platform["system-pat-github"].secret_id
              version = "latest"
            }
          }
        }
        volume_mounts {
          name       = "runs"
          mount_path = "/data/store/${trimsuffix(local.workspace_prefix, "/")}"
        }
      }

      volumes {
        name = "runs"
        gcs {
          bucket        = google_storage_bucket.artifacts.name
          read_only     = false
          mount_options = ["only-dir=${trimsuffix(local.workspace_prefix, "/")}"]
        }
      }
    }
  }

  depends_on = [google_secret_manager_secret_iam_member.readers, google_storage_bucket_iam_member.code_workspace_runs]
}

# Only event_agent_mcp starts it, with its request path as an override.
resource "google_cloud_run_v2_job_iam_member" "code_workspace_runner" {
  count    = local.code_workspace_on ? 1 : 0
  name     = google_cloud_run_v2_job.code_workspace[0].name
  location = var.region
  role     = "roles/run.jobsExecutorWithOverrides"
  member   = "serviceAccount:${google_service_account.component["event_agent_mcp"].email}"
}

# ...and follows the execution it started to its end: reading executions on this job only (operations are project
# resources, so the start operation itself is not read).
resource "google_cloud_run_v2_job_iam_member" "code_workspace_follower" {
  count    = local.code_workspace_on ? 1 : 0
  name     = google_cloud_run_v2_job.code_workspace[0].name
  location = var.region
  role     = "roles/run.viewer"
  member   = "serviceAccount:${google_service_account.component["event_agent_mcp"].email}"
}

# event_gateway -----------------------------------------------------------------------------------------------------

resource "google_cloud_run_v2_service" "event_gateway" {
  count               = local.event_gateway_on ? 1 : 0
  name                = local.event_gateway_name
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL" # webhooks from GitHub; every delivery is verified by its signature
  deletion_protection = false

  template {
    service_account = google_service_account.component["event_gateway"].email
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
      env {
        name  = "SDLC_ENV"
        value = var.env
      }
      env {
        name  = "CONFIG_SOURCE"
        value = "gs://${google_storage_bucket.config.name}"
      }
      env {
        name  = "PUBLIC_URL"
        value = local.event_gateway_url
      }
      env {
        name  = "EVENTS_BUCKET"
        value = google_storage_bucket.artifacts.name
      }
      env {
        name  = "RUNNER_JOB"
        value = local.event_runner_job
      }
      env {
        name  = "AGENT_URL"
        value = "https://${var.region}-aiplatform.googleapis.com/v1/${var.event_agent_engine}"
      }
      env {
        name  = "AGENT_URLS" # one engine per agent (DEC-0030); AGENT_URL stays ci_workflow_agent's
        value = local.agent_urls
      }
      env {
        name = "SYSTEM_TOKEN_GITHUB" # reads pull requests for simulated events (FR-TRIG-006, DEC-0016)
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.platform["system-pat-github"].secret_id
            version = "latest"
          }
        }
      }
      env {
        name = "WEBHOOK_SECRET_GITHUB"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.platform["webhook-github"].secret_id
            version = "latest"
          }
        }
      }
      dynamic "env" { # only once the secret has a version: Cloud Run refuses a revision naming an empty secret
        for_each = var.ops_alerts_enabled ? [1] : []
        content {
          name = "WEBHOOK_SECRET_GOOGLE_CLOUD"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.platform["webhook-google-cloud"].secret_id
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

# Public: GitHub's webhooks carry no Google identity. The app refuses any delivery whose signature does not verify;
# /simulate and /a2a need a declared caller's ID token. No endpoint starts a run (DEC-0019).
resource "google_cloud_run_v2_service_iam_member" "event_gateway_public" {
  count    = local.event_gateway_on ? 1 : 0
  name     = google_cloud_run_v2_service.event_gateway[0].name
  location = var.region
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# The event runner (DEC-0019): one execution per run, started only by the gateway with RUN_JOB as its only override.
# It follows the run on the event agents' engine to its end; a failed run exits non-zero and is retried.
resource "google_cloud_run_v2_job" "event_runner" {
  count               = local.event_gateway_on ? 1 : 0
  name                = local.event_runner_name
  location            = var.region
  deletion_protection = false

  template {
    task_count = 1
    template {
      service_account = google_service_account.component["event_gateway"].email
      timeout         = "1800s" # a run's 25 minutes and its finishing steps
      max_retries     = 2

      containers {
        image   = var.event_gateway_image
        command = ["sdlc-event-gateway"] # the image has no entrypoint: name the program, then its command
        args    = ["run-job"]
        resources {
          limits = { cpu = "1", memory = "512Mi" }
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
          name  = "PUBLIC_URL"
          value = local.event_gateway_url
        }
        env {
          name  = "EVENTS_BUCKET"
          value = google_storage_bucket.artifacts.name
        }
        env {
          name  = "RUNNER_JOB"
          value = local.event_runner_job # the reviews that follow an implementation start the same way
        }
        env {
          name  = "AGENT_URL"
          value = "https://${var.region}-aiplatform.googleapis.com/v1/${var.event_agent_engine}"
        }
        env {
          name  = "AGENT_URLS" # one engine per agent (DEC-0030); AGENT_URL stays ci_workflow_agent's
          value = local.agent_urls
        }
        env {
          name = "SYSTEM_TOKEN_GITHUB" # reads the pull request a follow-on review is for
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.platform["system-pat-github"].secret_id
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
  member   = "serviceAccount:${google_service_account.component["event_gateway"].email}"
}
