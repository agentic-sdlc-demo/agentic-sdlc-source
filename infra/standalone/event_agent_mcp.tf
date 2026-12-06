# event_agent_mcp on Cloud Run (component event-agent-mcp; DEC-0007, DEC-0015): the system identity's tools, called
# only by the event agents' engines. It starts the Code Workspace job for a run and follows it, and writes the teams'
# incident and bug records under artifacts/teams/ (DEC-0030). Created once event_agent_mcp_image is set.

locals {
  event_agent_mcp_on  = var.event_agent_mcp_image != ""
  event_agent_mcp_url = local.run_url["event-agent-mcp"]
  event_agent_store   = "artifacts/system/"
  event_agent_teams   = "artifacts/teams/" # team artifacts, written only by the system identity (DEC-0030)
}

resource "google_storage_bucket_iam_member" "event_agent_mcp_config" {
  bucket = google_storage_bucket.config.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${local.sa["event_agent_mcp"]}"
}

# Only the system's artifacts and the teams' artifacts.
resource "google_storage_bucket_iam_member" "event_agent_mcp_store" {
  bucket = google_storage_bucket.artifacts.name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${local.sa["event_agent_mcp"]}"
  condition {
    title       = "event-agent-mcp-prefixes"
    description = "Only the objects under ${local.event_agent_store} and ${local.event_agent_teams}"
    expression = join(" || ", concat(
      ["resource.type == \"storage.googleapis.com/Bucket\""],
      flatten([for prefix in [local.event_agent_store, local.event_agent_teams] : [
        "resource.name.startsWith(\"${local.artifact_objects}/${prefix}\")",
        "resource.name.startsWith(\"${local.artifact_folders}/${prefix}\")",
      ]]),
    ))
  }
}

resource "google_cloud_run_v2_service" "event_agent_mcp" {
  count               = local.event_agent_mcp_on ? 1 : 0
  name                = "event-agent-mcp"
  location            = var.region
  ingress             = var.event_agent_mcp_ingress
  deletion_protection = false

  template {
    service_account       = local.sa["event_agent_mcp"]
    execution_environment = "EXECUTION_ENVIRONMENT_GEN2"
    timeout               = "${local.workspace_timeout_seconds + 300}s" # workspace_run waits for the job
    labels = {
      store-access = substr(sha1(google_storage_bucket_iam_member.event_agent_mcp_store.condition[0].expression), 0, 12)
    }

    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }

    # GitHub, Bitbucket and Jira through Cloud NAT.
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
        value = local.config_source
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
            secret  = local.secret_id["system-pat-github"]
            version = "latest"
          }
        }
      }
      env {
        name = "SYSTEM_TOKEN_JIRA_CLOUD" # the system Jira account's API token: finding tasks (DEC-0018)
        value_source {
          secret_key_ref {
            secret  = local.secret_id["system-pat-jira"]
            version = "latest"
          }
        }
      }
      volume_mounts {
        name       = "artifacts-system"
        mount_path = "/data/store/${trimsuffix(local.event_agent_store, "/")}"
      }
      volume_mounts {
        name       = "artifacts-teams" # incident and bug records (DEC-0030)
        mount_path = "/data/store/${trimsuffix(local.event_agent_teams, "/")}"
      }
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
        mount_options = ["only-dir=${trimsuffix(local.event_agent_store, "/")}"]
      }
    }
    volumes {
      name = "artifacts-teams"
      gcs {
        bucket        = google_storage_bucket.artifacts.name
        read_only     = false
        mount_options = ["implicit-dirs", "only-dir=${trimsuffix(local.event_agent_teams, "/")}"]
      }
    }
  }

  depends_on = [
    google_secret_manager_secret_iam_member.readers,
    google_storage_bucket_iam_member.event_agent_mcp_store,
    google_storage_bucket_iam_member.event_agent_mcp_config,
  ]
}

# Only the event agents' engine calls it; the application then checks the ID token against identity.callers.
resource "google_cloud_run_v2_service_iam_member" "event_agent_mcp_invoker" {
  count    = local.event_agent_mcp_on ? 1 : 0
  name     = google_cloud_run_v2_service.event_agent_mcp[0].name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${local.sa["event_agents"]}"
}
