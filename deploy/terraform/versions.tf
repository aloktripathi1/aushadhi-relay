terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # State lives in the versioned, encrypted bucket made by ./bootstrap. The bucket name is not
  # committed: pass it with `terraform init -backend-config=backend.hcl` (see backend.hcl.example).
  backend "s3" {}
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project     = "aushadhi-relay"
      Environment = "prod"
      ManagedBy   = "terraform"
      Repository  = "github.com/aloktripathi1/aushadhi-relay"
    }
  }
}

data "aws_caller_identity" "me" {}
data "aws_partition" "this" {}
