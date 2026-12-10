import { DurableObject, WorkerEntrypoint } from 'cloudflare:workers';

const portNumber = 8000;
const internalHost = 'policy-pilot.internal';
const maxDocumentBytes = 10 * 1024 * 1024;
const documentName = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}\.pdf$/;

export class StorageBridge extends WorkerEntrypoint {
  async fetch(request) {
    const url = new URL(request.url);
    if (url.hostname !== internalHost) return new Response(null, { status: 404 });
    try {
      if (url.pathname.startsWith('/database/') && request.method === 'POST') {
        return await this.database(url.pathname.slice('/database/'.length), await request.json());
      }
      if (url.pathname.startsWith('/objects/')) {
        const name = url.pathname.slice('/objects/'.length);
        if (documentName.test(name)) return await this.document(request, 'documents/' + name);
      }
      return new Response(null, { status: 404 });
    } catch {
      return new Response(null, { status: 503 });
    }
  }

  async database(action, payload) {
    const database = this.env.DB;
    const version = () => database.prepare('SELECT version FROM workspace_version WHERE id = 1').first('version');
    if (action === 'version') return Response.json({ version: await version() });
    if (action === 'query' && payload.sql.startsWith('SELECT ')) {
      const { results } = await database.prepare(payload.sql).bind(...payload.params).all();
      return Response.json({ rows: results });
    }
    if (action === 'apply' && Number.isSafeInteger(payload.version) && Array.isArray(payload.statements)) {
      const guard = database.prepare(
        'INSERT INTO workspace_conflict(id) SELECT 0 WHERE NOT EXISTS ' +
        '(SELECT 1 FROM workspace_version WHERE id = 1 AND version = ?)',
      ).bind(payload.version);
      const writes = payload.statements.map(({ sql, params }) => database.prepare(sql).bind(...params));
      try {
        await database.batch([guard, ...writes, database.prepare('UPDATE workspace_version SET version = version + 1 WHERE id = 1')]);
      } catch (error) {
        if (await version() !== payload.version) return new Response(null, { status: 409 });
        throw error;
      }
      return Response.json({ ok: true });
    }
    return new Response(null, { status: 400 });
  }

  async document(request, key) {
    const bucket = this.env.DOCUMENTS;
    if (request.method === 'PUT') {
      const size = Number(request.headers.get('Content-Length'));
      if (!Number.isSafeInteger(size) || size < 1 || size > maxDocumentBytes) {
        return new Response(null, { status: 413 });
      }
      const bytes = await request.arrayBuffer();
      if (bytes.byteLength !== size) return new Response(null, { status: 400 });
      await bucket.put(key, bytes, { httpMetadata: { contentType: 'application/pdf' } });
      return new Response(null, { status: 204 });
    }
    if (request.method === 'GET') {
      const object = await bucket.get(key);
      if (!object) return new Response(null, { status: 404 });
      return new Response(object.body, { headers: { 'Content-Length': String(object.size) } });
    }
    if (request.method === 'DELETE') {
      await bucket.delete(key);
      return new Response(null, { status: 204 });
    }
    return new Response(null, { status: 405 });
  }
}

export class PolicyPilot extends DurableObject {
  ready;
  storageBridge = false;

  async start() {
    const container = this.ctx.container;
    const bridge = this.ctx.exports.StorageBridge({ props: {} });
    await container.interceptOutboundHttp(internalHost, bridge);
    if (!container.running) {
      if (!this.env.PILOT_PASSWORD_HASH) {
        throw new Error('PolicyPilot runtime configuration is incomplete');
      }
      container.start({
        image: container.images.web,
        instance: 'basic',
        enableInternet: false,
        entrypoint: ['sh', '/srv/deploy/render-start.sh', 'web'],
        env: {
          DATABASE_BACKEND: 'd1',
          PILOT_PASSWORD_HASH: this.env.PILOT_PASSWORD_HASH,
          PORT: String(portNumber),
          APP_ORIGIN: this.env.APP_ORIGIN,
          AUTH_MODE: 'session',
          PILOT_USER: this.env.PILOT_USER,
          SIGNUP_INVITE_CODE: this.env.SIGNUP_INVITE_CODE ?? '',
          MODEL_OPERATOR: this.env.PILOT_USER,
          DOCUMENT_STORAGE: 'r2-binding',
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
        if (result.ok) {
          this.storageBridge = true;
          return;
        }
      } catch {
        // The application has not opened its listener or finished migrations yet.
      }
      await scheduler.wait(500);
    }
    throw new Error('PolicyPilot did not start within the health check window');
  }

  async fetch(request) {
    try {
      if (!this.ctx.container.running || !this.storageBridge || this.ready) {
        this.ready ??= this.start().finally(() => { this.ready = undefined; });
        await this.ready;
      }
      const url = new URL(request.url);
      url.protocol = 'http:';
      url.host = 'container';
      const upstream = new Request(url, request);
      upstream.headers.delete('Host');
      return await this.ctx.container.getTcpPort(portNumber).fetch(upstream);
    } catch (error) {
      console.error('PolicyPilot container request failed', error?.name,
                    String(error?.message ?? '').replace(/[\r\n]/g, ' ').slice(0, 160));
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
    // A warm container keeps its original image and environment across Worker updates.
    // A version-specific instance switches releases while keeping D1 and R2 shared.
    return env.PILOT.getByName(`web-${env.RELEASE.id}`).fetch(request);
  },
};
