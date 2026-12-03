variable "aws_region" {
  description = "AWS region for Hey Chatbot EC2 build/deploy workstation."
  type        = string
  default     = "ap-south-1"
}

variable "project_name" {
  description = "Project prefix for naming and scoped IAM permissions."
  type        = string
  default     = "hey-chatbot"
}

variable "environment" {
  description = "Deployment environment tag."
  type        = string
  default     = "prod"
}

variable "instance_type" {
  description = "EC2 instance type."
  type        = string
  default     = "t3.small"
}

variable "root_volume_size_gb" {
  description = "Encrypted gp3 root EBS volume size in GiB (for Docker + SAM builds)."
  type        = number
  default     = 30
}

variable "repo_url" {
  description = "Git repository URL cloned onto the EC2 instance."
  type        = string
  default     = "https://github.com/TalupulaYaswanth/Hey_Chatbot.git"
}
