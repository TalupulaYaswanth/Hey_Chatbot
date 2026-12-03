output "instance_id" {
  description = "EC2 Instance ID (use for SSM Session Manager, Ansible, and GitHub EC2_INSTANCE_ID)."
  value       = aws_instance.builder.id
}

output "availability_zone" {
  description = "Availability zone of the EC2 builder."
  value       = aws_instance.builder.availability_zone
}

output "ssm_connect_command" {
  description = "Keyless AWS Systems Manager Session Manager connect command."
  value       = "aws ssm start-session --region ${var.aws_region} --target ${aws_instance.builder.id}"
}
