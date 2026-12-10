# What the instance may do: read its own configuration, write backups, write logs and metrics.
# Nothing else. It cannot delete backups, read other buckets, or change IAM.
data "aws_iam_policy_document" "ec2_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "instance" {
  name               = "aushadhi-relay-instance"
  assume_role_policy = data.aws_iam_policy_document.ec2_trust.json
}

# Session Manager: shell access and Run Command with no open port and no key pair.
resource "aws_iam_role_policy_attachment" "ssm_core" {
  role       = aws_iam_role.instance.name
  policy_arn = "arn:${data.aws_partition.this.partition}:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

locals {
  param_path = "/aushadhi/prod"
  param_arn  = "arn:${data.aws_partition.this.partition}:ssm:${var.region}:${data.aws_caller_identity.me.account_id}:parameter${local.param_path}"
}

data "aws_iam_policy_document" "instance" {
  statement {
    sid     = "ReadOwnConfiguration"
    actions = ["ssm:GetParametersByPath", "ssm:GetParameters", "ssm:GetParameter"]
    resources = [
      local.param_arn,
      "${local.param_arn}/*",
    ]
  }
  statement {
    sid     = "DecryptOwnSecrets"
    actions = ["kms:Decrypt"]
    # The account's SSM-managed key. Its alias does not exist until first use, so match by service
    # instead of looking it up: the condition below confines this to Parameter Store calls.
    resources = ["arn:${data.aws_partition.this.partition}:kms:${var.region}:${data.aws_caller_identity.me.account_id}:key/*"]
    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["ssm.${var.region}.amazonaws.com"]
    }
  }
  statement {
    sid       = "AddAndReadBackups"
    actions   = ["s3:PutObject", "s3:GetObject"]
    resources = ["${aws_s3_bucket.backups.arn}/db/*"]
  }
  statement {
    sid       = "ListBackups"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.backups.arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["db/*"]
    }
  }
  statement {
    sid       = "WriteContainerLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.app.arn}:*"]
  }
  statement {
    sid       = "PublishOwnMetrics"
    actions   = ["cloudwatch:PutMetricData"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "cloudwatch:namespace"
      values   = ["Aushadhi", "CWAgent"]
    }
  }
}

resource "aws_iam_role_policy" "instance" {
  name   = "aushadhi-relay-instance"
  role   = aws_iam_role.instance.id
  policy = data.aws_iam_policy_document.instance.json
}

resource "aws_iam_instance_profile" "instance" {
  name = "aushadhi-relay-instance"
  role = aws_iam_role.instance.name
}

# ---------------------------------------------------------------- optional: deploys from GitHub
# GitHub proves who it is with a short-lived token (OIDC), so no AWS key is ever stored there. The
# role works only for the `production` Environment of this repository (where a human must
# approve), and can do one thing: run a command on this one instance through Run Command.
resource "aws_iam_openid_connect_provider" "github" {
  count          = var.enable_github_deploy && var.create_github_oidc_provider ? 1 : 0
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_openid_connect_provider" "github" {
  count = var.enable_github_deploy && !var.create_github_oidc_provider ? 1 : 0
  url   = "https://token.actions.githubusercontent.com"
}

locals {
  github_oidc_arn = var.enable_github_deploy ? (
    var.create_github_oidc_provider ? aws_iam_openid_connect_provider.github[0].arn : data.aws_iam_openid_connect_provider.github[0].arn
  ) : ""
}

locals {
  github_trusted_subjects = compact([
    "repo:${var.github_repo}:environment:${var.github_environment}",
    var.github_oidc_subject_prefix == "" ? "" : "${var.github_oidc_subject_prefix}:environment:${var.github_environment}",
  ])
}

data "aws_iam_policy_document" "github_trust" {
  count = var.enable_github_deploy ? 1 : 0
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [local.github_oidc_arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = local.github_trusted_subjects
    }
  }
}

resource "aws_iam_role" "github_deploy" {
  count                = var.enable_github_deploy ? 1 : 0
  name                 = "aushadhi-relay-github-deploy"
  assume_role_policy   = data.aws_iam_policy_document.github_trust[0].json
  max_session_duration = 3600
}

data "aws_iam_policy_document" "github_deploy" {
  count = var.enable_github_deploy ? 1 : 0
  statement {
    sid     = "RunTheDeployCommandOnThisInstanceOnly"
    actions = ["ssm:SendCommand"]
    resources = [
      "arn:${data.aws_partition.this.partition}:ec2:${var.region}:${data.aws_caller_identity.me.account_id}:instance/${aws_instance.app.id}",
      "arn:${data.aws_partition.this.partition}:ssm:${var.region}::document/AWS-RunShellScript",
    ]
  }
  statement {
    sid       = "ReadTheResult"
    actions   = ["ssm:GetCommandInvocation", "ssm:ListCommandInvocations"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "github_deploy" {
  count  = var.enable_github_deploy ? 1 : 0
  role   = aws_iam_role.github_deploy[0].id
  policy = data.aws_iam_policy_document.github_deploy[0].json
}
