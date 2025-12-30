# ------------------------------------------------------------------------------
# Security Group for Pritunl VPN Server
# ------------------------------------------------------------------------------
resource "aws_security_group" "pritunl_vpn" {
  name        = "${local.product_name}-${local.environment}-pritunl-vpn-sg"
  description = "Security group for Pritunl VPN server"
  vpc_id      = data.terraform_remote_state.vpc_data.outputs.vpc.vpc_id

  ingress {
    from_port   = 1194
    to_port     = 1194
    protocol    = "udp"
    cidr_blocks = ["0.0.0.0/0"]
    description = "OpenVPN UDP port"
  }

  ingress {
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
    description = "Pritunl web interface HTTPS"
  }

  ingress {
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
    description = "HTTP redirect"
  }

  ingress {
    from_port   = 10905
    to_port     = 10905
    protocol    = "udp"
    cidr_blocks = ["0.0.0.0/0"]
    description = "Pritunl WireGuard UDP port"
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
    description = "Allow all outbound traffic"
  }

  tags = merge(
    local.tags,
    {
      Name = "${local.product_name}-${local.environment}-pritunl-vpn-sg"
    }
  )
}

