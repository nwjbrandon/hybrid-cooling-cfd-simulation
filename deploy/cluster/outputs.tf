output "region" {
  value = var.region
}

output "subnet_id" {
  value = aws_subnet.cluster.id
}

output "runs_bucket" {
  value = aws_s3_bucket.runs.id
}

output "solver_repository" {
  value = aws_ecr_repository.solver.repository_url
}

output "node_policy_arn" {
  value = aws_iam_policy.nodes.arn
}

output "node_setup_uri" {
  value = "s3://${aws_s3_bucket.runs.id}/${aws_s3_object.node_setup.key}"
}
