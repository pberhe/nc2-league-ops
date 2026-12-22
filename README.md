# NC2 League Ops

Serverless automation on AWS for **NO CORRUPTION 2**, a Madden 27 franchise league run on Discord and NeonSportz.

The first feature is **`/clear-archive`**, a Discord slash command that clears last week's game channels out of the *Game Archive* category before the commissioner imports the next week. Before this, cleanup was a manual step at every advance (about every 48 hours).

The whole stack is defined in one CloudFormation template and runs inside the AWS always-free tier.

## Architecture

```mermaid
flowchart LR
    U[Commissioner<br>/clear-archive] --> D[Discord]
    D -- signed HTTPS POST --> FU[Lambda function URL]
    FU --> IX[nc2-interactions<br>Node.js 22]
    IX -- verify Ed25519 signature<br>check Manage Channels --> IX
    IX -- deferred reply under 3s --> D
    IX -- async invoke --> J[nc2-archive-janitor<br>Python 3.13]
    J -- read bot token --> SSM[(SSM Parameter Store<br>SecureString)]
    J -- list / delete channels --> DAPI[Discord REST API]
    J -- edit original reply --> D
    J -. Errors metric .-> CW[CloudWatch alarms]
    IX -. Errors metric .-> CW
    CW --> SNS[SNS topic] --> E[Email alert]
```

**Why two functions?** Discord expects an interaction response within 3 seconds. Deleting a week's worth of channels under Discord's rate limits can take longer. So the interactions function verifies the request, replies with a deferred response right away, and hands the work to the Janitor asynchronously. The Janitor then edits the original reply with the result.

**Why no always-on bot?** Lambda only runs when invoked, so it can't hold Discord's gateway WebSocket open. Slash commands arrive over plain HTTPS, which fits Lambda well and costs nothing while idle.

## How it works

| Command | What happens |
|---|---|
| `/clear-archive` | Deletes every channel in Game Archive and reports what it removed. |
| `/clear-archive mode: Preview` | Lists the channels in Game Archive. Deletes nothing. |
| `/rules scheduling` | A section name (or a start of one, or an alias like `fw` or `trades`) posts that whole section. Discord suggests section names as you type. |
| `/rules can I move a CB to S` | Anything else is a keyword search: filler words are dropped, and the lines matching the most remaining words are posted, grouped by section. |
| `/rules` | Lists the sections and links #league-rules. |
| `/unplayed` | Commish-only: every owner's force losses this regular season, posted publicly but silently in the channel where it's run. |

**Force-loss alerts.** Owners are booted at 8 force losses in a season. After every import, Neon calls `nc2-unplayed` through its import webhook. The function reads this season's regular-season games (weeks 1–18; no preseason or playoffs) from Neon's public API and counts, per owner, every game where the opponent was given the force win. Fair sims and played games don't count. At **6** it posts a heads-up in #commish-corner and at **8** a boot alert, pinging @Commish and @co commishes. Each owner is alerted once per level per season. **Counts reset when a team changes owners:** Neon has no played-on dates, so after each import the bot records the week it first sees each team's owner and only counts games from that week on (a new owner's first partial week is not counted; owners already in place when this shipped count from week 1). State for both lives in one SSM parameter. Neon doesn't sign webhook calls, so the webhook only *triggers* a fresh read of Neon: a forged call can't change the counts or repeat alerts.

`/clear-archive` needs **Manage Channels** and replies only to the caller. `/rules` is open to everyone and replies **publicly but silently**: the message is visible in the channel, but it's sent with Discord's suppress-notifications flag and `allowed_mentions: none`, so nobody gets pinged.

**Rules are read live, never copied.** The `nc2-rules` function fetches the rules message from #league-rules on each call and splits it on the `---` lines between sections, so commishes keep editing the Discord message and `/rules` always matches it. Its role can read the bot token and nothing else, so it can't delete anything.

Replies are ephemeral, so only the person who ran the command sees them.

## Reliability and security practices

- **One-step for the commissioner, safe for everything else.** `/clear-archive` deletes in one step. Any invocation that doesn't come from the slash command (console, tests, scripts) is a dry run unless it explicitly asks to delete.
- **Blast-radius limits.**
  - It only touches channels inside the one category named in `ArchiveCategory`.
  - It refuses to run if there isn't exactly one category with that name.
  - It hard-stops if more than `MaxDeletes` (40) channels would be deleted.
- **Authenticated endpoint.** Every request is checked against Discord's Ed25519 signature. Unsigned requests get a `401`.
- **Authorization in depth.** The command is registered with `default_member_permissions = Manage Channels`, and the handler checks the caller's permission bits again server-side. It also rejects requests from any other server.
- **Least-privilege IAM.**
  - The interactions role can invoke only the Janitor.
  - The Janitor role can read only its one SSM parameter, and can decrypt through KMS only via SSM.
- **No secrets in code or in this repo.** The bot token lives in an SSM SecureString. Discord IDs and the alert email are deploy-time parameters.
- **Rate-limit aware.** It honors Discord `429 retry_after` and retries.
- **Failures are loud.**
  - Partial failures still raise an error, so they show up in the Lambda `Errors` metric.
  - CloudWatch alarms email on any error and email again when the function recovers.
  - Async retries are disabled, so a failed delete run is never silently replayed.
- **Measured against SLOs.** Four SLOs (95% over 28 days) with an error budget policy, a dashboard defined in the template, and alarms for each blind spot, including an hourly canary that checks Discord can still reach the endpoint. See [docs/slo.md](docs/slo.md).
- **Audit trail.**
  - Discord audit log entries are tagged `NC2 Janitor`.
  - Each run logs who ran it and what was deleted.
  - Logs are kept for 14 days.
- **Infrastructure as code.** Everything lives in one CloudFormation stack. CI checks that the template is in sync with `src/`.
- **Keyless continuous deployment.** See below.

## CI/CD

```mermaid
flowchart LR
    P[push to main] --> V[validate<br>syntax, template drift, cfn-lint]
    V -- pass --> D[deploy job<br>environment: production]
    D -- GitHub OIDC token --> STS[AWS STS]
    STS -- 1h credentials --> GR[github-deploy-nc2 role]
    GR -- PassRole --> CFN[CloudFormation<br>as cfn-exec-nc2]
    CFN --> S[nc2-archive-janitor stack]
```

- **No AWS keys stored anywhere.** The deploy job trades a GitHub OIDC token for temporary credentials.
- **Narrow trust policy.** The deploy role trusts only the `production` environment of this repo. The `sub` claim it matches includes GitHub's immutable owner and repo IDs (`repo:pberhe@<owner-id>/nc2-league-ops@<repo-id>:environment:production`), so a deleted and re-created repo with the same name can't take over the role. The environment itself the `production` environment accepts deployments only from `main`. Pull requests and other branches run validation but can't assume the role.
- **Split privileges.** The deploy role can only create and execute change sets on this one stack and pass one role. CloudFormation does the actual work as `cfn-exec-nc2`, which is scoped to `nc2-*` Lambdas, roles, log groups, alarms and the alert topic. It can attach only the basic Lambda execution managed policy. It may also manage metric filters on `nc2-*` log groups, `nc2-*` EventBridge rules and `nc2-*` dashboards.
- **Packaging.** `scripts/deploy.sh` runs `aws cloudformation package`, which zips each `src/` folder to a private S3 bucket (public access blocked, objects expire after 30 days) before deploying.
- **One deploy at a time.** A concurrency group serializes deploys. `--no-fail-on-empty-changeset` keeps docs-only commits green.
- **Rollback** is `git revert` plus a push. CloudFormation also rolls back automatically if a stack update fails.

## Cost

Everything here stays within the always-free tier:

- **Lambda:** 1M requests/month free. Usage is a few hundred.
- **CloudWatch:** 10 alarms, 10 custom metrics and 3 dashboards free. This stack uses 7 alarms, 2 custom metrics (from log metric filters) and 1 dashboard.
- **EventBridge:** the hourly canary schedule is free; its ~720 Lambda runs a month are well inside the Lambda free tier.
- **SNS email:** free at this volume.
- **SSM Parameter Store:** standard parameters are free.

The account also has an AWS Budget that alerts at $0.01 of actual spend and at a $1 forecast.

## Repo layout

```
src/janitor/index.py        # cleanup worker: Discord REST, dry run, safety stops, follow-up message
src/rules/index.py          # /rules worker: reads #league-rules, section or keyword answers, silent public reply
src/rules_config.json       # /rules section aliases and ignored filler words
src/unplayed/index.py       # Neon webhook + /unplayed: counts force losses per owner, alerts commishes
tests/test_unplayed.py      # unit tests for force-loss counting, thresholds and de-duplication
src/commands.json           # every slash command definition (registered in one bulk overwrite)
tests/test_rules.py         # unit tests for rules parsing and answers (run in CI)
src/interactions/index.js   # Discord HTTPS endpoint: signature check, per-command authz, deferred reply
src/canary/index.py         # hourly check that Discord can still reach the endpoint
infra/dashboard.json        # CloudWatch dashboard body (SLO tiles, alarms, logs)
docs/slo.md                 # SLOs, error budget policy, what each alarm covers
scripts/build_template.py   # builds the CloudFormation template; code paths point at src/ folders
src/layer/python/nc2discord.py  # shared bot-token + Discord/HTTP helper, deployed as the nc2-discord Lambda layer
tests/test_janitor.py       # cleanup only touches Game Archive; safety stops
tests/interactions.test.js  # endpoint: Discord signature, Manage Channels gate, server check (node --test, no deps)
scripts/deploy.sh           # build + deploy + register the slash command
infra/template.json         # generated CloudFormation template (committed so it can be reviewed)
docs/runbook.md             # advance-day procedure and alert response
.github/workflows/ci.yml    # validate on every push; deploy main to AWS via OIDC
```

## Deploy your own

Prerequisites: an AWS account, the AWS CLI, Python 3, and a Discord application with a bot in your server. The bot needs the **View Channels** and **Manage Channels** permissions on the archive category.

1. Store the bot token. Use the console or the CLI, and keep it out of shell history:
   ```bash
   aws ssm put-parameter --name /nc2/discord/bot-token --type SecureString --value "$(read -rs t; echo $t)"
   ```
2. Deploy:
   ```bash
   export GUILD_ID=... APP_ID=... PUBLIC_KEY=... ALERT_EMAIL=you@example.com
   ./scripts/deploy.sh
   ```
3. Confirm the SNS subscription email.
4. Paste the `InteractionsUrl` output into **Discord Developer Portal → General Information → Interactions Endpoint URL** and save.

## Roadmap

- [x] `/clear-archive` archive cleanup
- [x] `/rules`: one search box for sections or keywords, read live from #league-rules
- [x] Force-loss alerts (Neon import webhook) and `/unplayed`
- [x] Error alarms with email alerts
- [x] Keyless CD from GitHub Actions (OIDC)
- [ ] Weekly commissioner report (new members, open teams, inactive owners)
- [ ] Madden Companion App export pipeline (API → S3 → DynamoDB) for stats and power rankings
- [x] SLOs, error budget and a CloudWatch dashboard as code ([docs/slo.md](docs/slo.md))
- [x] Hourly config canary for the Discord wiring
