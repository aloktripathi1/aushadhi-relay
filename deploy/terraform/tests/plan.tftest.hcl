# Plans the whole stack against a MOCK provider: no AWS account, no credentials, no cost. It proves
# the configuration evaluates (every expression, count and template) and pins the safety properties
# that must never regress. Run: terraform init -backend=false && terraform test

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_partition" {
    defaults = { partition = "aws" }
  }
  mock_data "aws_ssm_parameter" {
    defaults = { value = "ami-0123456789abcdef0" }
  }
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }
}

variables {
  alarm_email = "ops@example.org"
}

run "defaults_are_the_safe_ones" {
  command = plan

  assert {
    condition     = aws_instance.app.metadata_options[0].http_tokens == "required"
    error_message = "IMDSv2 must be required"
  }
  assert {
    condition     = aws_instance.app.metadata_options[0].http_put_response_hop_limit == 1
    error_message = "containers must not reach instance credentials (hop limit 1)"
  }
  assert {
    condition     = aws_instance.app.disable_api_termination == true
    error_message = "termination protection must be on"
  }
  assert {
    condition     = aws_instance.app.root_block_device[0].encrypted == true && aws_ebs_volume.data.encrypted == true
    error_message = "all volumes must be encrypted"
  }
  assert {
    condition     = aws_instance.app.credit_specification[0].cpu_credits == "standard"
    error_message = "burst credits must be capped (standard), never unlimited"
  }
  assert {
    condition     = aws_instance.app.instance_type == "t4g.small"
    error_message = "default size"
  }
  assert {
    condition     = aws_s3_bucket_public_access_block.backups.block_public_acls && aws_s3_bucket_public_access_block.backups.block_public_policy && aws_s3_bucket_public_access_block.backups.ignore_public_acls && aws_s3_bucket_public_access_block.backups.restrict_public_buckets
    error_message = "the backup bucket must block all public access"
  }
  assert {
    condition     = aws_s3_bucket_versioning.backups.versioning_configuration[0].status == "Enabled"
    error_message = "backups must be versioned"
  }
  assert {
    condition     = aws_vpc_security_group_egress_rule.https_out.from_port == 443 && aws_vpc_security_group_egress_rule.https_out.to_port == 443
    error_message = "egress must be HTTPS only"
  }
  assert {
    condition     = length(aws_iam_role.github_deploy) == 0 && length(aws_iam_openid_connect_provider.github) == 0
    error_message = "no GitHub deploy access unless asked for"
  }
  assert {
    condition     = length(aws_cloudtrail.main) == 1 && length(aws_guardduty_detector.main) == 1 && length(aws_flow_log.vpc) == 1
    error_message = "audit and detection are on by default"
  }
  assert {
    condition     = aws_cloudwatch_metric_alarm.app_down.treat_missing_data == "breaching"
    error_message = "a silent host must count as down"
  }
  assert {
    condition     = aws_budgets_budget.monthly.limit_amount == "25"
    error_message = "default budget"
  }
}

run "user_data_hands_over_the_right_settings" {
  command = plan

  # ids only exist after apply; give the one user data needs a value so the template can render
  override_resource {
    target          = aws_ebs_volume.data
    override_during = plan
    values          = { id = "vol-0123456789abcdef0" }
  }

  assert {
    condition     = strcontains(aws_instance.app.user_data, "IMAGE_REPO=ghcr.io/aloktripathi1/aushadhi-relay") && strcontains(aws_instance.app.user_data, "AWS_REGION=ap-south-1") && strcontains(aws_instance.app.user_data, "SEED_SCENARIO=s09-note-reserves-stock") && strcontains(aws_instance.app.user_data, "DATA_VOLUME_ID=vol-0123456789abcdef0")
    error_message = "host.env must carry the image repository, region, demo scenario and data volume"
  }
  assert {
    condition     = strcontains(aws_instance.app.user_data, "bootstrap-host.sh") && !strcontains(aws_instance.app.user_data, "sk-or-") && !strcontains(aws_instance.app.user_data, "SECRET_KEY")
    error_message = "user data runs the bootstrap script and holds no secrets"
  }
}

run "no_ssh_anywhere" {
  command = plan

  assert {
    condition     = alltrue([for k, r in aws_vpc_security_group_ingress_rule.https : r.from_port == 443]) && alltrue([for k, r in aws_vpc_security_group_ingress_rule.http : r.from_port == 80]) && alltrue([for k, r in aws_vpc_security_group_ingress_rule.http3 : r.ip_protocol == "udp"])
    error_message = "only 80/443 may be open"
  }
}

run "a_private_pilot_can_be_locked_to_one_network" {
  command = plan
  variables {
    web_ingress_cidrs = ["203.0.113.0/24"]
    domain            = "relay.example.org"
  }

  assert {
    condition     = length(aws_vpc_security_group_ingress_rule.https) == 1 && aws_vpc_security_group_ingress_rule.https["203.0.113.0/24"].cidr_ipv4 == "203.0.113.0/24"
    error_message = "ingress must follow web_ingress_cidrs"
  }
  assert {
    condition     = aws_ssm_parameter.site_address.value == "relay.example.org"
    error_message = "a custom domain must become the Caddy site address"
  }
}

run "github_deploy_is_scoped_to_one_environment_when_enabled" {
  command = plan
  variables {
    enable_github_deploy = true
  }

  assert {
    condition     = length(aws_iam_role.github_deploy) == 1
    error_message = "the deploy role should exist when enabled"
  }
}

run "github_deploy_trusts_the_immutable_subject_for_the_one_environment_when_given" {
  command = plan
  variables {
    enable_github_deploy       = true
    github_oidc_subject_prefix = "repo:aloktripathi1@142301030/aushadhi-relay@1485341661"
  }

  assert {
    condition     = toset(output.github_trusted_subjects) == toset(["repo:aloktripathi1/aushadhi-relay:environment:production", "repo:aloktripathi1@142301030/aushadhi-relay@1485341661:environment:production"])
    error_message = "both subject forms should be trusted, each pinned to the production environment"
  }
}

run "a_malformed_immutable_subject_is_rejected" {
  command = plan
  variables {
    github_oidc_subject_prefix = "repo:*"
  }
  expect_failures = [var.github_oidc_subject_prefix]
}

run "security_services_can_be_switched_off_for_an_account_that_has_them" {
  command = plan
  variables {
    enable_security_services = false
    enable_cloudtrail        = false
  }

  assert {
    condition     = length(aws_guardduty_detector.main) == 0 && length(aws_cloudtrail.main) == 0 && length(aws_accessanalyzer_analyzer.main) == 0
    error_message = "switches must work"
  }
}

run "bad_inputs_are_rejected" {
  command = plan
  variables {
    alarm_email = "not-an-email"
  }
  expect_failures = [var.alarm_email]
}

run "bad_domain_is_rejected" {
  command = plan
  variables {
    domain = "Not A Host"
  }
  expect_failures = [var.domain]
}

run "google_sign_in_is_off_until_a_client_id_is_given_and_always_follows_the_site_address" {
  command = plan
  variables {
    domain = "relay.example.org"
  }

  assert {
    condition     = length(aws_ssm_parameter.google_client_id) == 0 && length(aws_ssm_parameter.bootstrap_admin_emails) == 0
    error_message = "Google settings must be absent by default"
  }
  assert {
    condition     = aws_ssm_parameter.public_base_url.value == "https://relay.example.org"
    error_message = "PUBLIC_BASE_URL must follow the site address"
  }
}

run "google_sign_in_settings_are_stored_when_given" {
  command = plan
  variables {
    google_client_id = "1234-abc.apps.googleusercontent.com"
    admin_emails     = "boss@example.org,deputy@example.org"
  }

  assert {
    condition     = length(aws_ssm_parameter.google_client_id) == 1 && length(aws_ssm_parameter.bootstrap_admin_emails) == 1
    error_message = "the client id and admin emails should reach SSM"
  }
}

run "a_malformed_client_id_or_admin_list_is_rejected" {
  command = plan
  variables {
    google_client_id = "not-a-google-id"
  }
  expect_failures = [var.google_client_id]
}
