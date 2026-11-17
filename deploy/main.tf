data "aws_ssm_parameter" "al2023_arm64" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64"
}

data "aws_vpc" "default" {
  default = true
}

data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }

  filter {
    name   = "default-for-az"
    values = ["true"]
  }
}

resource "aws_ecr_repository" "simulation" {
  name                 = var.name_prefix
  image_tag_mutability = "MUTABLE"
  force_delete         = true

  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_lifecycle_policy" "simulation" {
  repository = aws_ecr_repository.simulation.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the last five images"
      selection = {
        tagStatus   = "any"
        countType   = "imageCountMoreThan"
        countNumber = 5
      }
      action = { type = "expire" }
    }]
  })
}

# No ingress at all: the page is reached through an SSM port forward.
resource "aws_security_group" "simulation" {
  name        = "${var.name_prefix}-instance"
  description = "Simulation demo: no inbound; HTTPS out for SSM and ECR"
  vpc_id      = data.aws_vpc.default.id

  egress {
    description = "HTTPS to SSM, ECR and S3"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_instance" "simulation" {
  ami                         = data.aws_ssm_parameter.al2023_arm64.value
  instance_type               = var.instance_type
  subnet_id                   = sort(data.aws_subnets.default.ids)[0]
  vpc_security_group_ids      = [aws_security_group.simulation.id]
  iam_instance_profile        = aws_iam_instance_profile.simulation.name
  associate_public_ip_address = true
  user_data_replace_on_change = true
  user_data = templatefile("${path.module}/user_data.sh", {
    region     = var.region
    registry   = split("/", aws_ecr_repository.simulation.repository_url)[0]
    repository = aws_ecr_repository.simulation.repository_url
  })

  metadata_options {
    http_tokens = "required"
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = var.volume_gb
    encrypted   = true
  }

  tags = {
    Name = var.name_prefix
  }

  lifecycle {
    ignore_changes = [ami]
  }
}

# Facility runs (part 07): a bigger instance, left stopped between runs so it costs only
# its disk. run-facility.sh starts it, runs one room and stops it again.
resource "aws_instance" "facility" {
  count                       = var.facility_instance_type == "" ? 0 : 1
  ami                         = data.aws_ssm_parameter.al2023_arm64.value
  instance_type               = var.facility_instance_type
  subnet_id                   = sort(data.aws_subnets.default.ids)[0]
  vpc_security_group_ids      = [aws_security_group.simulation.id]
  iam_instance_profile        = aws_iam_instance_profile.simulation.name
  associate_public_ip_address = true
  user_data_replace_on_change = true
  user_data = templatefile("${path.module}/user_data.sh", {
    region     = var.region
    registry   = split("/", aws_ecr_repository.simulation.repository_url)[0]
    repository = aws_ecr_repository.simulation.repository_url
  })

  metadata_options {
    http_tokens = "required"
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = var.facility_volume_gb
    encrypted   = true
  }

  tags = {
    Name = "${var.name_prefix}-facility"
  }

  lifecycle {
    ignore_changes = [ami]
  }
}

resource "aws_ec2_instance_state" "facility" {
  count       = var.facility_instance_type == "" ? 0 : 1
  instance_id = aws_instance.facility[0].id
  state       = "stopped"

  lifecycle {
    # run-facility.sh starts and stops it; don't fight it on the next apply.
    ignore_changes = [state]
  }
}
