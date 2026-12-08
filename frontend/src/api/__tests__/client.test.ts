/**
 * P-6.3 — 201 round-trip for `POST /v1/admissions/inquiries` against a
 * live stub server (stands in for the gateway until the full backend
 * stack is up). Verifies the exact wire format and the tracking-UUID
 * response the QA-01 success screen displays.
 */
import * as http from 'node:http';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';

const LEAD_ID = '9f8b7c6d-4a2e-4c1b-9d3f-0a1b2c3d4e5f';
const BODY = {
  name: 'Juan Dela Cruz',
  contact: '0917 123 4567',
  source: 'Facebook',
  level_of_interest: 'Kinder 1',
};

let server: http.Server;
let lastBody: string | null = null;

beforeAll(async () => {
  server = http.createServer((req, res) => {
    let body = '';
    req.on('data', (chunk: string) => {
      body += chunk;
    });
    req.on('end', () => {
      if (req.method === 'POST' && req.url === '/v1/admissions/inquiries') {
        lastBody = body;
        res.writeHead(201, { 'content-type': 'application/json' });
        res.end(JSON.stringify({ lead_id: LEAD_ID }));
        return;
      }
      // admissions-svc wraps 2xx bodies in {success, data, request_id}
      if (req.method === 'GET' && req.url === '/v1/admissions/leads') {
        res.writeHead(200, { 'content-type': 'application/json' });
        res.end(
          JSON.stringify({
            success: true,
            data: [{ lead_id: LEAD_ID, child_name: 'Juan', lead_status: 'New Inquiry' }],
            request_id: 'stub-request-id',
          }),
        );
        return;
      }
      // admissions-svc error envelope: {success: false, error: {code, message}, request_id}
      if (req.method === 'GET' && req.url === '/v1/admissions/leads/missing') {
        res.writeHead(404, { 'content-type': 'application/json' });
        res.end(
          JSON.stringify({
            success: false,
            error: { code: 'NOT_FOUND', message: 'Lead not found' },
            request_id: 'stub-request-id',
          }),
        );
        return;
      }
      res.writeHead(404, { 'content-type': 'application/json' });
      res.end(JSON.stringify({ detail: 'Not Found' }));
    });
  });
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
  const address = server.address();
  if (!address || typeof address === 'string') throw new Error('unexpected server address');
  vi.stubEnv('VITE_API_BASE_URL', `http://127.0.0.1:${address.port}`);
});

afterAll(async () => {
  await new Promise<void>((resolve) => server.close(() => resolve()));
  vi.unstubAllEnvs();
});

describe('api client 201 round-trip (P-6.3)', () => {
  it('createInquiry posts InquiryCreate and returns the tracking UUID', async () => {
    const { api } = await import('../client');
    const res = await api.createInquiry(BODY);

    expect(res.lead_id).toBe(LEAD_ID);
    expect(JSON.parse(lastBody ?? 'null')).toEqual(BODY);
  });

  it('listLeads unwraps the admissions envelope into a raw Lead[]', async () => {
    const { api } = await import('../client');
    const leads = await api.listLeads();

    expect(Array.isArray(leads)).toBe(true);
    expect(leads).toHaveLength(1);
    expect(leads[0].lead_id).toBe(LEAD_ID);
  });

  it('surfaces the admissions error-envelope message on non-2xx', async () => {
    const { apiFetch, ApiError } = await import('../client');

    await expect(apiFetch('/v1/admissions/leads/missing')).rejects.toThrow(ApiError);
    await expect(apiFetch('/v1/admissions/leads/missing')).rejects.toMatchObject({
      status: 404,
      detail: 'Lead not found',
    });
  });
});