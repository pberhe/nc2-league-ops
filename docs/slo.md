# Service Level Objectives

Four SLOs, each **95% over a rolling 28-day window**. They are measured on the `nc2-league-ops` CloudWatch dashboard (us-west-2). Set its range to 4 weeks to read the tiles as the SLO.

| SLO | Good events / valid events | Source |
|---|---|---|
| Command availability | Function URL requests without a 5xx / requests that passed signature check (`UrlRequestCount - Url4xxCount`) | `AWS/Lambda` `Url5xxCount`, `Url4xxCount`, `UrlRequestCount` |
| Command latency | Requests answered in < 3,000 ms at the function URL / all requests | `AWS/Lambda` `UrlRequestLatency`, stat `PR(:3000)` |
| Cleanup success | Janitor runs with no error and no failed deletes / all runs | `AWS/Lambda` `Errors`, `Invocations`; `NC2/Janitor` `FailedDeletes` |
| Cleanup latency | Janitor runs finished in < 30,000 ms / all runs | `AWS/Lambda` `Duration`, stat `PR(:30000)` |

**Guardrail (not an SLO):** the Janitor never deletes a channel outside the Game Archive category. Zero tolerance.

## Why these numbers

- **3 s** is Discord's hard deadline for the first interaction response. **30 s** keeps cleanup well inside the 120 s timeout and the advance routine.
- Advances run every 48 h, so a window holds about 15–30 commands. 99% would allow zero failures. 95% allows about one, which matches the real cost: one manual cleanup.
- A window with fewer than 10 valid events is reported as "insufficient data". Any failure in it is reviewed by hand.

## Error budget policy

| State | Action |
|---|---|
| Within budget | Ship normally |
| One failure | Incident note in the repo within 48 h (what broke, fix, prevention) |
| Two or more failures | Freeze feature work; only reliability fixes merge until the window recovers |
| Same cause twice | Add a test or alarm that would have caught it |

Failures caused by a Discord or AWS outage are recorded but do not burn budget.

## What each blind spot is covered by

| Failure | Covered by |
|---|---|
| Handler crashes or times out | `nc2-interactions-errors`, `nc2-archive-janitor-errors` |
| Some channels fail to delete | Janitor raises (`Errors`), plus `NC2/Janitor FailedDeletes` for how many |
| Function URL fails before the handler runs (throttling, platform 5xx) | `nc2-interactions-url-5xx` (URL 5xx minus handler errors) |
| Discord never calls us (endpoint URL changed, public key rotated, command unregistered, bot token reset, category renamed or hidden) | Hourly `nc2-canary`, alarms `nc2-canary-failed` and `nc2-canary-missing` |
| Slow reply approaching Discord's 3 s limit | `nc2-interactions-slow` (URL latency > 2 s) |
| Slow cleanup | `nc2-archive-janitor-slow` (> 30 s) |

**Accepted residual:** network time between Discord and AWS is not measured. URL latency covers everything from AWS's edge onward; the remaining hop is typically tens of milliseconds and outside our control.

Reviewed at the end of each 28-day window in season, and before Week 1 of each new season.
