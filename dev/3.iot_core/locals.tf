locals {
  product_name = "aismc"
  environment  = "dev"
  region       = data.aws_region.current.name
  account_id   = data.aws_caller_identity.current.account_id

  tags = {
    Environment = local.environment
    Product     = local.product_name
    ManagedBy   = "Terraform"
    Project     = "AIOps-IoC"
    Layer       = "IoT-Core"
  }

  # MQTT topic structure
  mqtt_topics = {
    incidents = "cameras/+/incidents"
    registry  = "cameras/+/registry"
    metrics   = "cameras/+/metrics"
  }
}
