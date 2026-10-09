resource "aws_lb" "public" {
  name                       = var.name
  internal                   = false
  load_balancer_type         = "application"
  security_groups            = [aws_security_group.ingress.id]
  subnets                    = values(var.network.public_subnets)
  drop_invalid_header_fields = true
  enable_deletion_protection = var.production
  desync_mitigation_mode     = "strictest"
  idle_timeout               = 90

  dynamic "access_logs" {
    for_each = var.alb_log_bucket == null ? [] : [var.alb_log_bucket]
    content {
      enabled = true
      bucket  = access_logs.value
      prefix  = "alb"
    }
  }
}

resource "aws_lb_target_group" "frontend" {
  for_each    = { portal = "/livez", control = "/readyz" }
  name        = "${var.name}-${each.key}"
  port        = 8443
  protocol    = "HTTPS"
  target_type = "ip"
  vpc_id      = var.network.vpc_id
  health_check {
    protocol = "HTTPS"
    path     = each.value
    matcher  = "200"
  }
}

resource "aws_lb_listener" "https" {
  load_balancer_arn = aws_lb.public.arn
  port              = 443
  protocol          = "HTTPS"
  certificate_arn   = var.config.acm_certificate_arn
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  default_action {
    type = "fixed-response"
    fixed_response {
      content_type = "text/plain"
      message_body = "Unknown host"
      status_code  = "404"
    }
  }
}

resource "aws_lb_listener_rule" "control" {
  listener_arn = aws_lb_listener.https.arn
  priority     = 10
  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.frontend["control"].arn
  }
  condition {
    host_header {
      values = [var.config.domain]
    }
  }
  condition {
    path_pattern {
      values = ["/api/v1/*"]
    }
  }
}

resource "aws_lb_listener_rule" "portal" {
  listener_arn = aws_lb_listener.https.arn
  priority     = 20
  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.frontend["portal"].arn
  }
  condition {
    host_header {
      values = [var.config.domain]
    }
  }
}
