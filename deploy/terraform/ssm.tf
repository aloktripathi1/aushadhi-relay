# Settings the instance reads at deploy time. Not secret, so Terraform may own them. The ones you
# are expected to change by hand (mode, LLM settings) are created once and never overwritten.
# Secrets (SECRET_KEY, POSTGRES_PASSWORD, DEMO_PASSWORD, OPENROUTER_API_KEY) are NOT here: they are
# created by deploy/scripts/put-secrets.sh so they never enter Terraform state.
resource "aws_ssm_parameter" "site_address" {
  name  = "${local.param_path}/edge/SITE_ADDRESS"
  type  = "SecureString"
  value = local.site_address
}

resource "aws_ssm_parameter" "acme_email" {
  name  = "${local.param_path}/edge/ACME_EMAIL"
  type  = "SecureString"
  value = var.acme_email != "" ? var.acme_email : var.alarm_email
}

locals {
  app_defaults = {
    DEMO_MODE      = "true"   # one-click synthetic personas; set false for a private pilot
    LLM_MODE       = "replay" # replay = recorded runs, no spend. live/record need an OpenRouter key
    AGENTS_ENABLED = "true"
    AGENT_ENGINE   = "native"
    LLM_BUDGET_USD = "2.0"
    SIMULATED_NOW  = "2026-12-01T08:00:00+00:00" # the synthetic data's fixed "now"
  }
}

resource "aws_ssm_parameter" "app" {
  for_each = local.app_defaults
  name     = "${local.param_path}/app/${each.key}"
  type     = "SecureString"
  value    = each.value
  lifecycle {
    ignore_changes = [value]
  }
}
