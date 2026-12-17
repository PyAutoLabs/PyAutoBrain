# Nightly release timer

A small Cloudflare Worker that starts the nightly release at 02:00 UTC. GitHub runs its own schedules hours late, so they are only the backup.

The Worker does one thing: it asks GitHub to run `nightly-release.yml`. The checks, the release and the Slack messages all happen in that workflow.

## What you need

- A Cloudflare account and Node.js.
- A fine-grained GitHub token. Resource owner `PyAutoLabs`, repository `PyAutoBrain` only, permission **Actions: Read and write**. It is listed in PyAutoMind's `policy/github_tokens.md`.

## Set it up

Run these from this folder. The first command opens a browser to log in, and the last one asks for the token, so it is never saved in a file.

```bash
npx wrangler@4 login
npx wrangler@4 deploy
npx wrangler@4 secret put GITHUB_TOKEN
```

## Test it

Do this on a day that already has a release. The nightly then stops at "already released today", so nothing is published.

1. Deploy with a start time a few minutes ahead, in UTC. This example is 21:35.

   ```bash
   npx wrangler@4 deploy --schedule "35 21 * * *"
   ```

2. Wait for a new run on the [Nightly Release page](https://github.com/PyAutoLabs/PyAutoBrain/actions/workflows/nightly-release.yml). A new schedule can take several minutes to take effect.
3. Put the real time back.

   ```bash
   npx wrangler@4 deploy
   ```

## Pause, renew or remove

- **Pause releases:** set the PyAutoBrain variable `NIGHTLY_RELEASES` to anything but `true`. This stops the timer's runs and the backup's.
- **Renew the token:** make a new one and run `secret put` again. If it expires, the backup starts the release late and says so on Slack.
- **Remove the timer:** run `npx wrangler@4 delete`. The backup keeps the nightly going, hours late.

## If it did not start

Open the Worker's logs in the Cloudflare dashboard. `HTTP 401` means the token is wrong or has expired, and `HTTP 403` or `404` means it lacks access to the repository.
