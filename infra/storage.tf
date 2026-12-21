locals {
  runtime_zip   = "${path.module}/../.build/runtime.zip"
  fixtures_dir  = "${path.module}/${var.fixture_directory}"
  customer_keys = fileset(local.fixtures_dir, "customers/*.json")
  orders_keys   = fileset(local.fixtures_dir, "orders/*.json")
  fixture_keys  = setunion(local.orders_keys, local.customer_keys)
}

resource "aws_s3_bucket" "project" {
  bucket = "${var.project_name}-${var.account_id}-${local.region}"
}

resource "aws_s3_bucket_public_access_block" "project" {
  bucket                  = aws_s3_bucket.project.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "project" {
  bucket = aws_s3_bucket.project.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_object" "fixture" {
  for_each     = local.fixture_keys
  bucket       = aws_s3_bucket.project.id
  key          = each.key
  source       = "${local.fixtures_dir}/${each.key}"
  source_hash  = filesha256("${local.fixtures_dir}/${each.key}")
  content_type = "application/json"

  depends_on = [aws_s3_bucket_public_access_block.project, aws_s3_bucket_server_side_encryption_configuration.project]
}

resource "aws_s3_object" "runtime" {
  bucket       = aws_s3_bucket.project.id
  key          = "artifacts/runtime-${filesha256(local.runtime_zip)}.zip"
  source       = local.runtime_zip
  content_type = "application/zip"

  lifecycle {
    create_before_destroy = true
  }

  depends_on = [aws_s3_bucket_public_access_block.project, aws_s3_bucket_server_side_encryption_configuration.project]
}
