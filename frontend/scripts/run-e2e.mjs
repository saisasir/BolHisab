import { spawn } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";

const frontendDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const viteBin =
  process.env.E2E_VITE_BIN || path.join(frontendDir, "node_modules", "vite", "bin", "vite.js");
const pwBin =
  process.env.E2E_PW_BIN || path.join(frontendDir, "node_modules", "@playwright", "test", "cli.js");
const distIndexPath = path.join(frontendDir, "dist", "index.html");
const previewHost = "127.0.0.1";
const previewPort = Number(process.env.E2E_PREVIEW_PORT || 4173);
const previewUrl = `http://${previewHost}:${previewPort}/`;
const isCI = ["1", "true", "yes"].includes(String(process.env.CI || "").toLowerCase());

const APP_TITLE_MARKER = "<title>BolHisab — Your shop, in your words</title>";
const APP_ROOT_MARKER = '<div id="root"></div>';

function isPortOpen(host, port, timeoutMs = 500) {
  return new Promise((resolve) => {
    const socket = net.createConnection({ host, port });
    const done = (open) => {
      socket.removeAllListeners();
      socket.destroy();
      resolve(open);
    };
    socket.once("connect", () => done(true));
    socket.once("error", () => done(false));
    socket.setTimeout(timeoutMs, () => done(false));
  });
}

function fetchHttp(url, { maxBytes = 262144, timeoutMs = 1500 } = {}) {
  return new Promise((resolve) => {
    const req = http.get(url, (res) => {
      let total = 0;
      const chunks = [];
      let truncated = false;
      res.on("data", (chunk) => {
        if (total + chunk.length <= maxBytes) {
          chunks.push(chunk);
          total += chunk.length;
        } else {
          truncated = true;
          res.destroy();
        }
      });
      res.on("end", () => {
        resolve({
          ok: true,
          statusCode: res.statusCode ?? 0,
          headers: res.headers,
          body: Buffer.concat(chunks).toString("utf8"),
          truncated,
        });
      });
      res.on("close", () => {
        if (truncated) {
          resolve({
            ok: true,
            statusCode: res.statusCode ?? 0,
            headers: res.headers,
            body: Buffer.concat(chunks).toString("utf8"),
            truncated: true,
          });
        }
      });
    });
    req.on("error", (err) => resolve({ ok: false, error: err.message }));
    req.setTimeout(timeoutMs, () => {
      req.destroy();
      resolve({ ok: false, error: "timeout" });
    });
  });
}

function readExpectedFrontendMarkers() {
  if (!fs.existsSync(distIndexPath)) {
    return { ok: false, reason: "built dist/index.html is missing" };
  }
  const html = fs.readFileSync(distIndexPath, "utf8");
  const scriptMatch = html.match(/<script[^>]+src=["'](\/assets\/[^"']+\.js)["']/i);
  const entryAssetPath = scriptMatch ? scriptMatch[1] : null;
  if (!html.includes(APP_TITLE_MARKER) || !html.includes(APP_ROOT_MARKER) || !entryAssetPath) {
    return {
      ok: false,
      reason: "built dist/index.html does not contain expected BolHisab markers",
    };
  }
  return { ok: true, entryAssetPath };
}

async function verifyBolHisabPreview(url) {
  const markers = readExpectedFrontendMarkers();
  if (!markers.ok) {
    return markers;
  }

  const indexRes = await fetchHttp(url);
  if (!indexRes.ok) {
    return { ok: false, reason: `HTTP request failed (${indexRes.error})` };
  }
  if (indexRes.statusCode !== 200) {
    return { ok: false, reason: `expected HTTP 200 but received HTTP ${indexRes.statusCode}` };
  }
  const contentType = String(indexRes.headers["content-type"] || "").toLowerCase();
  if (!contentType.includes("text/html")) {
    return { ok: false, reason: `unexpected content-type '${contentType || "missing"}'` };
  }
  if (
    !indexRes.body.includes(APP_TITLE_MARKER) ||
    !indexRes.body.includes(APP_ROOT_MARKER) ||
    !indexRes.body.includes(markers.entryAssetPath)
  ) {
    return {
      ok: false,
      reason: `HTML response does not match built BolHisab frontend (${markers.entryAssetPath})`,
    };
  }

  const assetUrl = new URL(markers.entryAssetPath, url).toString();
  const assetRes = await fetchHttp(assetUrl, { maxBytes: 4096 });
  if (!assetRes.ok || assetRes.statusCode !== 200) {
    return {
      ok: false,
      reason: `built frontend asset ${markers.entryAssetPath} did not return HTTP 200`,
    };
  }
  const assetType = String(assetRes.headers["content-type"] || "").toLowerCase();
  if (!assetType.includes("javascript") && !assetType.includes("ecmascript")) {
    return {
      ok: false,
      reason: `built asset ${markers.entryAssetPath} returned non-JS content-type '${assetType}'`,
    };
  }

  return { ok: true, entryAssetPath: markers.entryAssetPath };
}

function isServerReady(url) {
  return verifyBolHisabPreview(url).then((res) => res.ok);
}

function waitForClose(proc, timeoutMs) {
  if (!proc || proc.exitCode !== null || proc.signalCode !== null) {
    return Promise.resolve(true);
  }
  return new Promise((resolve) => {
    let settled = false;
    const done = (exited) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      proc.removeListener("close", onClose);
      resolve(exited);
    };
    const onClose = () => done(true);
    const timer = setTimeout(() => done(false), timeoutMs);
    proc.once("close", onClose);
  });
}

function runTaskkill(pid, force, timeoutMs) {
  return new Promise((resolve) => {
    const args = ["/PID", String(pid), "/T"];
    if (force) args.push("/F");
    const killer = spawn("taskkill", args, { stdio: "ignore", windowsHide: true });
    let finished = false;
    const done = (ok) => {
      if (finished) return;
      finished = true;
      clearTimeout(timer);
      resolve(ok);
    };
    const timer = setTimeout(() => {
      try {
        killer.kill("SIGKILL");
      } catch {
        // Ignore taskkill timeout cleanup errors
      }
      done(false);
    }, timeoutMs);
    killer.once("error", () => done(false));
    killer.once("exit", (code) => done(code === 0));
  });
}

async function terminateProcessTree(proc, { gracefulMs = 800, forceMs = 2000 } = {}) {
  if (!proc || !proc.pid) return;
  if (proc.stderr) proc.stderr.destroy();
  if (proc.stdout) proc.stdout.destroy();
  if (proc.exitCode !== null || proc.signalCode !== null) {
    return;
  }

  const pid = proc.pid;
  if (process.platform === "win32") {
    // Attempt graceful process-tree termination first while the parent PID is still alive
    // so Windows can walk descendant workers (Vite/Playwright/Chromium) cleanly.
    const gentleOk = await runTaskkill(pid, false, gracefulMs);
    if (await waitForClose(proc, gentleOk ? gracefulMs : 100)) {
      return;
    }
    await runTaskkill(pid, true, forceMs);
    if (await waitForClose(proc, forceMs)) {
      return;
    }
    try {
      proc.kill("SIGKILL");
    } catch {
      // Process already exited
    }
    await waitForClose(proc, 300);
    return;
  }

  try {
    proc.kill("SIGTERM");
  } catch {
    return;
  }
  if (await waitForClose(proc, gracefulMs)) {
    return;
  }
  try {
    proc.kill("SIGKILL");
  } catch {
    // Ignore already-exited child
  }
  await waitForClose(proc, forceMs);
}

let activeChild = null;
let serverProc = null;
let startedByRunner = false;
let shuttingDown = false;
let signalExitCode = null;
let cleanupPromise = null;

function runChild(cmd, args, options, onSpawn) {
  return new Promise((resolve) => {
    if (shuttingDown) {
      resolve({ code: signalExitCode ?? 1, signal: null, error: null });
      return;
    }
    const child = spawn(cmd, args, options);
    if (onSpawn) onSpawn(child);
    let settled = false;
    const finish = (code, signal, error) => {
      if (settled) return;
      settled = true;
      if (onSpawn) onSpawn(null);
      resolve({ code: code ?? (signal ? 1 : 1), signal: signal ?? null, error: error ?? null });
    };
    child.once("error", (err) => finish(1, null, err));
    child.once("close", (code, signal) => finish(code, signal, null));
  });
}

function waitForServer(url, proc, getStderr, timeoutMs = 30000) {
  return new Promise((resolve, reject) => {
    let settled = false;
    const startedAt = Date.now();
    let timer = null;

    const cleanup = () => {
      if (timer) clearTimeout(timer);
      proc.removeListener("error", onError);
      proc.removeListener("exit", onExit);
    };
    const fail = (err) => {
      if (settled) return;
      settled = true;
      cleanup();
      reject(err);
    };
    const succeed = () => {
      if (settled) return;
      settled = true;
      cleanup();
      resolve();
    };
    const onError = (err) => {
      fail(new Error(`Failed to spawn preview server: ${err.message}`));
    };
    const onExit = (code, signal) => {
      const stderrText = getStderr().trim();
      const suffix = stderrText ? `\n${stderrText}` : "";
      fail(
        new Error(
          `Preview server exited before becoming ready (code=${code}, signal=${signal}).${suffix}`
        )
      );
    };

    proc.once("error", onError);
    proc.once("exit", onExit);

    const poll = async () => {
      if (settled) return;
      if (shuttingDown) {
        fail(new Error("Interrupted while waiting for preview server readiness."));
        return;
      }
      if (await isServerReady(url)) {
        succeed();
        return;
      }
      if (Date.now() - startedAt >= timeoutMs) {
        fail(new Error(`Preview server did not become ready at ${url} within ${timeoutMs}ms.`));
        return;
      }
      timer = setTimeout(poll, 150);
    };
    poll();
  });
}

async function stopOwnedProcesses() {
  if (cleanupPromise) {
    return cleanupPromise;
  }
  cleanupPromise = (async () => {
    const child = activeChild;
    activeChild = null;
    if (child) {
      await terminateProcessTree(child);
    }
    if (startedByRunner && serverProc) {
      const proc = serverProc;
      serverProc = null;
      startedByRunner = false;
      await terminateProcessTree(proc);
    }
  })();
  return cleanupPromise;
}

async function handleSignal(signal) {
  const code = signal === "SIGINT" ? 130 : 143;
  if (shuttingDown) {
    return;
  }
  shuttingDown = true;
  signalExitCode = code;
  console.error(`\n[e2e] Received ${signal}; terminating owned child processes...`);
  const safetyTimer = setTimeout(() => {
    console.error(`[e2e] Forced exit after cleanup timeout (${signal}).`);
    process.exit(code);
  }, 6000);
  safetyTimer.unref();
  try {
    await stopOwnedProcesses();
  } finally {
    clearTimeout(safetyTimer);
    process.exit(code);
  }
}

process.on("SIGINT", () => void handleSignal("SIGINT"));
process.on("SIGTERM", () => void handleSignal("SIGTERM"));

async function main() {
  // 1. Production build
  const build = await runChild(
    process.execPath,
    [viteBin, "build"],
    { cwd: frontendDir, stdio: "inherit" },
    (child) => {
      activeChild = child;
    }
  );
  if (shuttingDown) {
    return signalExitCode ?? 1;
  }
  if (build.error) {
    console.error(`[e2e] Failed to run production build: ${build.error.message}`);
    return 1;
  }
  if (build.code !== 0) {
    console.error(`[e2e] Production build failed with exit code ${build.code}.`);
    return build.code || 1;
  }

  // 2. Check existing server / port conflict before starting preview server
  const portBusy = await isPortOpen(previewHost, previewPort);
  if (shuttingDown) {
    return signalExitCode ?? 1;
  }
  if (portBusy) {
    if (isCI) {
      console.error(
        `[e2e] Port conflict: CI mode forbids reusing an already-running process on ${previewUrl}.`
      );
      return 1;
    }
    const verified = await verifyBolHisabPreview(previewUrl);
    if (!verified.ok) {
      console.error(
        `[e2e] Port conflict: Port ${previewPort} on ${previewHost} is already occupied (${verified.reason}); refusing to reuse or terminate external service.`
      );
      return 1;
    }
    console.log(
      `[e2e] Reusing verified BolHisab preview server at ${previewUrl} (${verified.entryAssetPath}; not owned by runner).`
    );
  } else {
    // 3. Start preview server (owned by runner) and wait for readiness
    let serverStderr = "";
    serverProc = spawn(
      process.execPath,
      [viteBin, "preview", "--host", previewHost, "--port", String(previewPort), "--strictPort"],
      { cwd: frontendDir, stdio: ["ignore", "ignore", "pipe"] }
    );
    startedByRunner = true;
    serverProc.stderr?.on("data", (chunk) => {
      serverStderr = (serverStderr + chunk.toString()).slice(-4096);
    });
    await waitForServer(previewUrl, serverProc, () => serverStderr, 30000);
  }

  if (shuttingDown) {
    return signalExitCode ?? 1;
  }

  // 4. Execute Playwright tests
  const pw = await runChild(
    process.execPath,
    [pwBin, "test", ...process.argv.slice(2)],
    { cwd: frontendDir, stdio: "inherit" },
    (child) => {
      activeChild = child;
    }
  );
  if (shuttingDown) {
    return signalExitCode ?? 1;
  }
  if (pw.error) {
    console.error(`[e2e] Failed to start Playwright: ${pw.error.message}`);
    return 1;
  }
  return pw.code;
}

let exitCode;
try {
  exitCode = await main();
} catch (err) {
  console.error(`[e2e] ${err instanceof Error ? err.message : String(err)}`);
  exitCode = shuttingDown ? (signalExitCode ?? 1) : 1;
} finally {
  if (!shuttingDown) {
    await stopOwnedProcesses();
  }
}

process.exit(exitCode);
