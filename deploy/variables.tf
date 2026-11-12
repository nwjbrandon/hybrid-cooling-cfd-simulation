variable "region" {
  description = "AWS region for the demo instance and its image repository."
  type        = string
  default     = "ap-southeast-1"
}

variable "name_prefix" {
  description = "Prefix for every resource name, and the Project tag."
  type        = string
  default     = "engdevt-simulation-demo"
}

variable "instance_type" {
  description = "Graviton (arm64) instance; 16 vCPU suits the fine mesh."
  type        = string
  default     = "c7g.4xlarge"
}

variable "volume_gb" {
  description = "Root volume size; each fine run keeps about 1 GB of case files."
  type        = number
  default     = 50
}
