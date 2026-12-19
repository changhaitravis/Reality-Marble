'use strict';

const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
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

test('gen_scene_lighting.py tracks light direction, handles flat scenes, and stays directional', () => {
  const scriptPath = path.join(__dirname, '..', 'gen_scene_lighting.py');
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'rm-light-test-'));
  try {
    const outJson = execFileSync('python3', ['-c', `
import sys, json, numpy as np
sys.path.insert(0, ${JSON.stringify(path.join(__dirname, '..'))})
import gen_scene_lighting as g

# 1. Flat uniform image -> fallback
flat = np.full((64, 64, 3), 0.5, dtype=np.float32)
l_flat = g.analyze_lighting(flat)
assert l_flat['is_fallback'] is True

# 2. Bright sky at top, dark ground at bottom -> upward light (ly < 0)
top = np.full((64, 64, 3), 0.12, dtype=np.float32)
top[:20, :, :] = [0.92, 0.96, 1.0]
l_top = g.analyze_lighting(top)
assert l_top['is_fallback'] is False
assert l_top['direction'][1] < -0.2

# 3. Warm light on right side -> rightward light (lx > 0)
side = np.full((64, 64, 3), 0.10, dtype=np.float32)
side[:, 44:, :] = [1.0, 0.85, 0.55]
l_side = g.analyze_lighting(side)
assert l_side['is_fallback'] is False
assert l_side['direction'][0] > 0.2

# 4. Overlay check (directional, subtle max alpha, no uniform black ring)
ov = g.render_lighting_overlay(l_side, 128, pre_rotate_180=False)
assert ov.shape == (128, 128, 4)
assert ov.dtype == np.uint8
left_mean = float(ov[64, :16, :3].mean())
right_mean = float(ov[64, 112:, :3].mean())
assert right_mean > left_mean, (right_mean, left_mean)
print(json.dumps({
  "top_dir": [round(float(x), 3) for x in l_top["direction"]],
  "side_dir": [round(float(x), 3) for x in l_side["direction"]],
  "left_rgb_mean": round(left_mean, 1),
  "right_rgb_mean": round(right_mean, 1),
  "max_alpha": int(ov[..., 3].max())
}))
`], { encoding: 'utf8' });

    const stats = JSON.parse(outJson.trim());
    assert.ok(stats.max_alpha <= 160, `expected subtle highlight alpha, got ${stats.max_alpha}`);
    assert.ok(stats.right_rgb_mean > stats.left_rgb_mean);
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
  assert.ok(fs.existsSync(scriptPath));
});
