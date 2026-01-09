# ============================================================================
# Device Inventory Pipeline - IoT Rule + Lambda InventoryWriter
# ============================================================================
# Purpose: Route device inventory messages from IoT Core to DynamoDB
# Topic: aismc/+/inventory (site_id wildcard)
# Flow: Greengrass → IoT Core → IoT Rule → Lambda → DynamoDB
# ============================================================================

# ============================================================================
# Lambda Function: InventoryWriter
# ============================================================================

# IAM Role for Lambda
resource "aws_iam_role" "inventory_writer_lambda" {
  name = "${local.product_name}-${local.environment}-inventory-writer-lambda-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Principal = {
          Service = "lambda.amazonaws.com"
        }
        Action = "sts:AssumeRole"
      }
    ]
  })

  tags = local.tags
}

# Lambda execution policy
resource "aws_iam_role_policy" "inventory_writer_lambda_policy" {
  name = "${local.product_name}-${local.environment}-inventory-writer-policy"
  role = aws_iam_role.inventory_writer_lambda.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "logs:CreateLogGroup",
          "logs:CreateLogStream",
          "logs:PutLogEvents"
        ]
        Resource = "arn:aws:logs:${local.region}:${local.account_id}:log-group:/aws/lambda/${local.product_name}-${local.environment}-inventory-writer:*"
      },
      {
        Effect = "Allow"
        Action = [
          "dynamodb:PutItem",
          "dynamodb:UpdateItem"
        ]
        Resource = "arn:aws:dynamodb:${local.region}:${local.account_id}:table/${local.product_name}-${local.environment}-device-inventory"
      }
    ]
  })
}

# Lambda function
data "archive_file" "inventory_writer" {
  type        = "zip"
  source_file = "${path.module}/../7.lambda_analytics/lambda/inventory-writer/index.py"
  output_path = "${path.module}/../7.lambda_analytics/lambda/inventory-writer.zip"
}

resource "aws_lambda_function" "inventory_writer" {
  function_name = "${local.product_name}-${local.environment}-inventory-writer"
  role          = aws_iam_role.inventory_writer_lambda.arn
  handler       = "index.lambda_handler"
  runtime       = "python3.12"
  timeout       = 30
  memory_size   = 256

  filename         = data.archive_file.inventory_writer.output_path
  source_code_hash = data.archive_file.inventory_writer.output_base64sha256

  environment {
    variables = {
      DYNAMODB_TABLE = "${local.product_name}-${local.environment}-device-inventory"
      LOG_LEVEL      = "INFO"
    }
  }

  tags = merge(local.tags, {
    Component = "InventoryWriter"
    Purpose   = "Write device inventory to DynamoDB"
  })
}

# CloudWatch Log Group
resource "aws_cloudwatch_log_group" "inventory_writer" {
  name              = "/aws/lambda/${aws_lambda_function.inventory_writer.function_name}"
  retention_in_days = 7

  tags = local.tags
}

# Lambda permission for IoT Rule
resource "aws_lambda_permission" "allow_iot_inventory" {
  statement_id  = "AllowExecutionFromIoTInventory"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.inventory_writer.function_name
  principal     = "iot.amazonaws.com"
  source_arn    = aws_iot_topic_rule.device_inventory_rule.arn
}

# ============================================================================
# IoT Rule: Route Inventory Messages to Lambda
# ============================================================================

# IAM Role for IoT Rule
resource "aws_iam_role" "iot_inventory_rule" {
  name = "${local.product_name}-${local.environment}-iot-inventory-rule-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Principal = {
          Service = "iot.amazonaws.com"
        }
        Action = "sts:AssumeRole"
      }
    ]
  })

  tags = local.tags
}

# IoT Rule policy
resource "aws_iam_role_policy" "iot_inventory_rule_policy" {
  name = "${local.product_name}-${local.environment}-iot-inventory-policy"
  role = aws_iam_role.iot_inventory_rule.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "lambda:InvokeFunction"
        ]
        Resource = aws_lambda_function.inventory_writer.arn
      }
    ]
  })
}

# IoT Topic Rule
resource "aws_iot_topic_rule" "device_inventory_rule" {
  name        = "${local.product_name}_${local.environment}_device_inventory_rule"
  description = "Route device inventory messages from Greengrass to Lambda InventoryWriter"
  enabled     = true

  sql         = "SELECT * FROM 'aismc/+/inventory'"
  sql_version = "2016-03-23"

  lambda {
    function_arn = aws_lambda_function.inventory_writer.arn
  }

  error_action {
    cloudwatch_logs {
      log_group_name = aws_cloudwatch_log_group.iot_inventory_rule_errors.name
      role_arn       = aws_iam_role.iot_inventory_rule.arn
    }
  }

  tags = merge(local.tags, {
    Rule    = "DeviceInventory"
    Topic   = "aismc/+/inventory"
    Purpose = "Route inventory to DynamoDB via Lambda"
  })
}

# CloudWatch Log Group for IoT Rule errors
resource "aws_cloudwatch_log_group" "iot_inventory_rule_errors" {
  name              = "/aws/iot/rules/${local.product_name}_${local.environment}_device_inventory_rule/errors"
  retention_in_days = 7

  tags = local.tags
}

# ============================================================================
# Outputs
# ============================================================================

output "inventory_writer_lambda_arn" {
  description = "ARN of InventoryWriter Lambda function"
  value       = aws_lambda_function.inventory_writer.arn
}

output "inventory_writer_lambda_name" {
  description = "Name of InventoryWriter Lambda function"
  value       = aws_lambda_function.inventory_writer.function_name
}

output "device_inventory_iot_rule_arn" {
  description = "ARN of Device Inventory IoT Rule"
  value       = aws_iot_topic_rule.device_inventory_rule.arn
}

output "device_inventory_iot_rule_name" {
  description = "Name of Device Inventory IoT Rule"
  value       = aws_iot_topic_rule.device_inventory_rule.name
}
