data "terraform_remote_state" "vpc_data" {
  backend = "s3"
  config = {
    bucket = "aismc-platform-terraformstatefile-20251101"
    key    = "aismc-dev/1.networking/terraform.tfstate"
    region = "ap-southeast-1"
  }
}

data "terraform_remote_state" "key_pair_data" {
  backend = "s3"
  config = {
    bucket = "aismc-platform-terraformstatefile-20251101"
    key    = "aismc-dev/0.key_pair/terraform.tfstate"
    region = "ap-southeast-1"
  }
}

data "aws_ami" "amazon_linux_2023" {
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = local.amazon_linux_2023_ami_filter
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }

  filter {
    name   = "architecture"
    values = ["x86_64"]
  }
}

