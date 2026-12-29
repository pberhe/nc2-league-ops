# Runbook: NC2 League Ops

## Advance-day procedure

1. In NC2, run `/clear-archive`. Wait for **"Archive is clear. Press Import in Neon."** (Use `mode: Preview` first if you want to see the list without deleting.)
2. Press **Import** in NeonSportz. Neon moves the current week's channels into Game Archive and creates the new week's channels.

## Alerts

All alerts go to the `nc2-alerts` SNS topic and arrive by email.

### `nc2-archive-janitor-errors`
The Janitor raised an error. Check the logs first:

```bash
aws logs tail /aws/lambda/nc2-archive-janitor --since 1h --region us-west-2
```

| Message | Likely cause | Fix |
|---|---|---|
| `Expected 1 'game archive' category, found 0` | The category was renamed or deleted, or the bot can't see it | Restore the name, or give the bot role View Channels on the category |
| `Expected 1 ..., found 2` | Two categories share the name | Rename one |
| `HTTP 403` | The bot lost Manage Channels on the category | Re-grant View and Manage Channels to the bot role |
| `HTTP 401` | The bot token was reset in the Developer Portal | Update the SSM parameter `/nc2/discord/bot-token` |
| `Safety stop: N channels is over MAX_DELETES` | Unexpectedly many channels in the archive | Check them manually, then raise `MaxDeletes` if that was expected |
| `rate limited` | A Discord-side rate limit that persisted | Wait a few minutes and rerun |

A failed cleanup is never retried automatically. Rerunning `/clear-archive` is safe: it only deletes what is still in the category.

### `nc2-interactions-errors`
The endpoint crashed. This is usually a code or deploy problem. Check the logs:

```bash
aws logs tail /aws/lambda/nc2-interactions --since 1h --region us-west-2
```

If Discord shows **"This interaction failed"** but there's no alarm, Discord couldn't reach the endpoint or got a bad response within 3 seconds. Check that the Interactions Endpoint URL in the Developer Portal matches the stack output `InteractionsUrl`.

### `nc2-interactions-url-5xx`
The function URL returned a 5xx that the handler itself didn't log as an error: throttling, account concurrency, or an AWS-side fault before the code ran. Check **Throttles** on the dashboard and the AWS Health Dashboard. If it lines up with an AWS incident, log it and don't count it against the error budget.

### `nc2-interactions-slow`
A reply took over 2 s at the function URL. Discord gives up at 3 s. Usually a cold start: check **Cold starts & memory** on the dashboard. If it repeats, raise the function's memory (more CPU means a faster cold start).

### `nc2-archive-janitor-slow`
A cleanup run took over 30 s. Usually Discord rate limiting on a large archive. The run still finishes as long as it stays under the 120 s timeout.

### `nc2-canary-failed`
The hourly canary found that Discord can't deliver `/clear-archive` to this stack. Fix it before the next advance. The log line says which check failed:

```bash
aws logs tail /aws/lambda/nc2-canary --since 2h --region us-west-2
```

| Problem | Fix |
|---|---|
| Interactions Endpoint URL doesn't match | Paste the stack output `InteractionsUrl` into Developer Portal → General Information |
| Public key no longer matches | Update the `DISCORD_PUBLIC_KEY` repo variable and redeploy |
| `/clear-archive` not registered | Redeploy (the deploy step re-registers the command) |
| `HTTP 401` | The bot token was reset: update `/nc2/discord/bot-token` |
| Archive category count isn't 1 | Same fixes as the Janitor's category errors above |

### `nc2-canary-missing`
The canary hasn't run in 2 hours, so nothing is watching the Discord wiring. Check that the EventBridge rule `nc2-canary-hourly` is enabled and that the last deploy succeeded.

## Manual fallback

If the bot is down, use Neon's command:
`/channels delete-games category:Game Archive delete_category:False`

## `/rules`

`/rules` reads the longest pinned message in #league-rules (if none is 200+ characters, the longest of the last 50 messages) and splits it on `---` lines. A section needs an ALL-CAPS heading line (like `TRADING`). A chunk without one, like the Penalty note, is attached to the section before it.

### `nc2-rules-errors`
| Message | Likely cause | Fix |
|---|---|---|
| `Can't read rules: check Message Content Intent + Read Message History` | Message Content Intent is off, or the bot can't read #league-rules | Developer Portal → Bot → Message Content Intent on; give the NC2 Janitor role View Channel + Read Message History in #league-rules |
| `HTTP 403` on `/channels/.../messages` | Same as above (channel permission) | Same as above |
| `HTTP 404` | #league-rules was deleted or re-created | Update the `RulesChannelId` parameter default in `scripts/build_template.py` and push |

Section lookups match the ALL-CAPS headings in the rules message. If a heading is renamed, update `aliases` and `sections` (the autocomplete list) in `src/rules_config.json`. Add more aliases or filler words in `src/rules_config.json` if members search with words the rules don't use.

## Force-loss alerts

Flow: Import in Neon → Neon POSTs `league_import_completed` to the stack output `UnplayedWebhookUrl` → `nc2-unplayed` re-reads Neon and posts to #commish-corner only for owners newly at 6 (heads-up) or 8 (boot) force losses.

- **Check counts any time:** `/unplayed` (commish only). A force loss is a regular-season game where the opponent was given the FW; fair sims don't count.
- **Owner history:** the SSM parameter `/nc2/unplayed/alerted` holds `owners` (team → owner's Discord id, season, first counted week) and `alerted` (keys `season:TEAM:discordId:level`). If a new owner's start week is wrong, edit that team's `week` there.
- **Re-send an alert:** remove that owner's key (`season:TEAM:discordId:level`) from the SSM parameter `/nc2/unplayed/alerted`, then re-import or invoke `nc2-unplayed` with `{}`.
- **Change thresholds or pinged roles:** edit the `WarnAt`, `FlagAt` or `AlertRoles` defaults in `scripts/build_template.py` and push.

### `nc2-unplayed-errors`
| Message | Likely cause | Fix |
|---|---|---|
| `Posted, but found only N of the roles …` | A commish role was renamed | Update `AlertRoles` |
| `POST /channels/.../messages -> HTTP 403` | Bot lost access to #commish-corner | NC2 Janitor role: View Channel, Send Messages, Mention @everyone/@here/All Roles in #commish-corner |
| `GET https://neonsportz.com/... -> HTTP …` | Neon API down or changed | Retry later; check Neon's API reference |

No alerts after an import? Check Neon → Administration → Imports → Import webhook: URL is `UnplayedWebhookUrl`, Send automatically is on.

## Deploys and rollback

- Every push to `main` deploys automatically after validation passes. Watch it under **Actions** in GitHub.
- **Roll back:** run `git revert <bad commit>` and push. The pipeline deploys the previous version.
- **Failed stack update:** CloudFormation rolls back by itself. The run log shows the failing resource and reason.
- **`Not authorized to perform sts:AssumeRoleWithWebIdentity`:** the job didn't run in the `production` environment from `main`, or the trust policy on `github-deploy-nc2` doesn't match the token's `sub`. GitHub's `sub` includes immutable IDs: `repo:pberhe@<owner-id>/nc2-league-ops@<repo-id>:environment:production`. Look up the rejected `sub` in CloudTrail (`AssumeRoleWithWebIdentity`, `userIdentity.userName`).

## Rotating the bot token

1. In the Developer Portal, go to **Bot → Reset Token**.
2. Paste the new token into the SSM parameter `/nc2/discord/bot-token`.
3. The Janitor caches the token per container. To force a refresh, redeploy or wait for idle containers to recycle (usually minutes).
