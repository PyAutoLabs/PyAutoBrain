// Start the nightly release. This is a doorbell: every gate, the pause switch
// and all reporting live in the workflow it starts.

const ATTEMPTS = 4;
const WAIT_MS = 20_000;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// A refusal that will not change on a retry (bad token, wrong repo or input).
const isPermanent = (status) => status >= 400 && status < 500 && status !== 429;

export async function startNightly(env, { fetch = globalThis.fetch, wait = sleep } = {}) {
  if (!env.GITHUB_TOKEN) throw new Error("GITHUB_TOKEN secret is not set");
  const url = `https://api.github.com/repos/${env.REPO}/actions/workflows/${env.WORKFLOW}/dispatches`;

  let problem = "";
  for (let attempt = 1; attempt <= ATTEMPTS; attempt++) {
    let status = 0;
    try {
      const response = await fetch(url, {
        method: "POST",
        headers: {
          Accept: "application/vnd.github+json",
          Authorization: `Bearer ${env.GITHUB_TOKEN}`,
          "Content-Type": "application/json",
          "User-Agent": "nightly-release-timer",
          "X-GitHub-Api-Version": "2022-11-28",
        },
        body: JSON.stringify({ ref: "main", inputs: { trigger: "timer", dry_run: "false" } }),
      });
      if (response.ok) {
        console.log(`started ${env.WORKFLOW} (HTTP ${response.status}, attempt ${attempt})`);
        return;
      }
      status = response.status;
      problem = `HTTP ${status}: ${(await response.text()).slice(0, 200)}`;
    } catch (error) {
      problem = String(error);
    }
    console.error(`attempt ${attempt}: ${problem}`);
    if (isPermanent(status)) break;
    if (attempt < ATTEMPTS) await wait(WAIT_MS);
  }
  // Throwing marks the cron event as failed in Cloudflare. GitHub's backup
  // schedule then starts the night late and says so on Slack.
  throw new Error(`could not start ${env.WORKFLOW}: ${problem}`);
}
