output "blog_url" {
  description = "Public blog URL."
  value       = "http://${aws_eip.ghost.public_ip}"
}

output "instance_id" {
  value = aws_instance.ghost.id
}

output "region" {
  value = var.region
}

output "ssm_shell_cmd" {
  description = "Open a shell on the instance via Session Manager."
  value       = "aws ssm start-session --region ${var.region} --target ${aws_instance.ghost.id}"
}

output "ssm_admin_tunnel_cmd" {
  description = "Forward localhost:8080 to the admin nginx; then open http://localhost:8080/ghost"
  value       = "aws ssm start-session --region ${var.region} --target ${aws_instance.ghost.id} --document-name AWS-StartPortForwardingSession --parameters portNumber=8080,localPortNumber=8080"
}
