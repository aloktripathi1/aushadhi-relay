variable "region" {
  description = "AWS region. Mumbai suits users in India."
  type        = string
  default     = "ap-south-1"
}

variable "alarm_email" {
  description = "Where alarms, budget alerts and security findings are emailed. You must confirm the subscription."
  type        = string
  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", var.alarm_email))
    error_message = "alarm_email must be an email address."
  }
}

variable "acme_email" {
  description = "Contact address for Let's Encrypt expiry notices. Defaults to alarm_email."
  type        = string
  default     = ""
}

variable "domain" {
  description = "Your own host name. Empty uses <ip-with-dashes>.sslip.io, which needs no purchase."
  type        = string
  default     = ""
  validation {
    condition     = var.domain == "" || can(regex("^([a-z0-9]([a-z0-9-]*[a-z0-9])?\\.)+[a-z]{2,}$", var.domain))
    error_message = "domain must be a lowercase host name such as relay.example.org."
  }
}

variable "availability_zone_suffix" {
  description = "Which zone of the region (a, b or c). Pinned so a change in AWS's zone list cannot move the data volume."
  type        = string
  default     = "a"
  validation {
    condition     = can(regex("^[a-f]$", var.availability_zone_suffix))
    error_message = "Use a single letter such as a."
  }
}

variable "instance_type" {
  description = "ARM (Graviton) instance type; the image is built for arm64."
  type        = string
  default     = "t4g.small"
}

variable "root_volume_gb" {
  type    = number
  default = 20
}

variable "data_volume_gb" {
  description = "PostgreSQL data and TLS certificates. Survives instance replacement."
  type        = number
  default     = 10
}

variable "web_ingress_cidrs" {
  description = "Who may reach ports 80 and 443. Keep open to the internet while Let's Encrypt issues and renews the certificate; narrowing it breaks renewal."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "monthly_budget_usd" {
  description = "Gross monthly spend (credits not subtracted) that triggers budget alerts."
  type        = number
  default     = 25
}

variable "log_retention_days" {
  description = "Application and network logs contain client addresses; keep them only this long."
  type        = number
  default     = 30
}

variable "git_repo_url" {
  type    = string
  default = "https://github.com/aloktripathi1/aushadhi-relay.git"
}

variable "git_ref" {
  description = "Branch, tag or commit the instance checks out for its deploy files on first boot."
  type        = string
  default     = "main"
}

variable "image_repo" {
  description = "The only image repository the instance will deploy from (always by digest)."
  type        = string
  default     = "ghcr.io/aloktripathi1/aushadhi-relay"
}

variable "seed_scenario" {
  description = "Synthetic scenario loaded into an empty database for the public demo. Empty means none."
  type        = string
  default     = "s09-note-reserves-stock"
}

variable "enable_cloudtrail" {
  description = "Record AWS API activity in this account (management events)."
  type        = bool
  default     = true
}

variable "enable_security_services" {
  description = "GuardDuty threat detection and IAM Access Analyzer."
  type        = bool
  default     = true
}

variable "enable_vpc_flow_logs" {
  type    = bool
  default = true
}

variable "enable_github_deploy" {
  description = "Create a role GitHub Actions can assume (OIDC, no stored keys) to run the deploy command on this instance."
  type        = bool
  default     = false
}

variable "create_github_oidc_provider" {
  description = "Set false if this account already has the GitHub OIDC provider."
  type        = bool
  default     = true
}

variable "github_repo" {
  type    = string
  default = "aloktripathi1/aushadhi-relay"
}

variable "github_oidc_subject_prefix" {
  description = "GitHub now issues an immutable OIDC subject for new repositories, e.g. repo:owner@123/name@456. Set it to that prefix (see: gh api repos/OWNER/REPO/actions/oidc/customization/sub) and the deploy role trusts it as well as the name-based form. Empty keeps the name-based form only."
  type        = string
  default     = ""
  validation {
    condition     = var.github_oidc_subject_prefix == "" || can(regex("^repo:[0-9A-Za-z._-]+@[0-9]+/[0-9A-Za-z._-]+@[0-9]+$", var.github_oidc_subject_prefix))
    error_message = "Expected the form repo:owner@<owner id>/name@<repo id>."
  }
}

variable "github_environment" {
  description = "GitHub Environment whose required reviewers must approve a deploy."
  type        = string
  default     = "production"
}

variable "google_client_id" {
  description = "Google OAuth client ID (ends in .apps.googleusercontent.com). Empty leaves Google sign-in off. Not secret; the client secret goes in with put-secrets.sh."
  type        = string
  default     = ""
  validation {
    condition     = var.google_client_id == "" || can(regex("^[0-9A-Za-z._-]+\\.apps\\.googleusercontent\\.com$", var.google_client_id))
    error_message = "That does not look like a Google OAuth client ID."
  }
}

variable "admin_emails" {
  description = "Comma-separated Google emails allowed to sign in as the first district officer(s). Required when Google sign-in is on and DEMO_MODE is false."
  type        = string
  default     = ""
  validation {
    condition     = var.admin_emails == "" || can(regex("^[^\\s,@]+@[^\\s,@]+(,[^\\s,@]+@[^\\s,@]+)*$", var.admin_emails))
    error_message = "Use plain comma-separated email addresses, no spaces."
  }
}
