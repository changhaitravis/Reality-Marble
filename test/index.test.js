'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const { soratamafy, sanitizeExtension } = require('../index.js');

function createMockRes() {
  const headers = {};
  const res = {
    statusCode: 200,
    headers,
    headersSent: false,
    body: undefined,
    header(name, value) {
      headers[name.toLowerCase()] = value;
      return res;
    },
    setHeader(name, value) {
      headers[name.toLowerCase()] = value;
    },
    status(code) {
      res.statusCode = code;
      return res;
    },
    send(payload) {
      res.headersSent = true;
      res.body = payload;
      return res;
    },
    json(payload) {
      res.headersSent = true;
      res.body = payload;
      return res;
    },
    end() {
      res.headersSent = true;
      return res;
    }
  };
  return res;
}

test('sanitizeExtension keeps safe image extensions and rejects unsafe names', () => {
  assert.equal(sanitizeExtension('photo.JPG'), '.jpg');
  assert.equal(sanitizeExtension('image.webp'), '.webp');
  assert.equal(sanitizeExtension('file.png'), '.png');
  assert.equal(sanitizeExtension('evil"$(id)".jpg'), '.jpg');
  assert.equal(sanitizeExtension('noext'), '.jpg');
  assert.equal(sanitizeExtension('bad.ext$name'), '.jpg');
  assert.equal(sanitizeExtension(null), '.jpg');
});

test('OPTIONS returns 204 with CORS headers', async () => {
  const req = { method: 'OPTIONS', headers: {} };
  const res = createMockRes();

  await soratamafy(req, res);

  assert.equal(res.statusCode, 204);
  assert.equal(res.headers['access-control-allow-origin'], '*');
  assert.equal(res.headers['access-control-allow-methods'], 'GET, POST, OPTIONS');
});

test('GET returns service metadata JSON', async () => {
  const req = { method: 'GET', headers: {} };
  const res = createMockRes();

  await soratamafy(req, res);

  assert.equal(res.statusCode, 200);
  assert.equal(res.body.service, 'Reality Marble (Soratamafy)');
  assert.equal(res.body.version, '2.0.0');
});

test('unsupported HTTP method returns 405', async () => {
  const req = { method: 'PUT', headers: {} };
  const res = createMockRes();

  await soratamafy(req, res);

  assert.equal(res.statusCode, 405);
});

test('POST with invalid multipart headers returns 400', async () => {
  const req = {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    rawBody: Buffer.from('{}')
  };
  const res = createMockRes();

  await soratamafy(req, res);

  assert.equal(res.statusCode, 400);
  assert.match(res.body, /Invalid multipart request headers/);
});

test('POST with multipart form missing file returns 400', async () => {
  const boundary = '----RealityMarbleTestBoundary';
  const rawBody = Buffer.from(
    `--${boundary}\r\n` +
    `Content-Disposition: form-data; name="note"\r\n\r\n` +
    `hello\r\n` +
    `--${boundary}--\r\n`
  );
  const req = {
    method: 'POST',
    headers: { 'content-type': `multipart/form-data; boundary=${boundary}` },
    rawBody
  };
  const res = createMockRes();

  await soratamafy(req, res);

  assert.equal(res.statusCode, 400);
  assert.match(res.body, /No file uploaded/);
});
