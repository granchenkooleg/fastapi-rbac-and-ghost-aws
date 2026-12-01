variable "region" {
  description = "AWS region to deploy into."
  type        = string
  default     = "eu-central-1"
}

variable "instance_type" {
  description = "EC2 instance type (Ghost + MySQL 8 need ~2 GB RAM)."
  type        = string
  default     = "t3.small"
}

variable "name_prefix" {
  description = "Prefix for resource names and tags."
  type        = string
  default     = "ghost"
}
