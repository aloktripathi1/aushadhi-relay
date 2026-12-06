# One email topic for everything that needs a person: app down, backup stale, host trouble, 5xx
# bursts, budget thresholds, security findings.
resource "aws_sns_topic" "alerts" {
  name = "aushadhi-relay-alerts"
}

data "aws_iam_policy_document" "alerts" {
  statement {
    sid       = "AwsServicesMayPublish"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.alerts.arn]
    principals {
      type        = "Service"
      identifiers = ["cloudwatch.amazonaws.com", "budgets.amazonaws.com", "events.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.me.account_id]
    }
  }
  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["sns:Publish", "sns:Subscribe"]
    resources = [aws_sns_topic.alerts.arn]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_sns_topic_policy" "alerts" {
  arn    = aws_sns_topic.alerts.arn
  policy = data.aws_iam_policy_document.alerts.json
}

resource "aws_sns_topic_subscription" "email" {
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alarm_email
}

locals {
  alarm_actions = [aws_sns_topic.alerts.arn]
  beat_dims     = { Environment = "prod" }
  iid           = aws_instance.app.id
}

# ------------------------------------------------------------------ is it up, is it backed up
resource "aws_cloudwatch_metric_alarm" "app_down" {
  alarm_name          = "aushadhi-app-down"
  alarm_description   = "The public site has not answered /readyz for 5 minutes (or the host stopped reporting)."
  namespace           = "Aushadhi"
  metric_name         = "AppUp"
  dimensions          = local.beat_dims
  statistic           = "Minimum"
  period              = 60
  evaluation_periods  = 5
  datapoints_to_alarm = 5
  comparison_operator = "LessThanThreshold"
  threshold           = 1
  treat_missing_data  = "breaching" # a dead host sends nothing, which must count as down
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "backup_stale" {
  alarm_name          = "aushadhi-backup-stale"
  alarm_description   = "No good database backup for over 30 hours (or the backup timer stopped)."
  namespace           = "Aushadhi"
  metric_name         = "BackupAgeHours"
  dimensions          = local.beat_dims
  statistic           = "Maximum"
  period              = 3600
  evaluation_periods  = 2
  datapoints_to_alarm = 2
  comparison_operator = "GreaterThanThreshold"
  threshold           = 30
  treat_missing_data  = "breaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "backup_failed" {
  alarm_name          = "aushadhi-backup-failed"
  alarm_description   = "A backup run reported failure."
  namespace           = "Aushadhi"
  metric_name         = "BackupSuccess"
  dimensions          = local.beat_dims
  statistic           = "Minimum"
  period              = 3600
  evaluation_periods  = 1
  comparison_operator = "LessThanThreshold"
  threshold           = 1
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
}

# ------------------------------------------------------------------ the host
resource "aws_cloudwatch_metric_alarm" "system_check" {
  alarm_name          = "aushadhi-host-system-check"
  alarm_description   = "AWS reports a hardware or network fault on the host. The instance is recovered automatically."
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed_System"
  dimensions          = { InstanceId = local.iid }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 2
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0
  treat_missing_data  = "notBreaching"
  alarm_actions       = concat(local.alarm_actions, ["arn:${data.aws_partition.this.partition}:automate:${var.region}:ec2:recover"])
}

resource "aws_cloudwatch_metric_alarm" "instance_check" {
  alarm_name          = "aushadhi-host-instance-check"
  alarm_description   = "The operating system is not responding to health checks. The instance is rebooted."
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed_Instance"
  dimensions          = { InstanceId = local.iid }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 5
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0
  treat_missing_data  = "notBreaching"
  alarm_actions       = concat(local.alarm_actions, ["arn:${data.aws_partition.this.partition}:automate:${var.region}:ec2:reboot"])
}

resource "aws_cloudwatch_metric_alarm" "cpu_high" {
  alarm_name          = "aushadhi-cpu-high"
  alarm_description   = "CPU above 80% for 15 minutes."
  namespace           = "AWS/EC2"
  metric_name         = "CPUUtilization"
  dimensions          = { InstanceId = local.iid }
  statistic           = "Average"
  period              = 300
  evaluation_periods  = 3
  comparison_operator = "GreaterThanThreshold"
  threshold           = 80
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "cpu_credits_low" {
  alarm_name          = "aushadhi-cpu-credits-low"
  alarm_description   = "Burst credits nearly spent: the instance is about to be throttled."
  namespace           = "AWS/EC2"
  metric_name         = "CPUCreditBalance"
  dimensions          = { InstanceId = local.iid }
  statistic           = "Minimum"
  period              = 300
  evaluation_periods  = 3
  comparison_operator = "LessThanThreshold"
  threshold           = 20
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "disk_data" {
  alarm_name          = "aushadhi-disk-data-high"
  alarm_description   = "The data volume is over 80% full."
  namespace           = "CWAgent"
  metric_name         = "disk_used_percent"
  dimensions          = { InstanceId = local.iid, path = "/var/lib/aushadhi" }
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 2
  comparison_operator = "GreaterThanThreshold"
  threshold           = 80
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "disk_root" {
  alarm_name          = "aushadhi-disk-root-high"
  alarm_description   = "The root volume is over 80% full (images and logs)."
  namespace           = "CWAgent"
  metric_name         = "disk_used_percent"
  dimensions          = { InstanceId = local.iid, path = "/" }
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 2
  comparison_operator = "GreaterThanThreshold"
  threshold           = 80
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "memory_high" {
  alarm_name          = "aushadhi-memory-high"
  alarm_description   = "Memory above 85% for 10 minutes."
  namespace           = "CWAgent"
  metric_name         = "mem_used_percent"
  dimensions          = { InstanceId = local.iid }
  statistic           = "Average"
  period              = 300
  evaluation_periods  = 2
  comparison_operator = "GreaterThanThreshold"
  threshold           = 85
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
}

# ------------------------------------------------------------------ what the app itself says
resource "aws_cloudwatch_log_metric_filter" "http_5xx" {
  name           = "aushadhi-http-5xx"
  log_group_name = aws_cloudwatch_log_group.app.name
  pattern        = "{ ($.msg = \"request\") && ($.status >= 500) }"
  metric_transformation {
    namespace     = "Aushadhi"
    name          = "Http5xx"
    value         = "1"
    default_value = "0"
  }
}

resource "aws_cloudwatch_log_metric_filter" "http_429" {
  name           = "aushadhi-http-429"
  log_group_name = aws_cloudwatch_log_group.app.name
  pattern        = "{ ($.msg = \"request\") && ($.status = 429) }"
  metric_transformation {
    namespace     = "Aushadhi"
    name          = "RateLimited"
    value         = "1"
    default_value = "0"
  }
}

resource "aws_cloudwatch_log_metric_filter" "app_errors" {
  name           = "aushadhi-app-errors"
  log_group_name = aws_cloudwatch_log_group.app.name
  pattern        = "{ $.level = \"ERROR\" }"
  metric_transformation {
    namespace     = "Aushadhi"
    name          = "AppErrors"
    value         = "1"
    default_value = "0"
  }
}

resource "aws_cloudwatch_metric_alarm" "errors" {
  alarm_name          = "aushadhi-server-errors"
  alarm_description   = "More than 5 server errors (5xx) in 5 minutes."
  namespace           = "Aushadhi"
  metric_name         = "Http5xx"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = 5
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "abuse" {
  alarm_name          = "aushadhi-rate-limit-spike"
  alarm_description   = "Over 200 requests were refused by the rate limiter in 5 minutes: someone is hammering the site."
  namespace           = "Aushadhi"
  metric_name         = "RateLimited"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = 200
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
}

resource "aws_cloudwatch_dashboard" "ops" {
  dashboard_name = "aushadhi-relay"
  dashboard_body = jsonencode({
    widgets = [
      { type = "metric", x = 0, y = 0, width = 12, height = 6, properties = {
        title = "Site answering (1 = yes)", region = var.region, stat = "Minimum", period = 60,
      metrics = [["Aushadhi", "AppUp", "Environment", "prod"]], yAxis = { left = { min = 0, max = 1 } } } },
      { type = "metric", x = 12, y = 0, width = 12, height = 6, properties = {
        title = "Backup age (hours)", region = var.region, stat = "Maximum", period = 3600,
      metrics = [["Aushadhi", "BackupAgeHours", "Environment", "prod"]] } },
      { type = "metric", x = 0, y = 6, width = 12, height = 6, properties = {
        title = "CPU and burst credits", region = var.region, period = 300,
      metrics = [["AWS/EC2", "CPUUtilization", "InstanceId", local.iid], [".", "CPUCreditBalance", ".", ".", { yAxis = "right" }]] } },
      { type = "metric", x = 12, y = 6, width = 12, height = 6, properties = {
        title = "Memory and disk (% used)", region = var.region, period = 300,
        metrics = [["CWAgent", "mem_used_percent", "InstanceId", local.iid],
          ["CWAgent", "disk_used_percent", "InstanceId", local.iid, "path", "/var/lib/aushadhi"],
      ["CWAgent", "disk_used_percent", "InstanceId", local.iid, "path", "/"]] } },
      { type = "metric", x = 0, y = 12, width = 24, height = 6, properties = {
        title = "Server errors, refused requests, app errors", region = var.region, stat = "Sum", period = 300,
      metrics = [["Aushadhi", "Http5xx"], [".", "RateLimited"], [".", "AppErrors"]] } },
    ]
  })
}
