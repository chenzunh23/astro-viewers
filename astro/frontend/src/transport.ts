export function viewerUrl(path: string) {
  if (!path.startsWith("/")) return path;
  const relative = path.replace(/^\/(?:browser\/\d+\/)?/, "");
  return new URL(relative, window.location.href).href;
}

export async function api(path: string, data?: unknown) {
  const response = await fetch(
    viewerUrl(path),
    data
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(data),
        }
      : undefined,
  );
  if (!response.ok) throw Error((await response.text()).slice(0, 1000));
  return response.json();
}
export const jsonResource = (id: string, revision?: string) => {
  const query = new URLSearchParams({ id });
  if (revision) query.set("revision", revision);
  return api("/api/json?" + query);
};
const worker = new Worker(new URL("./tiles.worker.ts", import.meta.url), {
  type: "module",
});
const cache = new Map<string, any>(),
  pending = new Map<string, Promise<any>>(),
  queue: any[] = [],
  batches = new Map<number, any[]>();
let serial = 0,
  bytes = 0,
  active = 0;
const maxBytes = 192 * 1024 * 1024;
function dispatch() {
  while (active < 2 && queue.length) {
    const batch = ++serial,
      items = queue.splice(0, 16);
    active++;
    batches.set(batch, items);
    worker.postMessage({ batch, url: viewerUrl("/api/tiles"), requests: items.map((x) => x.request) });
  }
}
export function tile(request: any): Promise<any> {
  const key = JSON.stringify(request);
  if (cache.has(key)) {
    const value = cache.get(key);
    cache.delete(key);
    cache.set(key, value);
    return Promise.resolve(value);
  }
  if (pending.has(key)) return pending.get(key)!;
  const promise = new Promise((resolve, reject) =>
    queue.push({ key, request, resolve, reject }),
  );
  pending.set(key, promise);
  while (queue.length > 64) {
    const discarded = queue.shift();
    pending.delete(discarded.key);
    discarded.reject(Error("Superseded image request"));
  }
  setTimeout(dispatch, 8);
  return promise;
}
worker.onmessage = ({ data }) => {
  const items = batches.get(data.batch);
  if (!items) return;
  if (data.error) {
    for (const item of items) {
      pending.delete(item.key);
      item.reject(Error(data.error));
    }
  } else if (!data.done) {
    const item = items[data.index],
      buffer = data.buffer,
      dtype = data.header.dtype;
    const types: any = {
      "<f4": Float32Array,
      "<f8": Float64Array,
      "<i4": Int32Array,
      "<i2": Int16Array,
      "<u2": Uint16Array,
      "<u4": Uint32Array,
      "|u1": Uint8Array,
      "|i1": Int8Array,
    };
    const Constructor = types[dtype];
    if (!Constructor) {
      pending.delete(item.key);
      item.reject(Error("Unsupported dtype " + dtype));
      return;
    }
    const value = { ...data.header, values: new Constructor(buffer) };
    cache.set(item.key, value);
    bytes += buffer.byteLength;
    while (bytes > maxBytes && cache.size) {
      const first = cache.keys().next().value;
      bytes -= cache.get(first).values.byteLength;
      cache.delete(first);
    }
    pending.delete(item.key);
    item.resolve(value);
  }
  if (data.done || data.error) {
    batches.delete(data.batch);
    active--;
    dispatch();
  }
};
