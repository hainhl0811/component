output "pritunl_vpn_instance_id" {
  description = "Instance ID of the Pritunl VPN server"
  value       = aws_instance.pritunl_vpn.id
}

output "pritunl_vpn_public_ip" {
  description = "Public IP address of the Pritunl VPN server"
  value       = aws_instance.pritunl_vpn.public_ip
}

output "pritunl_vpn_private_ip" {
  description = "Private IP address of the Pritunl VPN server"
  value       = aws_instance.pritunl_vpn.private_ip
}

