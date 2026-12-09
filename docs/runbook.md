# Runbook: NC2 League Ops

## Advance-day procedure

1. In NC2, run `/clear-archive` (Preview). Check that the list contains only last week's game channels.
2. Run `/clear-archive mode: Delete`. Wait for **"Archive is clear. Press Import in Neon."**
3. Press **Import** in NeonSportz. Neon moves the current week's channels into Game Archive and creates the new week's channels.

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

A failed cleanup is never retried automatically. Rerunning `/clear-archive mode: Delete` is safe: it only deletes what is still in the category.

### `nc2-interactions-errors`
The endpoint crashed. This is usually a code or deploy problem. Check the logs:

```bash
aws logs tail /aws/lambda/nc2-interactions --since 1h --region us-west-2
```

If Discord shows **"This interaction failed"** but there's no alarm, Discord couldn't reach the endpoint or got a bad response within 3 seconds. Check that the Interactions Endpoint URL in the Developer Portal matches the stack output `InteractionsUrl`.

## Manual fallback

If the bot is down, use Neon's command:
`/channels delete-games category:Game Archive delete_category:False`

## Deploys and rollback

- Every push to `main` deploys automatically after validation passes. Watch it under **Actions** in GitHub.
- **Roll back:** run `git revert <bad commit>` and push. The pipeline deploys the previous version.
- **Failed stack update:** CloudFormation rolls back by itself. The run log shows the failing resource and reason.
- **`Not authorized to perform sts:AssumeRoleWithWebIdentity`:** the job didn't run in the `production` environment from `main`, or the trust policy on `github-deploy-nc2` doesn't match the token's `sub`. GitHub's `sub` includes immutable IDs: `repo:pberhe@<owner-id>/nc2-league-ops@<repo-id>:environment:production`. Look up the rejected `sub` in CloudTrail (`AssumeRoleWithWebIdentity`, `userIdentity.userName`).

## Rotating the bot token

1. In the Developer Portal, go to **Bot → Reset Token**.
2. Paste the new token into the SSM parameter `/nc2/discord/bot-token`.
3. The Janitor caches the token per container. To force a refresh, redeploy or wait for idle containers to recycle (usually minutes).
