locals {
  product_name = "aismc"
  environment  = "ops"

  tags = {
    Environment = local.environment
    Product     = local.product_name
    ManagedBy   = "Terraform"
  }
  ec2_key_pair_name = data.terraform_remote_state.key_pair_data.outputs.key_pair_name
  instance_type      = "t3.small"

  # Amazon Linux 2023 AMI filter
  # Use Amazon Linux 2023 (has Python 3.9+ by default)
  amazon_linux_2023_ami_filter = ["al2023-ami-*-x86_64"]
}

