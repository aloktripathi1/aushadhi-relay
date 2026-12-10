output "instance_id" {
  description = "Pass to deploy-remote.sh and to Session Manager."
  value       = aws_instance.app.id
}

output "public_ip" {
  description = "Create an A record to this address if you set var.domain."
  value       = aws_eip.app.public_ip
}

output "site_url" {
  value = "https://${local.site_address}"
}

output "google_redirect_uri" {
  description = "Paste this into the Google OAuth client's Authorised redirect URIs (exactly)."
  value       = "https://${local.site_address}/auth/google/callback"
}

output "backup_bucket" {
  value = aws_s3_bucket.backups.bucket
}

output "data_volume_id" {
  value = aws_ebs_volume.data.id
}

output "log_group" {
  value = aws_cloudwatch_log_group.app.name
}

output "alerts_topic_arn" {
  value = aws_sns_topic.alerts.arn
}

output "github_deploy_role_arn" {
  description = "Set as the AWS_DEPLOY_ROLE_ARN variable of the GitHub `production` environment."
  value       = var.enable_github_deploy ? aws_iam_role.github_deploy[0].arn : null
}

output "next_steps" {
  value = <<-EOT
    1. Confirm the subscription email AWS just sent to ${var.alarm_email} (alarms stay silent until you do).
    2. Create the secrets:   deploy/scripts/put-secrets.sh --region ${var.region}
    3. Wait ~5 minutes for first boot, then check:
         aws ssm start-session --target ${aws_instance.app.id}   (then: sudo tail /var/log/aushadhi-bootstrap.log)
    4. Deploy a release:     deploy/scripts/deploy-remote.sh --instance ${aws_instance.app.id} --region ${var.region} --sha <commit> --image <repo@sha256:digest>
    5. Open ${"https://${local.site_address}"}
    6. Google sign-in (optional): see docs/08-deployment.md. Redirect URI to register:
         https://${local.site_address}/auth/google/callback
  EOT
}

output "github_trusted_subjects" {
  description = "The GitHub OIDC subjects the deploy role accepts (each pinned to one environment)."
  value       = var.enable_github_deploy ? local.github_trusted_subjects : []
}
