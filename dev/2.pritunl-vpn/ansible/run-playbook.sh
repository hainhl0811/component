#!/bin/bash

# Script to run Ansible playbooks with AWS profile configuration
# Usage: ./run-playbook.sh -i inventory.yml playbook.yml

set -e

# AWS Profile
export AWS_PROFILE=037776138283_AWSAdministratorAccess
export AWS_REGION=ap-southeast-1
export AWS_DEFAULT_REGION=ap-southeast-1

# Check if arguments are provided
if [ $# -eq 0 ]; then
    echo "Usage: ./run-playbook.sh [ansible-playbook-options] playbook.yml"
    echo ""
    echo "Examples:"
    echo "  ./run-playbook.sh -i inventory.yml playbook.yml"
    echo "  ./run-playbook.sh -i inventory.yml playbook.yml --check"
    echo "  ./run-playbook.sh -i inventory.yml playbook.yml -v"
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

# Run ansible-playbook command
echo ""
echo "Running: ansible-playbook $@"
echo ""

# Check if amazon.aws collection is installed
if ! ansible-galaxy collection list | grep -q "amazon.aws"; then
    echo "WARNING: amazon.aws collection not found. Installing..."
    ansible-galaxy collection install amazon.aws
fi

ansible-playbook "$@"

