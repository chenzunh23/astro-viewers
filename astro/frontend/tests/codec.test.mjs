import test from "node:test";
import assert from "node:assert/strict";
import { BlockParser, decodeBlock } from "../src/codec.js";
test("Fragmented batches decode exactly once including split headers", () => {
  const pixels = new Float32Array([0, -0, NaN, 1e-6, -3.5]);
  const payload = new Uint8Array(pixels.buffer);
  const header = {
    codec: "none",
    shuffle: 0,
    payloadLength: payload.length,
    byteLength: payload.length,
  };
  const json = new TextEncoder().encode(JSON.stringify(header));
  const block = new Uint8Array(4 + json.length + payload.length);
  new DataView(block.buffer).setUint32(0, json.length, true);
  block.set(json, 4);
  block.set(payload, 4 + json.length);
  const results = [];
  const parser = new BlockParser((h, p) =>
    results.push(new Uint8Array(decodeBlock(h, p))),
  );
  const stream = new Uint8Array(block.length * 2);
  stream.set(block);
  stream.set(block, block.length);
  for (let i = 0; i < stream.length; i += 3)
    parser.push(stream.slice(i, i + 3));
  parser.finish();
  assert.equal(results.length, 2);
  assert.deepEqual(results[0], payload);
  assert.deepEqual(results[1], payload);
});
test("Truncated network stream is an error", () => {
  const parser = new BlockParser(() => {});
  parser.push(new Uint8Array([1, 0]));
  assert.throws(() => parser.finish());
});
test("Byte shuffle reverses without numerical conversion", () => {
  const raw = new Uint8Array([1, 5, 2, 6, 3, 7, 4, 8]);
  assert.deepEqual(
    new Uint8Array(
      decodeBlock({ codec: "none", shuffle: 4, byteLength: 8 }, raw),
    ),
    new Uint8Array([1, 2, 3, 4, 5, 6, 7, 8]),
  );
});
