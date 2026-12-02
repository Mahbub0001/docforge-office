import { ChildProcess, execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import net, { AddressInfo } from "node:net";
import path from "node:path";
import { app, BrowserWindow, dialog, session, shell } from "electron";

const STARTUP_TIMEOUT_MS = 45_000;
const POLL_INTERVAL_MS = 250;

let mainWindow: BrowserWindow | null = null;
let apiProcess: ChildProcess | null = null;
let webProcess: ChildProcess | null = null;
let isShuttingDown = false;
const childLogs: string[] = [];

function recordLog(source: string, chunk: Buffer | string): void {
  const lines = chunk.toString("utf8").trim();
  if (!lines) return;
  for (const line of lines.split(/\r?\n/)) {
    childLogs.push(`[${source}] ${line}`);
    if (childLogs.length > 120) {
      childLogs.shift();
    }
  }
}

function getRepoRoot(): string {
  // Compiled output lives at apps/desktop/dist/main.js
  return path.resolve(__dirname, "..", "..", "..");
}

function bindEphemeralPort(): Promise<net.Server> {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => resolve(server));
  });
}

function closeServer(server: net.Server): Promise<void> {
  return new Promise((resolve) => {
    server.close(() => resolve());
  });
}

/**
 * Holds two ephemeral localhost sockets simultaneously before closing them
 * so the OS guarantees distinct ports for API and Web servers.
 */
async function allocateTwoFreePorts(): Promise<[number, number]> {
  const srvA = await bindEphemeralPort();
  const srvB = await bindEphemeralPort();
  try {
    const portA = (srvA.address() as AddressInfo).port;
    const portB = (srvB.address() as AddressInfo).port;
    return [portA, portB];
  } finally {
    await Promise.all([closeServer(srvA), closeServer(srvB)]);
  }
}

function findExistingFile(candidates: string[]): string | null {
  for (const candidate of candidates) {
    if (fs.existsSync(candidate) && fs.statSync(candidate).isFile()) {
      return candidate;
    }
  }
  return null;
}

function resolveApiExecutable(): string | null {
  const exeName = process.platform === "win32" ? "docforge-api.exe" : "docforge-api";
  const baseDir = app.isPackaged
    ? path.join(process.resourcesPath, "api")
    : path.join(getRepoRoot(), "apps", "desktop", "resources", "api");

  return findExistingFile([
    path.join(baseDir, exeName),
    path.join(baseDir, "docforge-api", exeName),
  ]);
}

function resolveStandaloneServer(): string | null {
  const repoRoot = getRepoRoot();
  const bases = app.isPackaged
    ? [path.join(process.resourcesPath, "web")]
    : [
        path.join(repoRoot, "apps", "desktop", "resources", "web"),
        path.join(repoRoot, "apps", "web", ".next", "standalone"),
      ];

  const candidates: string[] = [];
  for (const base of bases) {
    candidates.push(path.join(base, "server.js"));
    candidates.push(path.join(base, "apps", "web", "server.js"));
  }
  return findExistingFile(candidates);
}

function spawnBackend(apiPort: number): ChildProcess {
  const packagedBin = resolveApiExecutable();
  const env: NodeJS.ProcessEnv = {
    ...process.env,
    DOCFORGE_RUNTIME: "desktop",
    DOCFORGE_STORAGE_MODE: "local",
    DOCFORGE_API_PORT: String(apiPort),
    PORT: String(apiPort),
  };

  let child: ChildProcess;
  if (packagedBin) {
    child = spawn(
      packagedBin,
      ["--host", "127.0.0.1", "--port", String(apiPort)],
      {
        cwd: path.dirname(packagedBin),
        env,
        stdio: ["ignore", "pipe", "pipe"],
        windowsHide: true,
        detached: process.platform !== "win32",
      },
    );
  } else {
    if (app.isPackaged) {
      throw new Error("Packaged FastAPI backend binary (docforge-api) was not found in resources.");
    }
    const apiDir = path.join(getRepoRoot(), "apps", "api");
    child = spawn(
      "uv",
      [
        "run",
        "uvicorn",
        "app.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        String(apiPort),
      ],
      {
        cwd: apiDir,
        env,
        stdio: ["ignore", "pipe", "pipe"],
        windowsHide: true,
        detached: process.platform !== "win32",
      },
    );
  }

  child.stdout?.on("data", (d) => recordLog("api", d));
  child.stderr?.on("data", (d) => recordLog("api", d));
  return child;
}

function spawnFrontend(webPort: number, apiPort: number): ChildProcess {
  const serverScript = resolveStandaloneServer();
  const env: NodeJS.ProcessEnv = {
    ...process.env,
    PORT: String(webPort),
    HOSTNAME: "127.0.0.1",
    BACKEND_INTERNAL_URL: `http://127.0.0.1:${apiPort}`,
    DOCFORGE_RUNTIME: "desktop",
  };

  let child: ChildProcess;
  if (serverScript) {
    // Run standalone Next.js server with Electron's bundled Node runtime so no global node is needed.
    child = spawn(process.execPath, [serverScript], {
      cwd: path.dirname(serverScript),
      env: {
        ...env,
        ELECTRON_RUN_AS_NODE: "1",
        NODE_ENV: "production",
      },
      stdio: ["ignore", "pipe", "pipe"],
      windowsHide: true,
      detached: process.platform !== "win32",
    });
  } else {
    if (app.isPackaged) {
      throw new Error("Packaged Next.js standalone server.js was not found in resources.");
    }
    const webDir = path.join(getRepoRoot(), "apps", "web");
    const nextCli = path.join(webDir, "node_modules", "next", "dist", "bin", "next");
    if (!fs.existsSync(nextCli)) {
      throw new Error(
        "Next.js standalone server.js not found and apps/web/node_modules is missing. Run `npm install && npm run build` in apps/web.",
      );
    }
    child = spawn(
      process.execPath,
      [nextCli, "dev", "--port", String(webPort), "--hostname", "127.0.0.1"],
      {
        cwd: webDir,
        env: {
          ...env,
          ELECTRON_RUN_AS_NODE: "1",
        },
        stdio: ["ignore", "pipe", "pipe"],
        windowsHide: true,
        detached: process.platform !== "win32",
      },
    );
  }

  child.stdout?.on("data", (d) => recordLog("web", d));
  child.stderr?.on("data", (d) => recordLog("web", d));
  return child;
}

function probeHttp(url: string): Promise<number | null> {
  return new Promise((resolve) => {
    const req = http.get(url, { timeout: 1500 }, (res) => {
      res.resume();
      resolve(res.statusCode ?? null);
    });
    req.on("error", () => resolve(null));
    req.on("timeout", () => {
      req.destroy();
      resolve(null);
    });
  });
}

async function waitForServiceReady(
  url: string,
  child: ChildProcess,
  label: string,
  requireExact200: boolean,
): Promise<void> {
  const deadline = Date.now() + STARTUP_TIMEOUT_MS;

  while (Date.now() < deadline) {
    if (child.exitCode !== null) {
      const tail = childLogs.slice(-15).join("\n");
      throw new Error(`${label} exited early with code ${child.exitCode}.\n${tail}`);
    }

    const status = await probeHttp(url);
    if (status !== null && (requireExact200 ? status === 200 : status < 500)) {
      return;
    }

    await new Promise((r) => setTimeout(r, POLL_INTERVAL_MS));
  }

  const tail = childLogs.slice(-15).join("\n");
  throw new Error(`Timed out waiting for ${label} at ${url}.\n${tail}`);
}

function terminateChildTree(child: ChildProcess | null): void {
  if (!child || child.pid === undefined || child.exitCode !== null) {
    return;
  }

  const pid = child.pid;
  try {
    if (process.platform === "win32") {
      execFileSync("taskkill.exe", ["/PID", String(pid), "/T", "/F"], {
        stdio: "ignore",
        windowsHide: true,
      });
    } else {
      try {
        process.kill(-pid, "SIGTERM");
      } catch {
        child.kill("SIGTERM");
      }
    }
  } catch {
    try {
      child.kill("SIGKILL");
    } catch {
      // Child already exited
    }
  }
}

function cleanupChildren(): void {
  if (isShuttingDown) return;
  isShuttingDown = true;

  terminateChildTree(webProcess);
  terminateChildTree(apiProcess);
  webProcess = null;
  apiProcess = null;
}

function setupDownloadHandling(): void {
  session.defaultSession.on("will-download", (_event, item) => {
    const rawName = item.getFilename() || "docforge-output";
    const safeName = path.basename(rawName).replace(/[<>:"/\\|?*\x00-\x1f]/g, "_") || "download";
    const defaultTarget = path.join(app.getPath("downloads"), safeName);

    item.setSaveDialogOptions({
      title: "Save converted file",
      defaultPath: defaultTarget,
    });

    item.once("done", (_doneEvent, state) => {
      if (state === "interrupted") {
        recordLog("download", `Download interrupted for ${safeName}`);
      }
    });
  });
}

function createMainWindow(webUrl: string): BrowserWindow {
  const win = new BrowserWindow({
    width: 1360,
    height: 880,
    minWidth: 960,
    minHeight: 680,
    title: "DocForge Office",
    autoHideMenuBar: true,
    show: false,
    backgroundColor: "#F6F7F9",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  win.once("ready-to-show", () => {
    win.show();
  });

  const allowedOrigin = new URL(webUrl).origin;
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith("http://") || url.startsWith("https://")) {
      void shell.openExternal(url);
    }
    return { action: "deny" };
  });

  win.webContents.on("will-navigate", (event, targetUrl) => {
    try {
      const parsed = new URL(targetUrl);
      if (parsed.origin !== allowedOrigin && parsed.protocol !== "blob:") {
        event.preventDefault();
        if (parsed.protocol === "http:" || parsed.protocol === "https:") {
          void shell.openExternal(targetUrl);
        }
      }
    } catch {
      event.preventDefault();
    }
  });

  win.on("closed", () => {
    mainWindow = null;
  });

  void win.loadURL(webUrl);
  return win;
}

async function bootstrap(): Promise<void> {
  const [apiPort, webPort] = await allocateTwoFreePorts();
  const apiHealthUrl = `http://127.0.0.1:${apiPort}/api/engine/health`;
  const webUrl = `http://127.0.0.1:${webPort}`;

  setupDownloadHandling();

  apiProcess = spawnBackend(apiPort);
  webProcess = spawnFrontend(webPort, apiPort);

  await Promise.all([
    waitForServiceReady(apiHealthUrl, apiProcess, "FastAPI conversion engine", true),
    waitForServiceReady(webUrl, webProcess, "Next.js workbench server", false),
  ]);

  mainWindow = createMainWindow(webUrl);
}

const gotSingleInstanceLock = app.requestSingleInstanceLock();
if (!gotSingleInstanceLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.whenReady().then(async () => {
    try {
      await bootstrap();
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      dialog.showErrorBox("DocForge Office Startup Failed", message);
      cleanupChildren();
      app.quit();
    }
  });

  app.on("window-all-closed", () => {
    cleanupChildren();
    if (process.platform !== "darwin") {
      app.quit();
    }
  });

  app.on("before-quit", () => {
    cleanupChildren();
  });

  app.on("will-quit", () => {
    cleanupChildren();
  });

  process.on("SIGINT", () => {
    cleanupChildren();
    app.quit();
  });

  process.on("SIGTERM", () => {
    cleanupChildren();
    app.quit();
  });
}
