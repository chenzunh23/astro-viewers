import { decompress } from "fzstd";
export function decodeBlock(header, payload) {
  let raw = header.codec === "zstd" ? decompress(payload) : payload;
  if (header.codec !== "none" && header.codec !== "zstd")
    throw Error("Unknown codec");
  if (raw.byteLength !== header.byteLength)
    throw Error("Truncated pixel payload");
  if (header.shuffle) {
    const output = new Uint8Array(raw.length),
      count = raw.length / header.shuffle;
    for (let byte = 0; byte < header.shuffle; byte++)
      for (let i = 0; i < count; i++)
        output[i * header.shuffle + byte] = raw[byte * count + i];
    raw = output;
  }
  return raw.slice().buffer;
}
export class BlockParser {
  constructor(receive) {
    this.receive = receive;
    this.pending = new Uint8Array();
  }
  push(chunk) {
    const merged = new Uint8Array(this.pending.length + chunk.length);
    merged.set(this.pending);
    merged.set(chunk, this.pending.length);
    this.pending = merged;
    while (this.pending.length >= 4) {
      const size = new DataView(
        this.pending.buffer,
        this.pending.byteOffset,
        4,
      ).getUint32(0, true);
      if (size > 65536) throw Error("Invalid block header size");
      if (this.pending.length < 4 + size) return;
      const header = JSON.parse(
        new TextDecoder().decode(this.pending.subarray(4, 4 + size)),
      );
      if (
        !Number.isSafeInteger(header.payloadLength) ||
        header.payloadLength < 0 ||
        header.payloadLength > 16 * 1024 * 1024
      )
        throw Error("Invalid payload size");
      const end = 4 + size + header.payloadLength;
      if (this.pending.length < end) return;
      this.receive(header, this.pending.subarray(4 + size, end));
      this.pending = this.pending.slice(end);
    }
  }
  finish() {
    if (this.pending.length) throw Error("Incomplete image stream");
  }
}
