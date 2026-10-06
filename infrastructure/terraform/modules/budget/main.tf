variable "name" {
  type = string
}

variable "amount_usd" {
  type = number
}

variable "alert_email" {
  type = string
}

resource "aws_budgets_budget" "sandbox" {
  name         = "${var.name}-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.amount_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  dynamic "notification" {
    for_each = {
      actual    = { threshold = 80, type = "ACTUAL" }
      projected = { threshold = 100, type = "FORECASTED" }
    }
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value.threshold
      threshold_type             = "PERCENTAGE"
      notification_type          = notification.value.type
      subscriber_email_addresses = [var.alert_email]
    }
  }
}
