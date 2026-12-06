# A dedicated VPC with one public subnet: no NAT gateway (it costs more than the instance), and
# the security group is the only door.
resource "aws_vpc" "main" {
  cidr_block           = "10.20.0.0/16"
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = "aushadhi-relay" }
}

# The VPC's default security group allows everything between its members. Empty it, so nothing
# ever lands in it by accident.
resource "aws_default_security_group" "default" {
  vpc_id = aws_vpc.main.id
  tags   = { Name = "aushadhi-relay-default-closed" }
}

resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id
  tags   = { Name = "aushadhi-relay" }
}

resource "aws_subnet" "public" {
  vpc_id                  = aws_vpc.main.id
  cidr_block              = "10.20.1.0/24"
  availability_zone       = "${var.region}${var.availability_zone_suffix}"
  map_public_ip_on_launch = false # the instance gets an Elastic IP explicitly
  tags                    = { Name = "aushadhi-relay-public" }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main.id
  }
  tags = { Name = "aushadhi-relay-public" }
}

resource "aws_route_table_association" "public" {
  subnet_id      = aws_subnet.public.id
  route_table_id = aws_route_table.public.id
}

resource "aws_security_group" "web" {
  name        = "aushadhi-relay-web"
  description = "HTTPS and the HTTP redirect in; HTTPS out. No SSH: administration is through Session Manager."
  vpc_id      = aws_vpc.main.id
  tags        = { Name = "aushadhi-relay-web" }
}

resource "aws_vpc_security_group_ingress_rule" "http" {
  for_each          = toset(var.web_ingress_cidrs)
  security_group_id = aws_security_group.web.id
  description       = "HTTP (certificate challenge and redirect to HTTPS)"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
  cidr_ipv4         = each.value
}

resource "aws_vpc_security_group_ingress_rule" "https" {
  for_each          = toset(var.web_ingress_cidrs)
  security_group_id = aws_security_group.web.id
  description       = "HTTPS"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = each.value
}

resource "aws_vpc_security_group_ingress_rule" "http3" {
  for_each          = toset(var.web_ingress_cidrs)
  security_group_id = aws_security_group.web.id
  description       = "HTTP/3 (QUIC)"
  ip_protocol       = "udp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = each.value
}

# Everything this host talks to is HTTPS: package mirrors, GitHub and GHCR, Let's Encrypt, AWS
# APIs and (in pilot mode) the LLM provider. DNS and time sync use the VPC resolver and the
# link-local time service, which security groups do not filter.
resource "aws_vpc_security_group_egress_rule" "https_out" {
  security_group_id = aws_security_group.web.id
  description       = "HTTPS to the internet"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_cloudwatch_log_group" "flow" {
  count             = var.enable_vpc_flow_logs ? 1 : 0
  name              = "/aushadhi/prod/vpc-flow"
  retention_in_days = var.log_retention_days
}

data "aws_iam_policy_document" "flow_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["vpc-flow-logs.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.me.account_id]
    }
  }
}

resource "aws_iam_role" "flow" {
  count              = var.enable_vpc_flow_logs ? 1 : 0
  name               = "aushadhi-relay-vpc-flow"
  assume_role_policy = data.aws_iam_policy_document.flow_trust.json
}

data "aws_iam_policy_document" "flow_write" {
  count = var.enable_vpc_flow_logs ? 1 : 0
  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
    resources = ["${aws_cloudwatch_log_group.flow[0].arn}:*"]
  }
}

resource "aws_iam_role_policy" "flow" {
  count  = var.enable_vpc_flow_logs ? 1 : 0
  role   = aws_iam_role.flow[0].id
  policy = data.aws_iam_policy_document.flow_write[0].json
}

resource "aws_flow_log" "vpc" {
  count                    = var.enable_vpc_flow_logs ? 1 : 0
  vpc_id                   = aws_vpc.main.id
  traffic_type             = "ALL"
  log_destination_type     = "cloud-watch-logs"
  log_destination          = aws_cloudwatch_log_group.flow[0].arn
  iam_role_arn             = aws_iam_role.flow[0].arn
  max_aggregation_interval = 600
}
