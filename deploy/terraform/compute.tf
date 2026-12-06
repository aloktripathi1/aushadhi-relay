data "aws_ssm_parameter" "al2023_arm64" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64"
}

# PostgreSQL data and TLS certificates live on their own volume, so replacing the instance (a new
# AMI, a bad host) never touches the data. Terraform refuses to destroy it.
resource "aws_ebs_volume" "data" {
  availability_zone = aws_subnet.public.availability_zone
  size              = var.data_volume_gb
  type              = "gp3"
  encrypted         = true
  tags = {
    Name   = "aushadhi-relay-data"
    Backup = "aushadhi" # picked up by the daily snapshot policy
  }
  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_eip" "app" {
  domain = "vpc"
  tags   = { Name = "aushadhi-relay" }
}

locals {
  site_address = var.domain != "" ? var.domain : "${replace(aws_eip.app.public_ip, ".", "-")}.sslip.io"
}

resource "aws_instance" "app" {
  ami                    = data.aws_ssm_parameter.al2023_arm64.value
  instance_type          = var.instance_type
  subnet_id              = aws_subnet.public.id
  vpc_security_group_ids = [aws_security_group.web.id]
  iam_instance_profile   = aws_iam_instance_profile.instance.name
  ebs_optimized          = true
  monitoring             = true

  # Containers must not be able to reach the instance's credentials: IMDSv2 only, one network hop.
  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
    instance_metadata_tags      = "disabled"
  }

  root_block_device {
    volume_type           = "gp3"
    volume_size           = var.root_volume_gb
    encrypted             = true
    delete_on_termination = true
    tags                  = { Name = "aushadhi-relay-root" }
  }

  # A burstable CPU that cannot run up a bill: when credits run out it slows down instead.
  credit_specification {
    cpu_credits = "standard"
  }

  disable_api_termination = true

  user_data = templatefile("${path.module}/user_data.sh.tftpl", {
    region        = var.region
    log_group     = aws_cloudwatch_log_group.app.name
    backup_bucket = aws_s3_bucket.backups.bucket
    image_repo    = var.image_repo
    git_repo_url  = var.git_repo_url
    git_ref       = var.git_ref
    seed_scenario = var.seed_scenario
    data_volume   = aws_ebs_volume.data.id
  })

  tags = { Name = "aushadhi-relay" }

  lifecycle {
    # Patches arrive in place (automatic security updates), not by replacing the machine, and the
    # first-boot script runs once. New AMIs and script edits must not trigger a rebuild.
    ignore_changes = [ami, user_data]
  }
}

resource "aws_volume_attachment" "data" {
  device_name                    = "/dev/sdf"
  volume_id                      = aws_ebs_volume.data.id
  instance_id                    = aws_instance.app.id
  stop_instance_before_detaching = true
}

resource "aws_eip_association" "app" {
  instance_id   = aws_instance.app.id
  allocation_id = aws_eip.app.id
}

# Daily snapshots of the data volume, as a second layer under the nightly dump.
data "aws_iam_policy_document" "dlm_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["dlm.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "dlm" {
  name               = "aushadhi-relay-snapshots"
  assume_role_policy = data.aws_iam_policy_document.dlm_trust.json
}

resource "aws_iam_role_policy_attachment" "dlm" {
  role       = aws_iam_role.dlm.name
  policy_arn = "arn:${data.aws_partition.this.partition}:iam::aws:policy/service-role/AWSDataLifecycleManagerServiceRole"
}

resource "aws_dlm_lifecycle_policy" "snapshots" {
  description        = "Daily snapshots of the Aushadhi Relay data volume"
  execution_role_arn = aws_iam_role.dlm.arn
  state              = "ENABLED"

  policy_details {
    resource_types = ["VOLUME"]
    target_tags    = { Backup = "aushadhi" }

    schedule {
      name = "daily"
      create_rule {
        interval      = 24
        interval_unit = "HOURS"
        times         = ["20:30"]
      }
      retain_rule {
        count = 7
      }
      copy_tags = true
    }
  }
}
