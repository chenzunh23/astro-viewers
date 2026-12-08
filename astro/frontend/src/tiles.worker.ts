import { BlockParser, decodeBlock } from "./codec.js";
self.onmessage = async (event) => {
  const { batch, requests, url } = event.data;
  let index = 0;
  try {
    const response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ requests }),
    });
    if (!response.ok) throw Error(await response.text());
    const parser = new BlockParser((header, payload) => {
      const buffer = decodeBlock(header, payload);
      self.postMessage({ batch, index: index++, header, buffer }, [buffer]);
    });
    const reader = response.body!.getReader();
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      parser.push(value);
    }
    parser.finish();
    if (index !== requests.length) throw Error("Missing image block");
    self.postMessage({ batch, done: true });
  } catch (error) {
    self.postMessage({ batch, error: String(error) });
  }
};
