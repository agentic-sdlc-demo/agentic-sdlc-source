terraform {
  required_version = ">= 1.9"
  required_providers {
    google = { source = "hashicorp/google", version = ">= 7.0, < 8.0" } # google_vertex_ai_reasoning_engine
  }
  # Local state by default. A pipeline keeps its state in a bucket: copy backend.tf.example to backend.tf.
}

provider "google" {
  project = var.project_id
  region  = var.region
}

data "google_project" "this" {}
