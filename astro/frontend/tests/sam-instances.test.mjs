import test from "node:test";
import assert from "node:assert/strict";
import { detailBox, masksAt, packedLayer, paintMasks, palette } from "../src/sam-instances.js";

// One 3x3 block; a one-pixel mask overlaps its center; a pixel next to
// the first mask is separate. Coordinates are bottom-left native pixels.
const layer = packedLayer({
  width: 7, height: 6, packed: Buffer.from([255, 128, 128, 128]).toString("base64"),
  instances: [[0,1,2,3,4,0,9], [6,2,3,2,3,2,1], [12,4,2,4,2,3,1]],
});

test("hit-testing returns all exact overlapping masks, smallest first", () => {
  assert.deepEqual(masksAt(layer, [2.6, 3.5]).map((mask) => mask.row), [6, 0]);
  assert.deepEqual(masksAt(layer, [1.5, 4.5]).map((mask) => mask.row), [0]);
  assert.deepEqual(masksAt(layer, [2.5, 1.5]), []);
});

test("opaque contours distinguish touching and overlapping instances", () => {
  const mask = (row) => layer.instances.find((m) => m.row === row);
  assert.notEqual(mask(0).color, mask(6).color);
  assert.notEqual(mask(0).color, mask(12).color);
  const image = paintMasks(layer);
  const rgba = (x, y) => [...image.values.slice((y*7+x)*4, (y*7+x)*4+4)];
  assert.deepEqual(rgba(2, 3), [...palette[mask(6).color], 255]);
  assert.deepEqual(rgba(1, 2), [...palette[mask(0).color], 255]);
  const alone = paintMasks(layer, { only: 0 });
  assert.equal(alone.values[(3*7+2)*4+3], 77);
  const selected = paintMasks(layer, { selected: 6 });
  assert.deepEqual([...selected.values.slice((3*7+2)*4, (3*7+2)*4+4)], [255,255,255,255]);
});

test("stamp mask uses uniform translucency, including its boundary", () => {
  const { values } = paintMasks(layer, { only: 0, outline: false });
  const alpha = (x, y) => values[(y*7+x)*4+3];
  assert.equal(alpha(1, 2), 77);
  assert.equal(alpha(2, 3), 77);
  assert.equal(alpha(4, 2), 0);
});

test("detail crop includes the whole selected bbox and remains within the image", () => {
  assert.deepEqual(detailBox({width:512,height:512}, {x0:3,y0:490,x1:40,y1:511}), [0,454,58,58]);
});
