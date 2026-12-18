#!/usr/bin/env bash
#
# Deploy the activation send Workflow and Activity as a Serverless Worker on AWS Lambda
# (Public Preview), following the deployment guide:
# https://docs.temporal.io/production-deployment/worker-deployments/serverless-workers/aws-lambda
#
#   deploy.sh all          every step below, in order (safe to rerun)
#   deploy.sh package      build run/lambda-build/function.zip (linux arm64, Python 3.12)
#   deploy.sh secret       store CLOUD_API_KEY from .env in AWS Secrets Manager
#   deploy.sh exec-role    the Lambda execution role (logs, read the secret)
#   deploy.sh function     create or update the function, then publish a version
#   deploy.sh invoke-role  the role Temporal Cloud assumes to invoke the function (CloudFormation)
#   deploy.sh wire         Worker Deployment Version with the aws-lambda compute provider, set current
#   deploy.sh status       the Worker Deployment Version and the function
#   deploy.sh logs         follow the function's CloudWatch logs
#   deploy.sh teardown     delete everything this script created
#
# Reads CLOUD_ADDRESS, CLOUD_NAMESPACE, CLOUD_API_KEY and LAMBDA_EXTERNAL_ID from .env
# (deploy.sh secret adds LAMBDA_EXTERNAL_ID if it is missing). Never prints the API key.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
set -a; . ./.env; set +a

REGION="${AWS_REGION:-us-east-1}"
PREFIX="${NAME_PREFIX:-mmd-}"
FUNCTION="${LAMBDA_FUNCTION:-${PREFIX}activation-worker}"
DEPLOYMENT="${TEMPORAL_DEPLOYMENT_NAME:-${PREFIX}activation}"
BUILD_ID="${TEMPORAL_BUILD_ID:-v1}"
SECRET="${API_KEY_SECRET:-${PREFIX}demo/temporal-api-key}"
EXEC_ROLE="${EXEC_ROLE:-${FUNCTION}-exec}"
INVOKE_STACK="${INVOKE_STACK:-temporal-lambda-invoke-${PREFIX%-}}"
TIMEOUT="${LAMBDA_TIMEOUT:-300}"
BUILD="$ROOT/run/lambda-build"
TEMPLATE_URL="https://docs.temporal.io/files/temporal-cloud-serverless-worker-role.yaml"

ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
FUNCTION_ARN="arn:aws:lambda:$REGION:$ACCOUNT:function:$FUNCTION"

# The Temporal CLI reads the connection from the environment, so the key stays off the command line.
temporal_env() {
  TEMPORAL_ADDRESS="$CLOUD_ADDRESS" TEMPORAL_NAMESPACE="$CLOUD_NAMESPACE" \
    TEMPORAL_API_KEY="$CLOUD_API_KEY" "$@"
}
T=(temporal_env temporal worker deployment)

cmd_package() {
  rm -rf "$BUILD/package" "$BUILD/function.zip"
  mkdir -p "$BUILD/package/src/domains"
  local nexus_rpc
  nexus_rpc="$(awk '/^name = "nexus-rpc"/{getline; print $3}' uv.lock | tr -d '"')"
  uv pip install --quiet --target "$BUILD/package" \
    --python-platform aarch64-manylinux2014 --python-version 3.12 --only-binary :all: \
    "temporalio==1.38.0" "nexus-rpc==$nexus_rpc" "python-dotenv>=1.0"
  # Only what the activation Worker imports: contracts, the activation package, settings, store.
  cp -R src/contracts "$BUILD/package/src/"
  cp -R src/domains/activation "$BUILD/package/src/domains/"
  cp src/domains/__init__.py "$BUILD/package/src/domains/"
  mkdir -p "$BUILD/package/src/infra"
  cp src/infra/__init__.py src/infra/config.py src/infra/store.py "$BUILD/package/src/infra/"
  cp deploy/lambda/lambda_function.py "$BUILD/package/"
  find "$BUILD/package" -name __pycache__ -type d -prune -exec rm -rf {} +
  (cd "$BUILD/package" && zip -qr ../function.zip .)
  echo "Built $BUILD/function.zip ($(du -h "$BUILD/function.zip" | cut -f1))"
}

cmd_secret() {
  if aws secretsmanager describe-secret --region "$REGION" --secret-id "$SECRET" >/dev/null 2>&1; then
    aws secretsmanager put-secret-value --region "$REGION" --secret-id "$SECRET" \
      --secret-string "$CLOUD_API_KEY" --query Name --output text >/dev/null
    echo "Updated secret $SECRET"
  else
    aws secretsmanager create-secret --region "$REGION" --name "$SECRET" \
      --description "Temporal Cloud API key for the $FUNCTION Serverless Worker" \
      --secret-string "$CLOUD_API_KEY" --query ARN --output text
  fi
  if [[ -z "${LAMBDA_EXTERNAL_ID:-}" ]]; then
    LAMBDA_EXTERNAL_ID="mmd-$(openssl rand -hex 12)"
    printf '\nLAMBDA_EXTERNAL_ID=%s\n' "$LAMBDA_EXTERNAL_ID" >> .env
    echo "Added LAMBDA_EXTERNAL_ID to .env"
  fi
}

cmd_exec_role() {
  local secret_arn
  secret_arn="$(aws secretsmanager describe-secret --region "$REGION" --secret-id "$SECRET" --query ARN --output text)"
  if ! aws iam get-role --role-name "$EXEC_ROLE" >/dev/null 2>&1; then
    aws iam create-role --role-name "$EXEC_ROLE" \
      --description "Execution role for the $FUNCTION Serverless Worker" \
      --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}' \
      --query Role.Arn --output text
    aws iam attach-role-policy --role-name "$EXEC_ROLE" \
      --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
    echo "Waiting for the new role to propagate"; sleep 10
  fi
  aws iam put-role-policy --role-name "$EXEC_ROLE" --policy-name read-temporal-api-key \
    --policy-document "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Action\":\"secretsmanager:GetSecretValue\",\"Resource\":\"$secret_arn\"}]}"
  echo "Execution role $EXEC_ROLE ready"
}

lambda_env() {
  printf '{"Variables":{"TEMPORAL_ADDRESS":"%s","TEMPORAL_NAMESPACE":"%s","TEMPORAL_EXT_AWS_SECRETS_MANAGER_API_KEY_ID":"%s","TEMPORAL_DEPLOYMENT_NAME":"%s","TEMPORAL_BUILD_ID":"%s","NAME_PREFIX":"%s","DEMO_STORE":"/tmp/demo.db"}}' \
    "$CLOUD_ADDRESS" "$CLOUD_NAMESPACE" "$SECRET" "$DEPLOYMENT" "$BUILD_ID" "$PREFIX"
}

cmd_function() {
  [[ -f "$BUILD/function.zip" ]] || cmd_package
  local role_arn
  role_arn="$(aws iam get-role --role-name "$EXEC_ROLE" --query Role.Arn --output text)"
  if aws lambda get-function --region "$REGION" --function-name "$FUNCTION" >/dev/null 2>&1; then
    aws lambda update-function-code --region "$REGION" --function-name "$FUNCTION" \
      --zip-file "fileb://$BUILD/function.zip" --query LastModified --output text
    aws lambda wait function-updated-v2 --region "$REGION" --function-name "$FUNCTION"
    aws lambda update-function-configuration --region "$REGION" --function-name "$FUNCTION" \
      --timeout "$TIMEOUT" --memory-size 512 --environment "$(lambda_env)" --query LastModified --output text
  else
    aws lambda create-function --region "$REGION" --function-name "$FUNCTION" \
      --runtime python3.12 --architectures arm64 --handler lambda_function.lambda_handler \
      --role "$role_arn" --zip-file "fileb://$BUILD/function.zip" \
      --timeout "$TIMEOUT" --memory-size 512 --environment "$(lambda_env)" \
      --description "Temporal Serverless Worker: activation send Workflow and Activity" \
      --query FunctionArn --output text
  fi
  aws lambda wait function-updated-v2 --region "$REGION" --function-name "$FUNCTION"
  local version
  version="$(aws lambda publish-version --region "$REGION" --function-name "$FUNCTION" \
    --description "Build ID $BUILD_ID" --query Version --output text)"
  echo "$version" > "$BUILD/published-version"
  echo "Published $FUNCTION_ARN:$version (Build ID $BUILD_ID)"
}

cmd_invoke_role() {
  curl -sSfL -o "$BUILD/invoke-role.yaml" "$TEMPLATE_URL"
  local action=create-stack waiter=stack-create-complete
  if aws cloudformation describe-stacks --region "$REGION" --stack-name "$INVOKE_STACK" >/dev/null 2>&1; then
    action=update-stack; waiter=stack-update-complete
  fi
  if aws cloudformation "$action" --region "$REGION" --stack-name "$INVOKE_STACK" \
    --template-body "file://$BUILD/invoke-role.yaml" \
    --parameters "[{\"ParameterKey\":\"AssumeRoleExternalId\",\"ParameterValue\":\"$LAMBDA_EXTERNAL_ID\"},{\"ParameterKey\":\"LambdaFunctionARNs\",\"ParameterValue\":\"$FUNCTION_ARN,$FUNCTION_ARN:*\"}]" \
    --capabilities CAPABILITY_NAMED_IAM --query StackId --output text 2>"$BUILD/cfn.err"; then
    aws cloudformation wait "$waiter" --region "$REGION" --stack-name "$INVOKE_STACK"
  elif ! grep -q "No updates are to be performed" "$BUILD/cfn.err"; then
    cat "$BUILD/cfn.err" >&2; exit 1
  fi
  echo "Invoke role: $(invoke_role_arn)"
}

invoke_role_arn() {
  aws cloudformation describe-stacks --region "$REGION" --stack-name "$INVOKE_STACK" \
    --query "Stacks[0].Outputs[?OutputKey=='RoleARN'].OutputValue" --output text
}

cmd_wire() {
  local version
  # The version deploy.sh function published last; from another checkout, the newest one.
  version="$(cat "$BUILD/published-version" 2>/dev/null || aws lambda list-versions-by-function \
    --region "$REGION" --function-name "$FUNCTION" --query 'Versions[-1].Version' --output text)"
  "${T[@]}" create --name "$DEPLOYMENT" 2>/dev/null || true
  "${T[@]}" version compute-config aws-lambda create \
    --deployment-name "$DEPLOYMENT" --build-id "$BUILD_ID" \
    --function-arn "$FUNCTION_ARN:$version" \
    --assume-role-arn "$(invoke_role_arn)" \
    --assume-role-external-id "$LAMBDA_EXTERNAL_ID"
  # Creating the version invokes the function once, which binds the Task Queue to it.
  "${T[@]}" set-current-version --deployment-name "$DEPLOYMENT" --build-id "$BUILD_ID" \
    --allow-no-pollers --ignore-missing-task-queues --yes
  echo "Version $DEPLOYMENT/$BUILD_ID is current, backed by $FUNCTION_ARN:$version"
}

cmd_status() {
  "${T[@]}" describe --name "$DEPLOYMENT" || true
  "${T[@]}" describe-version --deployment-name "$DEPLOYMENT" --build-id "$BUILD_ID" || true
  aws lambda get-function-configuration --region "$REGION" --function-name "$FUNCTION" \
    --query '{State:State,Runtime:Runtime,Arch:Architectures[0],Timeout:Timeout,Memory:MemorySize}' || true
}

cmd_logs() {
  aws logs tail "/aws/lambda/$FUNCTION" --region "$REGION" --follow --since 10m --format short
}

cmd_teardown() {
  "${T[@]}" set-current-version --deployment-name "$DEPLOYMENT" --unversioned \
    --allow-no-pollers --ignore-missing-task-queues --yes || true
  "${T[@]}" delete-version --deployment-name "$DEPLOYMENT" --build-id "$BUILD_ID" --skip-drainage || true
  "${T[@]}" delete --name "$DEPLOYMENT" || true
  aws cloudformation delete-stack --region "$REGION" --stack-name "$INVOKE_STACK" || true
  aws lambda delete-function --region "$REGION" --function-name "$FUNCTION" || true
  aws logs delete-log-group --region "$REGION" --log-group-name "/aws/lambda/$FUNCTION" || true
  aws iam detach-role-policy --role-name "$EXEC_ROLE" \
    --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole || true
  aws iam delete-role-policy --role-name "$EXEC_ROLE" --policy-name read-temporal-api-key || true
  aws iam delete-role --role-name "$EXEC_ROLE" || true
  aws secretsmanager delete-secret --region "$REGION" --secret-id "$SECRET" \
    --force-delete-without-recovery || true
  echo "Teardown done."
}

case "${1:-status}" in
  all) cmd_package; cmd_secret; set -a; . ./.env; set +a; cmd_exec_role; cmd_function; cmd_invoke_role; cmd_wire ;;
  package) cmd_package ;;
  secret) cmd_secret ;;
  exec-role) cmd_exec_role ;;
  function) cmd_function ;;
  invoke-role) cmd_invoke_role ;;
  wire) cmd_wire ;;
  status) cmd_status ;;
  logs) cmd_logs ;;
  teardown) cmd_teardown ;;
  *) echo "usage: deploy.sh {all|package|secret|exec-role|function|invoke-role|wire|status|logs|teardown}" >&2; exit 2 ;;
esac
