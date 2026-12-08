# PolicyPilot Cloudflare migration

The target is `https://policypilot.fizzmoth.dev`. Cloudflare runs one named container for the reviewer workspace. D1 holds case and review data, and the existing `policypilot-staging` R2 bucket holds original PDFs. The public synthetic demo and video come from the same image as the private workspace.

## Import the existing data

Apply `pilot/d1-schema.sql` to the empty `policypilot` D1 database. While the source workspace is quiet, take a fresh Render snapshot of the tables listed in `deploy/cloudflare/d1-import.py`. The import checks the schema and table relationships locally and aborts on a populated or previously imported workspace.

```sh
python deploy/cloudflare/d1-import.py /secure/backup/render-snapshot.json > /secure/backup/d1-import.sql
```

Apply the generated SQL in a single D1 batch. Keep the PostgreSQL archive as a recovery copy, and compare case, document, and review counts before routing traffic. Reviewers sign in again on the new domain.

## Deploy through GitHub Actions

Workers Paid must be active on the Cloudflare account. Configure the `cloudflare-production` GitHub environment with the account ID variable `CLOUDFLARE_ACCOUNT_ID` and two secrets.

| Secret | Value |
| --- | --- |
| `CLOUDFLARE_API_TOKEN` | A deploy token with access to Workers scripts, Containers, and the custom domain in the `fizzmoth.dev` zone. |
| `POLICYPILOT_CLOUDFLARE_SECRETS` | JSON with the reviewer’s `PILOT_PASSWORD_HASH`. Add `SIGNUP_INVITE_CODE` (16+ characters) to let people create accounts on the sign-in page with that code; without it signup is off; the deploy job applies `pilot/d1-schema.sql` first so the accounts table exists. The container uses the deployment’s private D1 and R2 bindings. |

Run **PolicyPilot checks** on `main` with **Deploy the verified app to policypilot.fizzmoth.dev** selected. Wrangler builds the Dockerfile, which runs the pilot test gate, then uploads the container and binds the custom hostname. The workflow verifies HTTPS, the public demo and anonymous API rejection. Pushes and pull requests run the separate browser suite.

With the synthetic reviewer account, verify authenticated uploads, both admission-date citations, original PDF download and acknowledgement using SYN-C003. When the new database is serving verified writes, retire the Render web service separately from any backup or source database cleanup.
