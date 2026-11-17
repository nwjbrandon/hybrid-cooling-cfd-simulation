variable "region" {
  description = "Region with hpc7g.16xlarge nodes: check before applying (progress.md, To verify)."
  type        = string
  default     = "ap-southeast-1"
}

variable "availability_zone" {
  description = "Zone for the cluster's subnet: one where hpc7g.16xlarge is offered."
  type        = string
  default     = "ap-southeast-1a"
}

variable "name_prefix" {
  description = "Prefix for every resource name, and the Project tag."
  type        = string
  default     = "engdevt-terminal-cfd"
}

variable "vpc_cidr" {
  description = "Address range of the cluster's VPC."
  type        = string
  default     = "10.42.0.0/16"
}

variable "keep_runs_days" {
  description = "Days run results stay in the bucket before they expire (0 keeps them)."
  type        = number
  default     = 0
}
