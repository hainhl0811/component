################################################################################
# PRITUNL VPN SERVER RESOURCES
################################################################################

# ------------------------------------------------------------------------------
# IAM Role & Instance Profile for EC2 to allow SSM connection
# ------------------------------------------------------------------------------
resource "aws_iam_role" "pritunl_vpn_sso" {
  name = "${local.product_name}-${local.environment}-pritunl-vpn-sso-role"
  path = "/"

  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [
      {
        Action    = "sts:AssumeRole"
        Effect    = "Allow"
        Principal = { Service = "ec2.amazonaws.com" }
      },
    ]
  })

  tags = local.tags
}

resource "aws_iam_role_policy_attachment" "pritunl_vpn_sso_policy_attach" {
  role       = aws_iam_role.pritunl_vpn_sso.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "pritunl_vpn_sso" {
  name = "${local.product_name}-${local.environment}-pritunl-vpn-sso-profile"
  role = aws_iam_role.pritunl_vpn_sso.name
  tags = local.tags
}

# ------------------------------------------------------------------------------
# Pritunl VPN Server Instance
# ------------------------------------------------------------------------------
resource "aws_instance" "pritunl_vpn" {
  ami           = data.aws_ami.amazon_linux_2023.id
  instance_type = local.instance_type

  key_name  = local.ec2_key_pair_name
  subnet_id = data.terraform_remote_state.vpc_data.outputs.vpc.public_ops_subnet_ids[0]

  iam_instance_profile   = aws_iam_instance_profile.pritunl_vpn_sso.name
  vpc_security_group_ids = [aws_security_group.pritunl_vpn.id]

  associate_public_ip_address = true

  tags = merge(
    local.tags,
    {
      Name = "${local.product_name}-${local.environment}-pritunl-vpn"
    }
  )
}

