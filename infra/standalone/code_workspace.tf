# The Code Workspace job (component code-workspace; DEC-0015): one execution per request from event_agent_mcp, which
# starts it with the request's path as an override and follows it to its end. Created once code_workspace_image is
# set.

locals {
  code_workspace_on   = var.code_workspace_image != ""
  code_workspace_name = "${local.prefix}-code-workspace"
  code_workspace_job  = "projects/${var.project_id}/locations/${var.region}/jobs/${local.code_workspace_name}"
  # One execution; a run (25 minutes at most) needs room for a few.
  workspace_timeout_seconds = 900
  # The prefix of the artifact bucket the job reads requests from and writes results to.
  workspace_prefix = "artifacts/system/runs/"
}

resource "google_storage_bucket_iam_member" "code_workspace_runs" {
  bucket = google_storage_bucket.artifacts.name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${local.sa["code_workspace"]}"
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

resource "google_cloud_run_v2_job" "code_workspace" {
  count               = local.code_workspace_on ? 1 : 0
  name                = local.code_workspace_name
  location            = var.region
  deletion_protection = false

  template {
    task_count = 1
    template {
      service_account       = local.sa["code_workspace"]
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
              secret  = local.secret_id["system-pat-github"]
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

# Only event_agent_mcp starts it, with its request path as an override...
resource "google_cloud_run_v2_job_iam_member" "code_workspace_runner" {
  count    = local.code_workspace_on ? 1 : 0
  name     = google_cloud_run_v2_job.code_workspace[0].name
  location = var.region
  role     = "roles/run.jobsExecutorWithOverrides"
  member   = "serviceAccount:${local.sa["event_agent_mcp"]}"
}

# ...and follows the execution it started: reading executions of this job only.
resource "google_cloud_run_v2_job_iam_member" "code_workspace_follower" {
  count    = local.code_workspace_on ? 1 : 0
  name     = google_cloud_run_v2_job.code_workspace[0].name
  location = var.region
  role     = "roles/run.viewer"
  member   = "serviceAccount:${local.sa["event_agent_mcp"]}"
}
