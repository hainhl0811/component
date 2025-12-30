#!/bin/bash

# Script to run Ansible commands with AWS profile configuration
# Usage: 
#   ./run.sh all -i inventory.yml -m ping
#   ./run.sh pritunl_servers -i inventory.yml -m ping

set -e

# AWS Profile
export AWS_PROFILE=435614293295_AWSAdministratorAccess
export AWS_REGION=ap-southeast-1
export AWS_DEFAULT_REGION=ap-southeast-1

# Check if arguments are provided
if [ $# -eq 0 ]; then
    echo "Usage: ./run.sh <host-pattern> [ansible-options]"
    echo ""
    echo "Examples:"
    echo "  ./run.sh all -i inventory.yml -m ping"
    echo "  ./run.sh pritunl_servers -i inventory.yml -m ping"
    echo "  ./run.sh all -i inventory.yml -m shell -a 'hostname'"
    echo ""
    echo "To run playbooks, use:"
    echo "  ./run-playbook.sh -i inventory.yml playbook.yml"
    exit 1
fi

# Verify AWS SSO login
echo "Checking AWS SSO login status..."
if ! aws sts get-caller-identity --profile "$AWS_PROFILE" &>/dev/null; then
    echo "AWS SSO session expired. Please login:"
    echo "aws sso login --profile $AWS_PROFILE"
    exit 1
fi

echo "Using AWS Profile: $AWS_PROFILE"
aws sts get-caller-identity --profile "$AWS_PROFILE"

# Run ansible command
echo ""
echo "Running: ansible $@"
echo ""

# Check if amazon.aws collection is installed
if ! ansible-galaxy collection list | grep -q "amazon.aws"; then
    echo "WARNING: amazon.aws collection not found. Installing..."
    ansible-galaxy collection install amazon.aws
fi

ansible "$@"

