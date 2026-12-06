# user_agent_mcp on Cloud Run (component user-agent-mcp; DEC-0002, DEC-0010). Callers prove themselves twice: Cloud
# Run invoker IAM, then the application checks the ID token's account against identity.callers of the active
# configuration. Created once user_agent_mcp_image is set.

locals {
  user_agent_mcp_on      = var.user_agent_mcp_image != ""
  user_agent_mcp_url     = local.run_url["user-agent-mcp"]
  user_agent_mcp_callers = ["sdlc_ui", "interactive_agents"] # sdlc_ui's BFF, user_agent on Agent Runtime
  user_agent_mcp_store   = ["artifacts/users/", "secrets/users/"]
  team_artifacts_prefix  = "artifacts/teams/" # written by the system identity, read by the teams' members (DEC-0030)
}

resource "google_storage_bucket_iam_member" "user_agent_mcp_config" {
  bucket = google_storage_bucket.config.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${local.sa["user_agent_mcp"]}"
}

# Only the users' artifacts and connection secrets.
resource "google_storage_bucket_iam_member" "user_agent_mcp_store" {
  bucket = google_storage_bucket.artifacts.name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${local.sa["user_agent_mcp"]}"
  condition {
    title       = "user-agent-mcp-prefixes"
    description = "Only the objects under ${join(", ", local.user_agent_mcp_store)}"
    expression = join(" || ", concat(
      ["resource.type == \"storage.googleapis.com/Bucket\""],
      [for p in local.user_agent_mcp_store : "resource.name.startsWith(\"${local.artifact_objects}/${p}\")"],
      [for p in local.user_agent_mcp_store : "resource.name.startsWith(\"${local.artifact_folders}/${p}\")"],
    ))
  }
}

# Team artifacts, read only (DEC-0030).
resource "google_storage_bucket_iam_member" "user_agent_mcp_team_artifacts" {
  bucket = google_storage_bucket.artifacts.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${local.sa["user_agent_mcp"]}"
  condition {
    title       = "user-agent-mcp-team-artifacts"
    description = "Only the objects under ${local.team_artifacts_prefix}, read only"
    expression = join(" || ", [
      "resource.type == \"storage.googleapis.com/Bucket\"",
      "resource.name.startsWith(\"${local.artifact_objects}/${local.team_artifacts_prefix}\")",
      "resource.name.startsWith(\"${local.artifact_folders}/${local.team_artifacts_prefix}\")",
    ])
  }
}

resource "google_cloud_run_v2_service" "user_agent_mcp" {
  count               = local.user_agent_mcp_on ? 1 : 0
  name                = "user-agent-mcp"
  location            = var.region
  ingress             = var.user_agent_mcp_ingress
  deletion_protection = false

  template {
    service_account       = local.sa["user_agent_mcp"]
    execution_environment = "EXECUTION_ENVIRONMENT_GEN2" # Cloud Storage volume mounts
    timeout               = "1300s"                      # workspace_build waits for the Code Workspace job
    # A new revision whenever its bucket access changes, so the mounts are retried under the new conditions.
    labels = {
      store-access = substr(sha1(join(" ", [
        google_storage_bucket_iam_member.user_agent_mcp_store.condition[0].expression,
        google_storage_bucket_iam_member.user_agent_mcp_team_artifacts.condition[0].expression,
      ])), 0, 12)
    }

    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }

    # Knowledge Search accepts internal traffic only: all egress through the VPC (Private Google Access; the
    # connectors reach the internet through Cloud NAT).
    vpc_access {
      egress = "ALL_TRAFFIC"
      network_interfaces {
        network    = google_compute_network.platform.id
        subnetwork = google_compute_subnetwork.platform.id
      }
    }

    containers {
      image = var.user_agent_mcp_image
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
        value = local.user_agent_mcp_url
      }
      env {
        name  = "SDLC_UI_URL"
        value = local.run_url["sdlc-ui"]
      }
      dynamic "env" {
        for_each = local.knowledge_search_on ? [local.knowledge_search_url] : []
        content {
          name  = "KNOWLEDGE_SEARCH_URL"
          value = env.value
        }
      }
      env {
        name = "DATA_ENCRYPTION_KEY"
        value_source {
          secret_key_ref {
            secret  = local.secret_id["data-encryption-key"]
            version = "latest"
          }
        }
      }

      # One mount per prefix its IAM condition allows (Cloud Storage FUSE writes a folder object per directory).
      dynamic "volume_mounts" {
        for_each = local.user_agent_mcp_store
        content {
          name       = replace(trimsuffix(volume_mounts.value, "/"), "/", "-")
          mount_path = "/data/store/${trimsuffix(volume_mounts.value, "/")}"
        }
      }

      volume_mounts {
        name       = "artifacts-teams"
        mount_path = "/data/store/${trimsuffix(local.team_artifacts_prefix, "/")}"
      }

      # Cloud Storage FUSE mounts can take 15-20 s before the application starts.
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

    dynamic "volumes" {
      for_each = local.user_agent_mcp_store
      content {
        name = replace(trimsuffix(volumes.value, "/"), "/", "-")
        gcs {
          bucket        = google_storage_bucket.artifacts.name
          read_only     = false
          mount_options = ["only-dir=${trimsuffix(volumes.value, "/")}"]
        }
      }
    }
    # Team artifacts, read only; implicit-dirs lists objects written without folder placeholders.
    volumes {
      name = "artifacts-teams"
      gcs {
        bucket        = google_storage_bucket.artifacts.name
        read_only     = true
        mount_options = ["implicit-dirs", "only-dir=${trimsuffix(local.team_artifacts_prefix, "/")}"]
      }
    }
  }

  depends_on = [
    google_secret_manager_secret_iam_member.readers,
    google_storage_bucket_iam_member.user_agent_mcp_store,
    google_storage_bucket_iam_member.user_agent_mcp_team_artifacts,
    google_storage_bucket_iam_member.user_agent_mcp_config,
  ]
}

resource "google_cloud_run_v2_service_iam_member" "user_agent_mcp_invokers" {
  for_each = local.user_agent_mcp_on ? toset(local.user_agent_mcp_callers) : toset([])
  name     = google_cloud_run_v2_service.user_agent_mcp[0].name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${local.sa[each.value]}"
}
