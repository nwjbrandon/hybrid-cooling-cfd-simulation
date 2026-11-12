output "instance_id" {
  description = "Target for the SSM port forward and commands."
  value       = aws_instance.simulation.id
}

output "ecr_repository_url" {
  description = "Where to push the image."
  value       = aws_ecr_repository.simulation.repository_url
}

output "region" {
  description = "Region of the instance and repository."
  value       = var.region
}
