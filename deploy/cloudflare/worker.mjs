import { DurableObject } from 'cloudflare:workers';

const portNumber = 8000;
const requiredSecrets = [
  'DATABASE_URL', 'PILOT_PASSWORD_HASH', 'R2_ACCOUNT_ID',
  'S3_BUCKET', 'AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY',
];

export class PolicyPilot extends DurableObject {
  ready;

  async start() {
    const container = this.ctx.container;
    if (!container.running) {
      const secrets = Object.fromEntries(requiredSecrets.map(name => [name, this.env[name]]));
      if (Object.values(secrets).some(value => !value)) {
        throw new Error('PolicyPilot runtime configuration is incomplete');
      }
      container.start({
        image: container.images.web,
        instance: 'basic',
        enableInternet: true,
        entrypoint: ['sh', '/srv/deploy/render-start.sh', 'web'],
        env: {
          ...secrets,
          PORT: String(portNumber),
          APP_ORIGIN: this.env.APP_ORIGIN,
          AUTH_MODE: 'session',
          PILOT_USER: this.env.PILOT_USER,
          MODEL_OPERATOR: this.env.PILOT_USER,
          DOCUMENT_STORAGE: 'r2',
          INFERENCE_BACKEND: 'disabled',
          PROCESSING_ENABLED: '0',
        },
      });
    }
    await container.setInactivityTimeout(60_000);
    const port = container.getTcpPort(portNumber);
    const deadline = Date.now() + 60_000;
    while (Date.now() < deadline) {
      try {
        const result = await port.fetch('http://container/healthz', { signal: AbortSignal.timeout(1500) });
        await result.body?.cancel();
        if (result.ok) return;
      } catch {
        // The application has not opened its listener or finished migrations yet.
      }
      await scheduler.wait(500);
    }
    throw new Error('PolicyPilot did not start within the health check window');
  }

  async fetch(request) {
    try {
      if (!this.ctx.container.running || this.ready) {
        this.ready ??= this.start().finally(() => { this.ready = undefined; });
        await this.ready;
      }
      const url = new URL(request.url);
      url.protocol = 'http:';
      url.host = 'container';
      const upstream = new Request(url, request);
      upstream.headers.delete('Host');
      return await this.ctx.container.getTcpPort(portNumber).fetch(upstream);
    } catch {
      return Response.json({ detail: 'PolicyPilot is temporarily unavailable.' }, {
        status: 503, headers: { 'Retry-After': '5', 'Cache-Control': 'no-store' },
      });
    }
  }
}

export default {
  fetch(request, env) {
    const url = new URL(request.url);
    const origin = new URL(env.APP_ORIGIN);
    if (url.host !== origin.host) return new Response('Not found', { status: 404 });
    if (url.protocol !== 'https:') {
      url.protocol = 'https:';
      return Response.redirect(url, 308);
    }
    return env.PILOT.getByName('web').fetch(request);
  },
};
