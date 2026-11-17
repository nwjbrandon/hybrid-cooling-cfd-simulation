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

variable "facility_instance_type" {
  description = <<-EOT
    A second, bigger Graviton instance for facility runs (a departure hall needs about
    8 GB and hours on 8 cores), created stopped and started only for a run by
    run-facility.sh. Empty: none. c7g.16xlarge (64 vCPU, 128 GB) is in most regions;
    hpc7g.16xlarge only in some, so check the region first.
  EOT
  type        = string
  default     = ""
}

variable "facility_volume_gb" {
  description = "Root volume of the facility instance: a hall's case is several GB."
  type        = number
  default     = 200
}
