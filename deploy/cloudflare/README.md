# PolicyPilot Cloudflare migration

The target is `https://policypilot.fizzmoth.dev`. Cloudflare runs one named container for the reviewer workspace. PostgreSQL holds case and review data, and R2 continues to hold the original PDFs. The public synthetic demo and video come from the same image as the private workspace.

## Copy the database before deploying

Use the Render external connection string for the source and a direct connection to a fresh PostgreSQL 16 or newer database for the target. Set `POLICYPILOT_SOURCE_DATABASE_URL` and `POLICYPILOT_TARGET_DATABASE_URL` through a secret store in a shell with the pilot dependencies and PostgreSQL client tools installed. Use TLS for both remote connections.

```sh
python deploy/cloudflare/migrate_database.py backup /secure/backup/policypilot.dump
python deploy/cloudflare/migrate_database.py restore /secure/backup/policypilot.dump
```

Take the final backup during a quiet window when the existing workspace has stopped accepting writes. The archive excludes old login sessions because reviewers will sign in again on the new domain. The restore uses one database transaction, requires an empty public schema, and reports the case and document counts. Keep the private archive and compare the counts against Render before routing traffic. Keep the existing R2 bucket and object keys so the restored document records resolve to the same PDFs.

## Deploy through GitHub Actions

Workers Paid must be active on the Cloudflare account. Configure the `cloudflare-production` GitHub environment with the account ID variable `CLOUDFLARE_ACCOUNT_ID` and two secrets.

| Secret | Value |
| --- | --- |
| `CLOUDFLARE_API_TOKEN` | A deploy token with access to Workers scripts, Containers, and the custom domain in the `fizzmoth.dev` zone. |
| `POLICYPILOT_CLOUDFLARE_SECRETS` | JSON with `DATABASE_URL` for the target, `PILOT_PASSWORD_HASH`, `R2_ACCOUNT_ID`, `S3_BUCKET`, `AWS_ACCESS_KEY_ID`, and `AWS_SECRET_ACCESS_KEY`. Use bucket-scoped R2 credentials. |

Run **PolicyPilot checks** on `main` with **Deploy the verified app to policypilot.fizzmoth.dev** selected. Wrangler builds the existing Dockerfile, uploads the container and binds the custom hostname. On startup the app applies any pending database migrations. The workflow then verifies HTTPS, the public demo and anonymous API rejection.

With the synthetic reviewer account, verify authenticated uploads, both admission-date citations, original PDF download and acknowledgement using SYN-C003. When the new database is serving verified writes, retire the Render web service separately from any backup or source database cleanup.
