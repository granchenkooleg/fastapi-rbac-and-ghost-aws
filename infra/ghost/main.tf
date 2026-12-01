provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project   = var.name_prefix
      ManagedBy = "terraform"
    }
  }
}

data "aws_vpc" "default" {
  default = true
}

# Latest Amazon Linux 2023 AMI (SSM agent preinstalled).
data "aws_ssm_parameter" "al2023" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

# --- Network: HTTP in for readers, nothing else. No port 22. ---

resource "aws_security_group" "ghost" {
  name        = "${var.name_prefix}-web"
  description = "Ghost blog: HTTP only, no SSH (admin via SSM)"
  vpc_id      = data.aws_vpc.default.id
}

resource "aws_vpc_security_group_ingress_rule" "http_v4" {
  security_group_id = aws_security_group.ghost.id
  description       = "HTTP for blog readers"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_vpc_security_group_ingress_rule" "http_v6" {
  security_group_id = aws_security_group.ghost.id
  description       = "HTTP for blog readers (IPv6)"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
  cidr_ipv6         = "::/0"
}

# Outbound is needed for SSM endpoints, package installs and image pulls.
resource "aws_vpc_security_group_egress_rule" "all_v4" {
  security_group_id = aws_security_group.ghost.id
  description       = "All outbound"
  ip_protocol       = "-1"
  cidr_ipv4         = "0.0.0.0/0"
}

# --- IAM: lets the SSM agent register the instance for Session Manager. ---

data "aws_iam_policy_document" "ec2_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "ssm" {
  name               = "${var.name_prefix}-ssm"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume.json
}

resource "aws_iam_role_policy_attachment" "ssm_core" {
  role       = aws_iam_role.ssm.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "ssm" {
  name = "${var.name_prefix}-ssm"
  role = aws_iam_role.ssm.name
}

# --- Compute ---

# Allocated before the instance so its address can be baked into Ghost's url.
resource "aws_eip" "ghost" {
  domain = "vpc"
  tags   = { Name = "${var.name_prefix}-eip" }
}

resource "aws_instance" "ghost" {
  ami                    = data.aws_ssm_parameter.al2023.value
  instance_type          = var.instance_type
  vpc_security_group_ids = [aws_security_group.ghost.id]
  iam_instance_profile   = aws_iam_instance_profile.ssm.name
  # No key_name: there is no SSH key pair at all.

  user_data = templatefile("${path.module}/user_data.sh.tftpl", {
    public_url  = "http://${aws_eip.ghost.public_ip}"
    eip_address = aws_eip.ghost.public_ip
  })
  user_data_replace_on_change = true

  metadata_options {
    http_tokens   = "required" # IMDSv2 only
    http_endpoint = "enabled"
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = 20
    encrypted   = true
  }

  tags = { Name = "${var.name_prefix}-blog" }

  # The AMI parameter moves with every AL2023 release; don't replace the
  # running blog (and its data) just because a newer AMI exists.
  lifecycle {
    ignore_changes = [ami]
  }

  depends_on = [aws_iam_role_policy_attachment.ssm_core]
}

resource "aws_eip_association" "ghost" {
  instance_id   = aws_instance.ghost.id
  allocation_id = aws_eip.ghost.id
}
