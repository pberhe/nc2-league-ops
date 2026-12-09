#!/usr/bin/env bash
# Build the template from src/, deploy the stack, and register the slash command.
set -euo pipefail
: "${GUILD_ID:?set GUILD_ID}" "${APP_ID:?set APP_ID}" "${PUBLIC_KEY:?set PUBLIC_KEY}" "${ALERT_EMAIL:?set ALERT_EMAIL}"
REGION="${AWS_REGION:-us-west-2}"
STACK="${STACK_NAME:-nc2-archive-janitor}"
cd "$(dirname "$0")/.."

python3 scripts/build_template.py
aws cloudformation deploy --region "$REGION" --stack-name "$STACK" \
  --template-file infra/template.json --capabilities CAPABILITY_NAMED_IAM \
  --tags project=nc2-league-ops \
  --parameter-overrides GuildId="$GUILD_ID" AppId="$APP_ID" PublicKey="$PUBLIC_KEY" AlertEmail="$ALERT_EMAIL"

aws lambda invoke --region "$REGION" --function-name nc2-archive-janitor \
  --cli-binary-format raw-in-base64-out --payload '{"action":"register"}' /dev/stdout >/dev/null
echo
aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='InteractionsUrl'].OutputValue" --output text
