// Exercise the real web application against a disposable PostgreSQL database.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const origin = process.env.PILOT_BROWSER_ORIGIN || 'https://localhost:8443';
const password = process.env.PILOT_BROWSER_PASSWORD;
assert(password, 'Set the disposable reviewer password');
const browser = await chromium.launch({
  executablePath: process.env.PILOT_BROWSER_EXECUTABLE || undefined,
});
const context = await browser.newContext({ ignoreHTTPSErrors: true });
const anonymous = await browser.newContext({ ignoreHTTPSErrors: true });
const page = await context.newPage();
const caseTitle = 'Browser smoke · conflicting admission dates';
const sample = new URL('../../data/synthetic/exemplars/SYN-C003/', import.meta.url);
const field = page.locator('.field-row').filter({ hasText: 'Admission date' });

try {
  await page.goto(origin + '/demo#review');
  await page.getByRole('heading', { name: 'SYN-C003 · Conflicting admission dates' }).waitFor();
  assert.equal((await context.request.get(origin + '/api/cases')).status(), 401);

  await page.goto(origin + '/login');
  await page.getByLabel('Username').fill('reviewer');
  await page.getByLabel('Password', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await page.waitForFunction(() => typeof document.getElementById('new-case')?.onclick === 'function');
  await page.getByRole('button', { name: 'New case' }).click();
  await page.getByLabel('Case title').fill(caseTitle);
  await page.getByLabel('Claim context').fill('Verify the conflicting dates against the original synthetic PDFs.');
  const created = page.waitForResponse(response =>
    response.request().method() === 'POST' && response.url().endsWith('/api/cases'));
  await page.getByRole('button', { name: 'Create case' }).click();
  const caseResponse = await created;
  assert.equal(caseResponse.status(), 201);
  const casePath = '/api/cases/' + (await caseResponse.json()).id;
  await page.getByRole('heading', { name: caseTitle }).waitFor();

  for (const [kind, name] of [['claim_form', '04_claim_form.pdf'], ['discharge', '05_discharge.pdf']]) {
    await page.getByLabel('Document type').selectOption(kind);
    await page.getByLabel('Synthetic PDF').setInputFiles(fileURLToPath(new URL(name, sample)));
    const uploaded = page.waitForResponse(response =>
      response.request().method() === 'PUT' && response.url().includes('/documents?'));
    await page.getByRole('button', { name: 'Attach document' }).click();
    assert.equal((await uploaded).status(), 201);
    await page.locator('#documents').getByRole('button', { name: new RegExp(name) }).waitFor();
  }

  const reviewed = page.waitForResponse(response =>
    response.request().method() === 'POST' && response.url().endsWith('/pdf-review'));
  await page.getByRole('button', { name: 'Review PDF fields' }).click();
  const reviewResponse = await reviewed;
  assert.equal(reviewResponse.status(), 200, reviewResponse.ok() ? undefined : await reviewResponse.text());
  await field.getByText('Conflicting values').waitFor();
  for (const name of ['04_claim_form.pdf', '05_discharge.pdf']) {
    const imageResponse = page.waitForResponse(response => response.url().includes('/pages/1'));
    await field.getByRole('button', { name: new RegExp(name) }).click();
    const response = await imageResponse;
    assert.equal(response.status(), 200);
    assert.equal(response.headers()['content-type'], 'image/jpeg');
    await page.getByRole('img', { name: `${name}, page 1` }).waitFor();
    assert.equal((await anonymous.request.get(response.url())).status(), 401);
  }
  await page.getByRole('button', { name: 'Record acknowledgement' }).click();
  await page.getByRole('button', { name: 'Acknowledgement recorded' }).waitFor();
  await page.reload();
  await page.getByRole('button', { name: new RegExp(caseTitle) }).click();
  await page.getByRole('button', { name: 'Acknowledgement recorded' }).waitFor();

  const details = await (await context.request.get(origin + casePath)).json();
  const admission = details.result.review_fields.fields.ADMISSION_DATE.candidates[0];
  const correction = await context.request.post(origin + casePath + '/corrections', {
    headers: { Origin: origin },
    data: {
      review_revision: details.review_revision, field: 'ADMISSION_DATE', value: admission.value,
      reason: 'Confirmed the date on the original image.', source: 'rules',
      document_id: admission.document_id, page: admission.page,
      start_offset: admission.start_offset, end_offset: admission.end_offset,
    },
  });
  assert.equal(correction.status(), 201, await correction.text());
  const corrected = await correction.json();
  const latest = await (await context.request.get(origin + casePath)).json();
  assert.notEqual(corrected.review_revision, details.review_revision);
  assert.equal(latest.review_revision, corrected.review_revision);
  assert.equal(latest.review_acknowledged, false);

  page.once('dialog', dialog => dialog.accept());
  await page.getByRole('button', { name: 'Delete case' }).click();
  await page.getByRole('heading', { name: 'Case queue' }).waitFor();
  console.log('PASS: public demo, authenticated uploads, both original pages, persisted acknowledgement, and correction invalidation.');
} finally {
  await browser.close();
}
