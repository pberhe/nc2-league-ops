"""Builds infra/template.json from the Lambda sources in src/.

The functions are small enough to ship as CloudFormation inline code
(ZipFile, 4 KB limit), so no S3 bucket or packaging step is needed.
Run: python3 scripts/build_template.py
"""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
LIMIT = 4096


def src(path):
    code = (ROOT / path).read_text()
    if len(code) > LIMIT:
        raise SystemExit(f"{path} is {len(code)} chars; inline code limit is {LIMIT}")
    return code


TAGS = [{"Key": "project", "Value": "nc2-league-ops"}]
SUB = lambda s: {"Fn::Sub": s}
REF = lambda r: {"Ref": r}


def log_group(name):
    return {"Type": "AWS::Logs::LogGroup",
            "Properties": {"LogGroupName": f"/aws/lambda/{name}", "RetentionInDays": 14}}


def errors_alarm(fn_ref, name, desc):
    return {"Type": "AWS::CloudWatch::Alarm", "Properties": {
        "AlarmName": name, "AlarmDescription": desc,
        "Namespace": "AWS/Lambda", "MetricName": "Errors",
        "Dimensions": [{"Name": "FunctionName", "Value": REF(fn_ref)}],
        "Statistic": "Sum", "Period": 300, "EvaluationPeriods": 1, "Threshold": 1,
        "ComparisonOperator": "GreaterThanOrEqualToThreshold", "TreatMissingData": "notBreaching",
        "AlarmActions": [REF("AlertTopic")], "OKActions": [REF("AlertTopic")]}}


LAMBDA_TRUST = {"Version": "2012-10-17", "Statement": [{
    "Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]}
BASIC_EXEC = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"

template = {
    "AWSTemplateFormatVersion": "2010-09-09",
    "Description": "NC2 League Ops: Discord /clear-archive slash command that clears the Game Archive category",
    "Parameters": {
        "GuildId": {"Type": "String", "Description": "Discord server (guild) ID"},
        "AppId": {"Type": "String", "Description": "Discord application ID"},
        "PublicKey": {"Type": "String", "Description": "Discord application public key (hex)"},
        "BotTokenParam": {"Type": "String", "Default": "/nc2/discord/bot-token",
                          "Description": "SSM SecureString parameter holding the bot token"},
        "ArchiveCategory": {"Type": "String", "Default": "Game Archive"},
        "MaxDeletes": {"Type": "Number", "Default": 40, "Description": "Safety stop for a single cleanup"},
        "AlertEmail": {"Type": "String", "Description": "Where failure alerts are emailed"},
    },
    "Resources": {
        # ---------- Janitor: does the actual channel cleanup ----------
        "JanitorRole": {"Type": "AWS::IAM::Role", "Properties": {
            "RoleName": "nc2-janitor-exec-role", "AssumeRolePolicyDocument": LAMBDA_TRUST,
            "ManagedPolicyArns": [BASIC_EXEC], "Tags": TAGS,
            "Policies": [{"PolicyName": "read-bot-token", "PolicyDocument": {"Version": "2012-10-17", "Statement": [
                {"Effect": "Allow", "Action": "ssm:GetParameter",
                 "Resource": SUB("arn:aws:ssm:${AWS::Region}:${AWS::AccountId}:parameter${BotTokenParam}")},
                {"Effect": "Allow", "Action": "kms:Decrypt", "Resource": "*",
                 "Condition": {"StringEquals": {"kms:ViaService": SUB("ssm.${AWS::Region}.amazonaws.com")}}}]}}]}},
        "Logs": log_group("nc2-archive-janitor"),
        "Fn": {"Type": "AWS::Lambda::Function", "DependsOn": "Logs", "Properties": {
            "FunctionName": "nc2-archive-janitor", "Runtime": "python3.13", "Handler": "index.handler",
            "Role": {"Fn::GetAtt": ["JanitorRole", "Arn"]}, "Timeout": 120, "MemorySize": 128,
            "Architectures": ["arm64"], "Tags": TAGS,
            "Description": "Deletes channels in the Game Archive category (dry_run by default)",
            "Environment": {"Variables": {
                "TOKEN_PARAM": REF("BotTokenParam"), "GUILD_ID": REF("GuildId"), "APP_ID": REF("AppId"),
                "ARCHIVE_CATEGORY": REF("ArchiveCategory"), "MAX_DELETES": REF("MaxDeletes")}},
            "Code": {"ZipFile": src("src/janitor/index.py")}}},
        "FnAsync": {"Type": "AWS::Lambda::EventInvokeConfig", "Properties": {
            "FunctionName": REF("Fn"), "Qualifier": "$LATEST", "MaximumRetryAttempts": 0}},

        # ---------- Interactions: Discord's HTTPS endpoint ----------
        "IxRole": {"Type": "AWS::IAM::Role", "Properties": {
            "RoleName": "nc2-interactions-role", "AssumeRolePolicyDocument": LAMBDA_TRUST,
            "ManagedPolicyArns": [BASIC_EXEC], "Tags": TAGS,
            "Policies": [{"PolicyName": "invoke-janitor", "PolicyDocument": {"Version": "2012-10-17", "Statement": [
                {"Effect": "Allow", "Action": "lambda:InvokeFunction", "Resource": {"Fn::GetAtt": ["Fn", "Arn"]}}]}}]}},
        "IxLogs": log_group("nc2-interactions"),
        "Ix": {"Type": "AWS::Lambda::Function", "DependsOn": "IxLogs", "Properties": {
            "FunctionName": "nc2-interactions", "Runtime": "nodejs22.x", "Handler": "index.handler",
            "Role": {"Fn::GetAtt": ["IxRole", "Arn"]}, "Timeout": 5, "MemorySize": 256,
            "Architectures": ["arm64"], "Tags": TAGS,
            "Description": "Discord interactions endpoint for NC2 slash commands",
            "Environment": {"Variables": {"PUBLIC_KEY": REF("PublicKey"), "GUILD_ID": REF("GuildId"),
                                          "JANITOR": REF("Fn")}},
            "Code": {"ZipFile": src("src/interactions/index.js")}}},
        "IxUrl": {"Type": "AWS::Lambda::Url", "Properties": {
            "TargetFunctionArn": {"Fn::GetAtt": ["Ix", "Arn"]}, "AuthType": "NONE"}},
        "IxUrlPerm": {"Type": "AWS::Lambda::Permission", "Properties": {
            "FunctionName": REF("Ix"), "Action": "lambda:InvokeFunctionUrl", "Principal": "*",
            "FunctionUrlAuthType": "NONE"}},
        "IxUrlInvokePerm": {"Type": "AWS::Lambda::Permission", "Properties": {
            "FunctionName": REF("Ix"), "Action": "lambda:InvokeFunction", "Principal": "*",
            "InvokedViaFunctionUrl": True}},

        # ---------- Alerting ----------
        "AlertTopic": {"Type": "AWS::SNS::Topic", "Properties": {
            "TopicName": "nc2-alerts", "DisplayName": "NC2 Alerts", "Tags": TAGS,
            "Subscription": [{"Protocol": "email", "Endpoint": REF("AlertEmail")}]}},
        "JanitorErrorAlarm": errors_alarm(
            "Fn", "nc2-archive-janitor-errors",
            "Archive Janitor failed (Discord error, safety stop, or failed deletes). "
            "Check /aws/lambda/nc2-archive-janitor logs."),
        "InteractionsErrorAlarm": errors_alarm(
            "Ix", "nc2-interactions-errors",
            "Slash command endpoint crashed. Check /aws/lambda/nc2-interactions logs."),
    },
    "Outputs": {"InteractionsUrl": {
        "Description": "Paste into Discord Developer Portal > General Information > Interactions Endpoint URL",
        "Value": {"Fn::GetAtt": ["IxUrl", "FunctionUrl"]}}},
}

out = ROOT / "infra" / "template.json"
out.write_text(json.dumps(template, indent=2) + "\n")
print(f"wrote {out.relative_to(ROOT)}")
