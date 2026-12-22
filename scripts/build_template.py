"""Builds infra/template.json from the Lambda sources in src/.

The functions are small enough to ship as CloudFormation inline code
(ZipFile, 4 KB limit), so no S3 bucket or packaging step is needed.
Run: python3 scripts/build_template.py
"""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
LIMIT = 4 * 1024 * 1024  # CloudFormation's inline (ZipFile) package limit


def src(path):
    # Strip whole-line comments and blank lines: the deployed template must stay under 51,200 bytes.
    code = "\n".join(ln for ln in (ROOT / path).read_text().splitlines()
                     if ln.strip() and not ln.lstrip().startswith(("#", "//"))) + "\n"
    if len(code.encode()) > LIMIT:
        raise SystemExit(f"{path} is too large for inline code")
    return code


TAGS = [{"Key": "project", "Value": "nc2-league-ops"}]
# Every slash command, registered in one bulk overwrite by the janitor's "register" action
COMMANDS = json.dumps(json.loads((ROOT / "src" / "commands.json").read_text()), separators=(",", ":"))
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


def alarm(name, desc, metric, fn_ref, stat, threshold, period=300, evals=1, op="GreaterThanOrEqualToThreshold",
          missing="notBreaching", ns="AWS/Lambda"):
    return {"Type": "AWS::CloudWatch::Alarm", "Properties": {
        "AlarmName": name, "AlarmDescription": desc, "Namespace": ns, "MetricName": metric,
        "Dimensions": [{"Name": "FunctionName", "Value": REF(fn_ref)}] if fn_ref else [],
        "Statistic": stat, "Period": period, "EvaluationPeriods": evals, "Threshold": threshold,
        "ComparisonOperator": op, "TreatMissingData": missing,
        "AlarmActions": [REF("AlertTopic")], "OKActions": [REF("AlertTopic")]}}


def metric_filter(log_ref, pattern, name, value):
    return {"Type": "AWS::Logs::MetricFilter", "Properties": {
        "LogGroupName": REF(log_ref), "FilterPattern": pattern,
        "MetricTransformations": [{"MetricNamespace": "NC2/Janitor", "MetricName": name,
                                   "MetricValue": value, "Unit": "Count"}]}}


def token_policy():
    return {"PolicyName": "read-bot-token", "PolicyDocument": {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Action": "ssm:GetParameter",
         "Resource": SUB("arn:aws:ssm:${AWS::Region}:${AWS::AccountId}:parameter${BotTokenParam}")},
        {"Effect": "Allow", "Action": "kms:Decrypt", "Resource": "*",
         "Condition": {"StringEquals": {"kms:ViaService": SUB("ssm.${AWS::Region}.amazonaws.com")}}}]}}


LAMBDA_TRUST = {"Version": "2012-10-17", "Statement": [{
    "Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]}
BASIC_EXEC = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"

template = {
    "AWSTemplateFormatVersion": "2010-09-09",
    "Description": "NC2 League Ops: Discord slash commands /clear-archive and /rules for the NO CORRUPTION 2 league",
    "Parameters": {
        "GuildId": {"Type": "String", "Description": "Discord server (guild) ID"},
        "AppId": {"Type": "String", "Description": "Discord application ID"},
        "PublicKey": {"Type": "String", "Description": "Discord application public key (hex)"},
        "BotTokenParam": {"Type": "String", "Default": "/nc2/discord/bot-token",
                          "Description": "SSM SecureString parameter holding the bot token"},
        "ArchiveCategory": {"Type": "String", "Default": "Game Archive"},
        "MaxDeletes": {"Type": "Number", "Default": 40, "Description": "Safety stop for a single cleanup"},
        "AlertEmail": {"Type": "String", "Description": "Where failure alerts are emailed"},
        "RulesChannelId": {"Type": "String", "Default": "1544119045790502922",
                           "Description": "Discord channel that holds the league rules message"},
        "NeonLeague": {"Type": "String", "Default": "NC3", "Description": "NeonSportz league abbreviation"},
        "CommishChannelId": {"Type": "String", "Default": "1058837075408990278",
                             "Description": "Channel for unplayed-games alerts (#commish-corner)"},
        "AlertRoles": {"Type": "String", "Default": "Commish,co commishes",
                       "Description": "Roles pinged by unplayed-games alerts (names, comma-separated)"},
        "WarnAt": {"Type": "Number", "Default": 6},
        "FlagAt": {"Type": "Number", "Default": 8},
    },
    "Resources": {
        # ---------- Janitor: does the actual channel cleanup ----------
        "JanitorRole": {"Type": "AWS::IAM::Role", "Properties": {
            "RoleName": "nc2-janitor-exec-role", "AssumeRolePolicyDocument": LAMBDA_TRUST,
            "ManagedPolicyArns": [BASIC_EXEC], "Tags": TAGS,
            "Policies": [token_policy()]}},
        "Logs": log_group("nc2-archive-janitor"),
        "Fn": {"Type": "AWS::Lambda::Function", "DependsOn": "Logs", "Properties": {
            "FunctionName": "nc2-archive-janitor", "Runtime": "python3.13", "Handler": "index.handler",
            "Role": {"Fn::GetAtt": ["JanitorRole", "Arn"]}, "Timeout": 120, "MemorySize": 128,
            "Architectures": ["arm64"], "Tags": TAGS,
            "Description": "Deletes channels in the Game Archive category (dry_run by default)",
            "Environment": {"Variables": {
                "TOKEN_PARAM": REF("BotTokenParam"), "GUILD_ID": REF("GuildId"), "APP_ID": REF("AppId"),
                "ARCHIVE_CATEGORY": REF("ArchiveCategory"), "MAX_DELETES": REF("MaxDeletes"),
                "COMMANDS": COMMANDS}},
            "Code": {"ZipFile": src("src/janitor/index.py")}}},
        "FnAsync": {"Type": "AWS::Lambda::EventInvokeConfig", "Properties": {
            "FunctionName": REF("Fn"), "Qualifier": "$LATEST", "MaximumRetryAttempts": 0}},

        # ---------- Interactions: Discord's HTTPS endpoint ----------
        "IxRole": {"Type": "AWS::IAM::Role", "Properties": {
            "RoleName": "nc2-interactions-role", "AssumeRolePolicyDocument": LAMBDA_TRUST,
            "ManagedPolicyArns": [BASIC_EXEC], "Tags": TAGS,
            "Policies": [{"PolicyName": "invoke-workers", "PolicyDocument": {"Version": "2012-10-17", "Statement": [
                {"Effect": "Allow", "Action": "lambda:InvokeFunction",
                 "Resource": [{"Fn::GetAtt": ["Fn", "Arn"]}, {"Fn::GetAtt": ["RulesFn", "Arn"]},
                              {"Fn::GetAtt": ["UnplayedFn", "Arn"]}]}]}}]}},
        "IxLogs": log_group("nc2-interactions"),
        "Ix": {"Type": "AWS::Lambda::Function", "DependsOn": "IxLogs", "Properties": {
            "FunctionName": "nc2-interactions", "Runtime": "nodejs22.x", "Handler": "index.handler",
            "Role": {"Fn::GetAtt": ["IxRole", "Arn"]}, "Timeout": 5, "MemorySize": 256,
            "Architectures": ["arm64"], "Tags": TAGS,
            "Description": "Discord interactions endpoint for NC2 slash commands",
            "Environment": {"Variables": {"PUBLIC_KEY": REF("PublicKey"), "GUILD_ID": REF("GuildId"),
                                          "JANITOR": REF("Fn"), "RULES": REF("RulesFn"),
                                          "UNPLAYED": REF("UnplayedFn")}},
            "Code": {"ZipFile": src("src/interactions/index.js")}}},
        "IxUrl": {"Type": "AWS::Lambda::Url", "Properties": {
            "TargetFunctionArn": {"Fn::GetAtt": ["Ix", "Arn"]}, "AuthType": "NONE"}},
        "IxUrlPerm": {"Type": "AWS::Lambda::Permission", "Properties": {
            "FunctionName": REF("Ix"), "Action": "lambda:InvokeFunctionUrl", "Principal": "*",
            "FunctionUrlAuthType": "NONE"}},
        "IxUrlInvokePerm": {"Type": "AWS::Lambda::Permission", "Properties": {
            "FunctionName": REF("Ix"), "Action": "lambda:InvokeFunction", "Principal": "*",
            "InvokedViaFunctionUrl": True}},

        # ---------- Rules: /rules reads #league-rules (read-only, no Manage Channels) ----------
        "RulesRole": {"Type": "AWS::IAM::Role", "Properties": {
            "RoleName": "nc2-rules-role", "AssumeRolePolicyDocument": LAMBDA_TRUST,
            "ManagedPolicyArns": [BASIC_EXEC], "Tags": TAGS, "Policies": [token_policy()]}},
        "RulesLogs": log_group("nc2-rules"),
        "RulesFn": {"Type": "AWS::Lambda::Function", "DependsOn": "RulesLogs", "Properties": {
            "FunctionName": "nc2-rules", "Runtime": "python3.13", "Handler": "index.handler",
            "Role": {"Fn::GetAtt": ["RulesRole", "Arn"]}, "Timeout": 15, "MemorySize": 128,
            "Architectures": ["arm64"], "Tags": TAGS,
            "Description": "Answers /rules by topic or keyword from the #league-rules message",
            "Environment": {"Variables": {
                "TOKEN_PARAM": REF("BotTokenParam"), "APP_ID": REF("AppId"),
                "RULES_CHANNEL_ID": REF("RulesChannelId"),
                "RULES_CONFIG": json.dumps(json.loads((ROOT / "src" / "rules_config.json").read_text()),
                                           separators=(",", ":"))}},
            "Code": {"ZipFile": src("src/rules/index.py")}}},
        "RulesAsync": {"Type": "AWS::Lambda::EventInvokeConfig", "Properties": {
            "FunctionName": REF("RulesFn"), "Qualifier": "$LATEST", "MaximumRetryAttempts": 0}},

        # ---------- Unplayed games: Neon import webhook -> alerts; /unplayed -> report ----------
        "UnplayedRole": {"Type": "AWS::IAM::Role", "Properties": {
            "RoleName": "nc2-unplayed-role", "AssumeRolePolicyDocument": LAMBDA_TRUST,
            "ManagedPolicyArns": [BASIC_EXEC], "Tags": TAGS, "Policies": [token_policy(), {
                "PolicyName": "alert-state-and-self-invoke", "PolicyDocument": {"Version": "2012-10-17", "Statement": [
                    {"Effect": "Allow", "Action": ["ssm:GetParameter", "ssm:PutParameter"],
                     "Resource": SUB("arn:aws:ssm:${AWS::Region}:${AWS::AccountId}:parameter/nc2/unplayed/alerted")},
                    {"Effect": "Allow", "Action": "lambda:InvokeFunction",
                     "Resource": SUB("arn:aws:lambda:${AWS::Region}:${AWS::AccountId}:function:nc2-unplayed")}]}}]}},
        "UnplayedLogs": log_group("nc2-unplayed"),
        "UnplayedFn": {"Type": "AWS::Lambda::Function", "DependsOn": "UnplayedLogs", "Properties": {
            "FunctionName": "nc2-unplayed", "Runtime": "python3.13", "Handler": "index.handler",
            "Role": {"Fn::GetAtt": ["UnplayedRole", "Arn"]}, "Timeout": 60, "MemorySize": 256,
            "Architectures": ["arm64"], "Tags": TAGS,
            "Description": "Counts regular-season unplayed games per owner from Neon; alerts commishes at thresholds",
            "Environment": {"Variables": {
                "TOKEN_PARAM": REF("BotTokenParam"), "APP_ID": REF("AppId"), "GUILD_ID": REF("GuildId"),
                "NEON_LEAGUE": REF("NeonLeague"), "COMMISH_CHANNEL_ID": REF("CommishChannelId"),
                "ALERT_ROLES": REF("AlertRoles"), "WARN_AT": REF("WarnAt"), "FLAG_AT": REF("FlagAt"),
                "STATE_PARAM": "/nc2/unplayed/alerted"}},
            "Code": {"ZipFile": src("src/unplayed/index.py")}}},
        "UnplayedAsync": {"Type": "AWS::Lambda::EventInvokeConfig", "Properties": {
            "FunctionName": REF("UnplayedFn"), "Qualifier": "$LATEST", "MaximumRetryAttempts": 0}},
        "UnplayedUrl": {"Type": "AWS::Lambda::Url", "Properties": {
            "TargetFunctionArn": {"Fn::GetAtt": ["UnplayedFn", "Arn"]}, "AuthType": "NONE"}},
        "UnplayedUrlPerm": {"Type": "AWS::Lambda::Permission", "Properties": {
            "FunctionName": REF("UnplayedFn"), "Action": "lambda:InvokeFunctionUrl", "Principal": "*",
            "FunctionUrlAuthType": "NONE"}},
        "UnplayedUrlInvokePerm": {"Type": "AWS::Lambda::Permission", "Properties": {
            "FunctionName": REF("UnplayedFn"), "Action": "lambda:InvokeFunction", "Principal": "*",
            "InvokedViaFunctionUrl": True}},

        # ---------- Alerting ----------
        "AlertTopic": {"Type": "AWS::SNS::Topic", "Properties": {
            "TopicName": "nc2-alerts", "DisplayName": "NC2 Alerts", "Tags": TAGS,
            "Subscription": [{"Protocol": "email", "Endpoint": REF("AlertEmail")}]}},
        "JanitorErrorAlarm": errors_alarm(
            "Fn", "nc2-archive-janitor-errors",
            "Archive Janitor failed (Discord error, safety stop, or failed deletes). "
            "Check /aws/lambda/nc2-archive-janitor logs."),
        "RulesErrorAlarm": errors_alarm(
            "RulesFn", "nc2-rules-errors",
            "/rules couldn't read #league-rules (Message Content Intent or channel permissions) or Discord failed. "
            "Check /aws/lambda/nc2-rules logs."),
        "UnplayedErrorAlarm": errors_alarm(
            "UnplayedFn", "nc2-unplayed-errors",
            "Unplayed-games check failed (Neon API, Discord post, or a commish role name changed). "
            "Check /aws/lambda/nc2-unplayed logs."),
        "InteractionsErrorAlarm": errors_alarm(
            "Ix", "nc2-interactions-errors",
            "Slash command endpoint crashed. Check /aws/lambda/nc2-interactions logs."),

        # ---------- SLO measurement (see docs/slo.md) ----------
        "FailedDeletesMetric": metric_filter("Logs", "{ $.failed_count > 0 }", "FailedDeletes", "$.failed_count"),
        "ChannelsDeletedMetric": metric_filter("Logs", "{ $.deleted_count > 0 }", "ChannelsDeleted", "$.deleted_count"),
        "IxSlowAlarm": alarm(
            "nc2-interactions-slow",
            "A /clear-archive reply took over 2 s at the function URL (Discord's hard limit is 3 s). "
            "Check cold starts on the dashboard.",
            "UrlRequestLatency", "Ix", "Maximum", 2000, op="GreaterThanThreshold"),
        "IxUrl5xxAlarm": {"Type": "AWS::CloudWatch::Alarm", "Properties": {
            "AlarmName": "nc2-interactions-url-5xx",
            "AlarmDescription": "The function URL returned 5xx that the code's Errors metric did not count "
                                "(throttling, concurrency, or a platform fault before the handler ran).",
            "Metrics": [
                {"Id": "u5", "ReturnData": False, "MetricStat": {"Period": 300, "Stat": "Sum", "Metric": {
                    "Namespace": "AWS/Lambda", "MetricName": "Url5xxCount",
                    "Dimensions": [{"Name": "FunctionName", "Value": REF("Ix")}]}}},
                {"Id": "er", "ReturnData": False, "MetricStat": {"Period": 300, "Stat": "Sum", "Metric": {
                    "Namespace": "AWS/Lambda", "MetricName": "Errors",
                    "Dimensions": [{"Name": "FunctionName", "Value": REF("Ix")}]}}},
                {"Id": "outside", "Label": "5xx outside the handler", "ReturnData": True,
                 "Expression": "FILL(u5,0) - FILL(er,0)"}],
            "EvaluationPeriods": 1, "Threshold": 1, "ComparisonOperator": "GreaterThanOrEqualToThreshold",
            "TreatMissingData": "notBreaching",
            "AlarmActions": [REF("AlertTopic")], "OKActions": [REF("AlertTopic")]}},
        "JanitorSlowAlarm": alarm(
            "nc2-archive-janitor-slow",
            "A cleanup run took over 30 s (SLO threshold; timeout is 120 s). Usually Discord rate limiting.",
            "Duration", "Fn", "Maximum", 30000, op="GreaterThanThreshold"),

        # ---------- Config canary: is Discord still wired to us? ----------
        "CanaryRole": {"Type": "AWS::IAM::Role", "Properties": {
            "RoleName": "nc2-canary-role", "AssumeRolePolicyDocument": LAMBDA_TRUST,
            "ManagedPolicyArns": [BASIC_EXEC], "Tags": TAGS, "Policies": [token_policy()]}},
        "CanaryLogs": log_group("nc2-canary"),
        "Canary": {"Type": "AWS::Lambda::Function", "DependsOn": "CanaryLogs", "Properties": {
            "FunctionName": "nc2-canary", "Runtime": "python3.13", "Handler": "index.handler",
            "Role": {"Fn::GetAtt": ["CanaryRole", "Arn"]}, "Timeout": 30, "MemorySize": 128,
            "Architectures": ["arm64"], "Tags": TAGS,
            "Description": "Hourly check that Discord can still deliver /clear-archive and /rules to this stack",
            "Environment": {"Variables": {
                "TOKEN_PARAM": REF("BotTokenParam"), "GUILD_ID": REF("GuildId"), "APP_ID": REF("AppId"),
                "PUBLIC_KEY": REF("PublicKey"), "ARCHIVE_CATEGORY": REF("ArchiveCategory"),
                "ENDPOINT_URL": {"Fn::GetAtt": ["IxUrl", "FunctionUrl"]}}},
            "Code": {"ZipFile": src("src/canary/index.py")}}},
        "CanarySchedule": {"Type": "AWS::Events::Rule", "Properties": {
            "Name": "nc2-canary-hourly", "ScheduleExpression": "rate(1 hour)", "State": "ENABLED",
            "Targets": [{"Id": "canary", "Arn": {"Fn::GetAtt": ["Canary", "Arn"]}}]}},
        "CanaryInvokePerm": {"Type": "AWS::Lambda::Permission", "Properties": {
            "FunctionName": REF("Canary"), "Action": "lambda:InvokeFunction", "Principal": "events.amazonaws.com",
            "SourceArn": {"Fn::GetAtt": ["CanarySchedule", "Arn"]}}},
        "CanaryFailedAlarm": alarm(
            "nc2-canary-failed",
            "Discord can no longer deliver /clear-archive: endpoint URL, public key, command registration, "
            "bot token or archive category changed. Check /aws/lambda/nc2-canary logs.",
            "Errors", "Canary", "Sum", 1),
        "CanaryMissingAlarm": alarm(
            "nc2-canary-missing",
            "The hourly canary has not run for 2 hours, so nobody is watching the Discord wiring.",
            "Invocations", "Canary", "Sum", 1, period=3600, evals=2, op="LessThanThreshold", missing="breaching"),

        # ---------- Dashboard ----------
        "Dashboard": {"Type": "AWS::CloudWatch::Dashboard", "Properties": {
            "DashboardName": "nc2-league-ops",
            "DashboardBody": SUB(json.dumps(json.loads((ROOT / "infra" / "dashboard.json").read_text()),
                                            separators=(",", ":")))}},
    },
    "Outputs": {"UnplayedWebhookUrl": {
        "Description": "Paste into Neon > Administration > Imports > Import webhook",
        "Value": {"Fn::GetAtt": ["UnplayedUrl", "FunctionUrl"]}},
        "InteractionsUrl": {
        "Description": "Paste into Discord Developer Portal > General Information > Interactions Endpoint URL",
        "Value": {"Fn::GetAtt": ["IxUrl", "FunctionUrl"]}}},
}

out = ROOT / "infra" / "template.json"
out.write_text(json.dumps(template, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(f"wrote {out.relative_to(ROOT)}")
