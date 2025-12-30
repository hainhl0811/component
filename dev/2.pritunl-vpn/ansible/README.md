# Pritunl VPN Installation with Ansible

This directory contains Ansible playbooks to install and configure Pritunl VPN server on the EC2 instance using AWS SSM Session Manager.

## Prerequisites

1. Ansible installed on your local machine (version 7.0+)
2. AWS CLI configured with appropriate credentials
3. IAM permissions for SSM Session Manager and S3 (for file transfers)
4. EC2 instance should be running Amazon Linux 2023 with SSM agent installed
5. Instance must have IAM role with `AmazonSSMManagedInstanceCore` policy attached
6. An S3 bucket for Ansible file transfers (e.g., `smartcity-tools-platform-terraformstatefile-20251101`)

## Setup

### 1. Install Ansible and dependencies

```bash
# Install Ansible
pip install ansible>=7.0.0

# Install AWS SSM connection plugin dependencies
pip install boto3 botocore

# Install amazon.aws collection for aws_ssm connection plugin
ansible-galaxy collection install amazon.aws

# Or install from requirements.txt
pip install -r requirements.txt
ansible-galaxy collection install amazon.aws
```

### 2. Configure AWS credentials

Ensure your AWS credentials are configured, preferably using AWS SSO:

```bash
# Login to AWS SSO
aws sso login --profile xxx_AWSAdministratorAccess
```

### 3. Get the EC2 instance ID

After Terraform creates the instance, get the instance ID:

```bash
# Using AWS CLI
aws ec2 describe-instances \
  --filters "Name=tag:Name,Values=universal-search-ops-pritunl-vpn" \
  --query 'Reservations[*].Instances[*].[InstanceId,State.Name]' \
  --output table --profile xxx_AWSAdministratorAccess

# Or from Terraform output (if configured)
cd ../2.pritunl-vpn
terraform output pritunl_vpn_instance_id
```

### 4. Configure inventory

Update `inventory.yml` with the correct instance ID:

```yaml
pritunl_server:
  ansible_host: "i-0d4423154e0ee011d"  # Replace with actual instance ID
  ansible_aws_ssm_instance_id: "i-0d4423154e0ee011d"  # Replace with actual instance ID
```

### 5. Test SSM connection

Verify you can connect via SSM:

```bash
# Set AWS_PROFILE environment variable
export AWS_PROFILE=xxx_AWSAdministratorAccess

# Test SSM connection manually
aws ssm start-session --target i-0d4423154e0ee011d --profile $AWS_PROFILE

# Test Ansible connection using the helper script
./run.sh all -i inventory.yml -m ping
```

### 6. Run the playbook

**Option 1: Using the run scripts (Recommended)**

```bash
# Make scripts executable
chmod +x run.sh run-playbook.sh

# Test connection
./run.sh all -i inventory.yml -m ping

# Run the playbook
./run-playbook.sh -i inventory.yml playbook.yml
```

**Option 2: Manual execution**

```bash
# Set AWS_PROFILE environment variable
export AWS_PROFILE=xxx_AWSAdministratorAccess

# Run the playbook
ansible-playbook -i inventory.yml playbook.yml
```

## What the playbook does

1. Adds MongoDB 8.0 repository for Amazon Linux 2023
2. Adds Pritunl repository for Amazon Linux 2023
3. Updates system packages using `dnf`
4. Installs required packages:
   - `pritunl` - Pritunl VPN server
   - `pritunl-openvpn` - OpenVPN integration
   - `wireguard-tools` - WireGuard support
   - `mongodb-org` - MongoDB database
5. Enables and starts MongoDB service
6. Enables and starts Pritunl service
7. Displays setup key and default password
8. Configures firewall rules (if firewalld is installed)

## Post-installation

1. Access the Pritunl web interface at: `https://<EC2_PUBLIC_IP>:443`
2. Use the setup key and default password displayed during installation
3. Change the default password immediately
4. Configure your VPN server settings
5. Create users and organizations
6. Generate user profiles for VPN clients

## Security Notes

- The default password should be changed immediately after first login
- Ensure security group allows inbound traffic on ports 443, 80, and 1194/udp
- Consider setting up SSL/TLS certificates for the web interface
- Regularly update Pritunl and MongoDB packages

## Troubleshooting

### AWS Profile/SSM Connection Issues

If you encounter issues with AWS profile or SSM connection:

1. **Ensure `AWS_PROFILE` environment variable is set correctly.**
2. **Verify AWS SSO login:**
   ```bash
   aws sts get-caller-identity --profile $AWS_PROFILE
   ```
3. **Check SSM agent status on instance:**
   ```bash
   aws ssm describe-instance-information \
     --filters "Key=InstanceIds,Values=i-0d4423154e0ee011d" \
     --profile $AWS_PROFILE
   ```
4. **Verify IAM role has SSM permissions:**
   - Instance must have IAM role with `AmazonSSMManagedInstanceCore` policy
   - Check IAM role in Terraform: `ops/2.pritunl-vpn/main.tf`
5. **Check SSM agent logs:**
   ```bash
   # Connect via SSM and check logs
   aws ssm start-session --target i-0d4423154e0ee011d --profile $AWS_PROFILE
   sudo tail -f /var/log/amazon/ssm/amazon-ssm-agent.log
   ```
6. **Verify network connectivity:**
   - Instance must have outbound internet access (for SSM agent)
   - Security group must allow outbound HTTPS (443) to SSM endpoints

### Ansible Connection Issues

If Ansible can't connect:

1. **Check Ansible version:**
   ```bash
   ansible --version
   # Should be 7.0+ for amazon.aws.aws_ssm support
   ```
2. **Verify `amazon.aws` collection is installed:**
   ```bash
   ansible-galaxy collection list | grep "amazon.aws"
   ```
3. **Test with verbose output:**
   ```bash
   ./run.sh all -i inventory.yml -m ping -vvv
   ```

### Package Installation Issues

If package installation fails:

1. **Check repository configuration:**
   ```bash
   # Connect via SSM and verify repo files
   aws ssm start-session --target i-0d4423154e0ee011d --profile $AWS_PROFILE
   cat /etc/yum.repos.d/mongodb-org.repo
   cat /etc/yum.repos.d/pritunl.repo
   ```

2. **Verify GPG keys:**
   ```bash
   # Test GPG key import
   curl -L https://pgp.mongodb.com/server-8.0.asc | gpg --dearmor
   curl -L https://raw.githubusercontent.com/pritunl/pgp/master/pritunl_repo_pub.asc | gpg --dearmor
   ```

3. **Check network connectivity:**
   ```bash
   # Test repository access
   curl -I https://repo.mongodb.org/yum/amazon/2023/mongodb-org/8.0/x86_64/
   curl -I https://repo.pritunl.com/stable/yum/amazonlinux/2023/
   ```

