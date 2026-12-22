#!/usr/bin/env bash
# Build the template from src/, deploy the stack, and register the slash command.
# Used both locally and by the GitHub Actions deploy job.
set -euo pipefail
: "${GUILD_ID:?set GUILD_ID}" "${APP_ID:?set APP_ID}" "${PUBLIC_KEY:?set PUBLIC_KEY}" "${ALERT_EMAIL:?set ALERT_EMAIL}"
REGION="${AWS_REGION:-us-west-2}"
STACK="${STACK_NAME:-nc2-archive-janitor}"
cd "$(dirname "$0")/.."

ROLE_ARGS=()
if [[ -n "${CFN_ROLE_ARN:-}" ]]; then
  # CloudFormation acts with this service role, so the caller needs only PassRole + change-set rights.
  ROLE_ARGS=(--role-arn "$CFN_ROLE_ARN")
fi

python3 scripts/build_template.py
# CloudFormation takes inline templates up to 51,200 bytes. The committed template is
# pretty-printed for review; deploy a minified copy so no S3 bucket is needed.
DEPLOY_TEMPLATE="$(mktemp --suffix=.json)"
python3 -c "import json,sys; json.dump(json.load(open('infra/template.json')), open(sys.argv[1],'w'), separators=(',',':'), ensure_ascii=False)" "$DEPLOY_TEMPLATE"
SIZE=$(wc -c < "$DEPLOY_TEMPLATE")
echo "deploy template: $SIZE bytes (limit 51200)"
if (( SIZE > 51200 )); then echo "Template too large even minified; move to an S3 bucket" >&2; exit 1; fi
aws cloudformation deploy --region "$REGION" --stack-name "$STACK" \
  --template-file "$DEPLOY_TEMPLATE" --capabilities CAPABILITY_NAMED_IAM \
  --tags project=nc2-league-ops --no-fail-on-empty-changeset "${ROLE_ARGS[@]}" \
  --parameter-overrides GuildId="$GUILD_ID" AppId="$APP_ID" PublicKey="$PUBLIC_KEY" AlertEmail="$ALERT_EMAIL"

aws lambda invoke --region "$REGION" --function-name nc2-archive-janitor \
  --cli-binary-format raw-in-base64-out --payload '{"action":"register"}' /tmp/register.json >/dev/null
python3 -c "import json;r=json.load(open('/tmp/register.json'));print('registered commands:',[c['name'] for c in r])"
aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='InteractionsUrl'].OutputValue" --output text
