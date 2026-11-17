# The standing parts of the whole-terminal cluster (part 08, level C): a network, a
# bucket for runs, a registry of solver images and the nodes' permissions. The
# cluster itself is created per run by run-terminal.sh with AWS ParallelCluster and
# deleted after it, so nothing here costs more than storage while idle.

resource "aws_vpc" "cluster" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = "${var.name_prefix}-vpc" }
}

resource "aws_internet_gateway" "cluster" {
  vpc_id = aws_vpc.cluster.id
}

# One subnet: EFA needs the nodes in one placement group, so one zone.
resource "aws_subnet" "cluster" {
  vpc_id                  = aws_vpc.cluster.id
  cidr_block              = cidrsubnet(var.vpc_cidr, 4, 0)
  availability_zone       = var.availability_zone
  map_public_ip_on_launch = true
  tags                    = { Name = "${var.name_prefix}-subnet" }
}

resource "aws_route_table" "cluster" {
  vpc_id = aws_vpc.cluster.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.cluster.id
  }
}

resource "aws_route_table_association" "cluster" {
  subnet_id      = aws_subnet.cluster.id
  route_table_id = aws_route_table.cluster.id
}

resource "aws_s3_bucket" "runs" {
  bucket_prefix = "${var.name_prefix}-runs-"
  force_destroy = false
}

resource "aws_s3_bucket_public_access_block" "runs" {
  bucket                  = aws_s3_bucket.runs.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "runs" {
  bucket = aws_s3_bucket.runs.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "runs" {
  count  = var.keep_runs_days > 0 ? 1 : 0
  bucket = aws_s3_bucket.runs.id

  rule {
    id     = "expire-runs"
    status = "Enabled"
    filter {}
    expiration {
      days = var.keep_runs_days
    }
  }
}

# One image per release, never overwritten (C48): an old run can be re-run on the
# solver that made it.
resource "aws_ecr_repository" "solver" {
  name                 = "${var.name_prefix}-solver"
  image_tag_mutability = "IMMUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }
}

data "aws_iam_policy_document" "nodes" {
  statement {
    sid       = "Runs"
    actions   = ["s3:GetObject", "s3:PutObject", "s3:ListBucket", "s3:DeleteObject"]
    resources = [aws_s3_bucket.runs.arn, "${aws_s3_bucket.runs.arn}/*"]
  }

  statement {
    sid       = "PullSolver"
    actions   = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"]
    resources = [aws_ecr_repository.solver.arn]
  }

  statement {
    sid       = "EcrLogin"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }
}

resource "aws_iam_policy" "nodes" {
  name   = "${var.name_prefix}-nodes"
  policy = data.aws_iam_policy_document.nodes.json
}

# The node setup script ParallelCluster runs on each node (Apptainer), kept in the
# bucket where the cluster config points to it.
resource "aws_s3_object" "node_setup" {
  bucket = aws_s3_bucket.runs.id
  key    = "cluster/node-setup.sh"
  source = "${path.module}/node-setup.sh"
  etag   = filemd5("${path.module}/node-setup.sh")
}
