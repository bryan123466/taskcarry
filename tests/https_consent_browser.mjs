// Optional Chrome relay test. All endpoints and credentials belong to its loopback fixture.
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";

async function until(read, step) {
  for (let attempt = 0; attempt < 120; attempt++) {
    const value = await read();
    if (value) return value;
    await delay(60);
  }
  throw new Error("Timed out during " + step);
}

async function run(config) {
  if (new URL(config.authorization).hostname !== "127.0.0.1") throw new Error("Expected loopback issuer");
  const info = await until(() => readFile(join(config.profile, "DevToolsActivePort"), "utf8").catch(() => null), "browser startup");
  const port = Number(info.split(/\r?\n/)[0]);
  const targets = await (await fetch("http://127.0.0.1:" + port + "/json/list")).json();
  const socket = new WebSocket(targets.find(target => target.type === "page").webSocketDebuggerUrl);
  await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject; });
  const pending = new Map();
  let id = 0;
  let blocked = false;
  socket.onmessage = ({ data }) => {
    const msg = JSON.parse(data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error("Browser command failed"));
      else resolve(msg.result);
    } else if (msg.method === "Log.entryAdded") {
      const entry = msg.params.entry;
      if (entry.source === "security" && entry.text.includes("form-action")) blocked = true;
    }
  };
  function call(method, params = {}) {
    return new Promise((resolve, reject) => {
      pending.set(++id, { resolve, reject });
      socket.send(JSON.stringify({ id, method, params }));
    });
  }
  async function evaluate(expression) {
    const response = await call("Runtime.evaluate", { expression, returnByValue: true, userGesture: true });
    return response.result.value;
  }
  try {
    await call("Log.enable");
    await call("Page.enable");
    await call("Page.navigate", { url: config.authorization });
    await until(() => evaluate("!!document.querySelector('input[name=owner_code]')").catch(() => false), "consent page");
    await evaluate("document.querySelector('input[name=owner_code]').value=" + JSON.stringify(config.owner) +
      ";document.querySelector('form button').click();true");
    return await until(async () => {
      if (blocked) return "form-policy-blocked";
      if (await evaluate("!!document.getElementById('relay-completed')").catch(() => false)) return "arrived";
    }, "application callback");
  } finally {
    socket.send(JSON.stringify({ id: ++id, method: "Browser.close" }));
    socket.close();
  }
}

const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
try {
  console.log(await run(JSON.parse(Buffer.concat(chunks))));
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
