data "aws_caller_identity" "current" {}

data "aws_partition" "current" {}

data "aws_vpc" "default" {
  default = true
}

data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
}

# Latest official Canonical Ubuntu 24.04 LTS (Noble) x86_64 AMI
data "aws_ami" "ubuntu_24_04" {
  most_recent = true
  owners      = ["099720109477"]

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}

# Zero-inbound Security Group (access strictly via AWS Systems Manager Session Manager)
resource "aws_security_group" "ec2_builder" {
  name        = "${var.project_name}-ec2-builder-sg"
  description = "Zero inbound ports; outbound HTTPS only via SSM Session Manager"
  vpc_id      = data.aws_vpc.default.id

  egress {
    description = "Allow outbound HTTPS/DNS/apt/Docker/AWS API traffic"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_iam_role" "ec2_builder" {
  name = "${var.project_name}-ec2-builder-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "ec2.amazonaws.com" }
        Action    = "sts:AssumeRole"
      }
    ]
  })
}

# Required for keyless AWS Systems Manager Session Manager & Ansible aws_ssm
resource "aws_iam_role_policy_attachment" "ssm_core" {
  role       = aws_iam_role.ec2_builder.name
  policy_arn = "arn:${data.aws_partition.current.partition}:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

# Scoped SAM build & deploy permissions (no Action:* Resource:* and scoped iam:PassRole)
resource "aws_iam_role_policy" "sam_deploy" {
  name = "${var.project_name}-sam-deploy-policy"
  role = aws_iam_role.ec2_builder.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "CloudFormationStackDeploy"
        Effect = "Allow"
        Action = [
          "cloudformation:CreateStack",
          "cloudformation:UpdateStack",
          "cloudformation:DeleteStack",
          "cloudformation:DescribeStacks",
          "cloudformation:DescribeStackEvents",
          "cloudformation:DescribeStackResources",
          "cloudformation:DescribeChangeSet",
          "cloudformation:CreateChangeSet",
          "cloudformation:ExecuteChangeSet",
          "cloudformation:DeleteChangeSet",
          "cloudformation:GetTemplate",
          "cloudformation:GetTemplateSummary",
          "cloudformation:ValidateTemplate"
        ]
        Resource = "arn:${data.aws_partition.current.partition}:cloudformation:${var.aws_region}:${data.aws_caller_identity.current.account_id}:stack/${var.project_name}*/*"
      },
      {
        Sid    = "SamArtifactBuckets"
        Effect = "Allow"
        Action = [
          "s3:CreateBucket",
          "s3:GetBucketLocation",
          "s3:ListBucket",
          "s3:PutObject",
          "s3:GetObject",
          "s3:DeleteObject",
          "s3:PutBucketPublicAccessBlock",
          "s3:PutEncryptionConfiguration"
        ]
        Resource = [
          "arn:${data.aws_partition.current.partition}:s3:::aws-sam-cli-managed-default-*",
          "arn:${data.aws_partition.current.partition}:s3:::aws-sam-cli-managed-default-*/*"
        ]
      },
      {
        Sid    = "ManageHeyChatbotServerlessResources"
        Effect = "Allow"
        Action = [
          "lambda:*",
          "apigateway:*",
          "dynamodb:*",
          "secretsmanager:CreateSecret",
          "secretsmanager:DescribeSecret",
          "secretsmanager:TagResource",
          "secretsmanager:GetResourcePolicy",
          "logs:CreateLogGroup",
          "logs:DescribeLogGroups",
          "logs:PutRetentionPolicy",
          "logs:DeleteLogGroup",
          "scheduler:CreateSchedule",
          "scheduler:UpdateSchedule",
          "scheduler:DeleteSchedule",
          "scheduler:GetSchedule"
        ]
        Resource = "*"
        Condition = {
          StringEquals = {
            "aws:RequestedRegion" = var.aws_region
          }
        }
      },
      {
        Sid    = "ManageProjectIamRoles"
        Effect = "Allow"
        Action = [
          "iam:CreateRole",
          "iam:DeleteRole",
          "iam:GetRole",
          "iam:PutRolePolicy",
          "iam:DeleteRolePolicy",
          "iam:GetRolePolicy",
          "iam:TagRole"
        ]
        Resource = "arn:${data.aws_partition.current.partition}:iam::${data.aws_caller_identity.current.account_id}:role/${var.project_name}*"
      },
      {
        Sid      = "ScopedPassRoleToLambdaAndScheduler"
        Effect   = "Allow"
        Action   = "iam:PassRole"
        Resource = "arn:${data.aws_partition.current.partition}:iam::${data.aws_caller_identity.current.account_id}:role/${var.project_name}*"
        Condition = {
          StringEquals = {
            "iam:PassedToService" = [
              "lambda.amazonaws.com",
              "scheduler.amazonaws.com"
            ]
          }
        }
      }
    ]
  })
}

resource "aws_iam_instance_profile" "ec2_builder" {
  name = "${var.project_name}-ec2-builder-profile"
  role = aws_iam_role.ec2_builder.name
}

resource "aws_instance" "builder" {
  ami                         = data.aws_ami.ubuntu_24_04.id
  instance_type               = var.instance_type
  subnet_id                   = data.aws_subnets.default.ids[0]
  vpc_security_group_ids      = [aws_security_group.ec2_builder.id]
  iam_instance_profile        = aws_iam_instance_profile.ec2_builder.name
  associate_public_ip_address = true

  # Standard T3 credit mode avoids unexpected surplus CPU-credit charges
  credit_specification {
    cpu_credits = "standard"
  }

  # Enforce IMDSv2 with hop_limit=2 so Docker-based SAM builds work securely
  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 2
  }

  root_block_device {
    volume_type           = "gp3"
    volume_size           = var.root_volume_size_gb
    encrypted             = true
    delete_on_termination = true
  }

  tags = {
    Name = "${var.project_name}-ubuntu-builder"
  }
}
