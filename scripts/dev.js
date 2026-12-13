const { spawn, spawnSync } = require("child_process");
const path = require("path");
const http = require("http");
const fs = require("fs");

console.log("\x1b[36m%s\x1b[0m", "===============================================================================");
console.log("\x1b[36m%s\x1b[0m", "  MediVerse Full-Stack Healthcare Platform Dev Server");
console.log("\x1b[36m%s\x1b[0m", "  - FastAPI Backend API:   http://127.0.0.1:8000 (Swagger: /docs)");
console.log("\x1b[36m%s\x1b[0m", "  - Next.js Web Frontend:  http://localhost:3000");
console.log("\x1b[36m%s\x1b[0m", "===============================================================================\n");

const isWin = process.platform === "win32";
const projectRoot = path.resolve(__dirname, "..");
const npxCmd = isWin ? "npx.cmd" : "npx";

// 1. Locate the exact Python installation containing FastAPI and Uvicorn
function findWorkingPython() {
  const candidates = [
    "C:\\Users\\saipa\\AppData\\Local\\Programs\\Python\\Python312\\python.exe",
    "python",
    "py -3.12",
    "py -3",
    "python3"
  ];

  for (const cmd of candidates) {
    try {
      if (cmd.includes("\\") && fs.existsSync(cmd)) {
        return cmd;
      }
      const parts = cmd.split(" ");
      const bin = parts[0];
      const args = parts.slice(1).concat(["-c", "import fastapi, uvicorn; print('OK')"]);
      const res = spawnSync(bin, args, { encoding: "utf-8", timeout: 3000, shell: isWin });
      if (res.status === 0 && res.stdout && res.stdout.includes("OK")) {
        return bin;
      }
    } catch (e) {
      // Continue to next candidate
    }
  }
  return isWin ? "python" : "python3";
}

function readExpectedCashfreeEnv() {
  try {
    const envPath = path.join(projectRoot, ".env");
    if (!fs.existsSync(envPath)) return { paymentMode: null, cashfreeEnv: null };
    const lines = fs.readFileSync(envPath, "utf-8").split(/\r?\n/);
    let paymentMode = null;
    let cashfreeEnv = null;
    for (const line of lines) {
      const trimmed = line.trim();
      if (!trimmed || trimmed.startsWith("#")) continue;
      const eqIdx = trimmed.indexOf("=");
      if (eqIdx <= 0) continue;
      const k = trimmed.slice(0, eqIdx).trim().toUpperCase();
      const v = trimmed.slice(eqIdx + 1).trim();
      if (k === "PAYMENT_MODE") paymentMode = v.toLowerCase();
      if ((k === "CASHFREE_ENV" || k === "CASHFREE_MODE") && v) {
        const up = v.toUpperCase();
        if (up === "TEST" || up === "SANDBOX") cashfreeEnv = "sandbox";
        else if (up === "PRODUCTION" || up === "PROD") cashfreeEnv = "production";
      }
    }
    return { paymentMode, cashfreeEnv };
  } catch (e) {
    return { paymentMode: null, cashfreeEnv: null };
  }
}

// 2. Health + route-parity + Cashfree environment probe helper for FastAPI
function checkFastApiHealth() {
  return new Promise((resolve) => {
    const req = http.get("http://127.0.0.1:8000/openapi.json", { timeout: 1500 }, (res) => {
      if (res.statusCode !== 200) {
        resolve(false);
        return;
      }
      let body = "";
      res.on("data", (chunk) => {
        body += chunk;
      });
      res.on("end", () => {
        let spec = null;
        try {
          spec = JSON.parse(body);
        } catch (e) {
          resolve(false);
          return;
        }
        const isHealviaSpec =
          spec &&
          spec.info &&
          spec.info.title === "Healthcare AI Medical Document Intelligence" &&
          spec.paths &&
          Boolean(spec.paths["/api/v1/auth/login"]);
        if (!isHealviaSpec) {
          console.log("\x1b[33m[Dev Runner] Existing :8000 server is not Healvia backend. Replacing with Healvia FastAPI...\x1b[0m");
          resolve(false);
          return;
        }
        const hasLocationRoutes =
          body.includes("/api/v1/location/geocode") &&
          body.includes("/api/v1/doctors/hospitals/nearby") &&
          body.includes("/api/v1/patient/location");
        if (!hasLocationRoutes) {
          console.log("\x1b[33m[Dev Runner] Existing :8000 FastAPI instance is outdated (missing location routes). Restarting...\x1b[0m");
          resolve(false);
          return;
        }
        const modeReq = http.get("http://127.0.0.1:8000/api/v1/payments/mode", { timeout: 1500 }, (mRes) => {
          let mBody = "";
          mRes.on("data", (chunk) => { mBody += chunk; });
          mRes.on("end", () => {
            try {
              const modeJson = JSON.parse(mBody);
              const expected = readExpectedCashfreeEnv();
              if (expected.cashfreeEnv && modeJson.cashfree_env && modeJson.cashfree_env !== expected.cashfreeEnv) {
                console.log(`\x1b[33m[Dev Runner] Existing :8000 FastAPI instance has stale CASHFREE_ENV='${modeJson.cashfree_env}' (expected '${expected.cashfreeEnv}' from .env). Restarting...\x1b[0m`);
                resolve(false);
                return;
              }
              if (expected.paymentMode && modeJson.payment_mode && modeJson.payment_mode !== expected.paymentMode) {
                console.log(`\x1b[33m[Dev Runner] Existing :8000 FastAPI instance has stale PAYMENT_MODE='${modeJson.payment_mode}' (expected '${expected.paymentMode}' from .env). Restarting...\x1b[0m`);
                resolve(false);
                return;
              }
              resolve(true);
            } catch (e) {
              resolve(false);
            }
          });
        });
        modeReq.on("error", () => resolve(false));
        modeReq.on("timeout", () => {
          modeReq.destroy();
          resolve(false);
        });
      });
    });
    req.on("error", () => resolve(false));
    req.on("timeout", () => {
      req.destroy();
      resolve(false);
    });
  });
}

// 3. Clear orphaned port processes if occupied (including orphaned multiprocessing children whose parent exited)
function cleanupPort(port, pythonBin = "python") {
  if (!isWin) return;
  try {
    const out = spawnSync("cmd.exe", ["/c", `netstat -ano | findstr :${port} | findstr LISTENING`], {
      encoding: "utf-8",
      timeout: 3000
    });
    if (out.stdout && out.stdout.trim()) {
      const lines = out.stdout.trim().split("\n");
      for (const line of lines) {
        const parts = line.trim().split(/\s+/);
        const pid = parts[parts.length - 1];
        if (pid && !isNaN(parseInt(pid, 10)) && parseInt(pid, 10) > 0) {
          console.log(`\x1b[33m[Dev Runner] Freeing unresponsive port ${port} occupied by PID ${pid}...\x1b[0m`);
          const killRes = spawnSync("taskkill", ["/F", "/T", "/PID", pid], { timeout: 3000 });
          if (killRes.status !== 0) {
            // If parent PID already died, Windows netstat still reports the dead parent PID while a
            // multiprocessing child holds the inherited socket. Terminate any child with ppid == pid.
            spawnSync(
              pythonBin,
              [
                "-c",
                `import psutil; [c.kill() for c in psutil.process_iter(['pid','ppid']) if c.info.get('ppid') == ${parseInt(pid, 10)}]`
              ],
              { timeout: 3000, shell: isWin }
            );
          }
        }
      }
    }
  } catch (e) {}
}

let backendProcess = null;
let frontendProcess = null;
let isShuttingDown = false;
let restartDebounceTimer = null;

async function start() {
  const pythonBin = findWorkingPython();
  console.log(`\x1b[32m[Dev Runner] Using Python interpreter:\x1b[0m ${pythonBin}`);

  // Clear orphaned Next.js port 3000
  cleanupPort(3000, pythonBin);

  // Prevent stale production/dev .next chunk collisions (e.g. Cannot find module './1682.js')
  const nextDir = path.join(projectRoot, ".next");
  if (fs.existsSync(nextDir)) {
    try {
      console.log("\x1b[33m[Dev Runner] Clearing stale .next cache before starting Next.js Dev Server...\x1b[0m");
      fs.rmSync(nextDir, { recursive: true, force: true });
    } catch (err) {
      console.warn("\x1b[33m[Dev Runner] Warning: could not fully remove .next directory:\x1b[0m", err?.message || err);
    }
  }

  // Check if FastAPI is already running and healthy
  const alreadyHealthy = await checkFastApiHealth();
  if (alreadyHealthy) {
    console.log("\x1b[32m[FastAPI :8000] Backend is already running and healthy at http://127.0.0.1:8000 (Swagger: /docs)\x1b[0m");
  } else {
    cleanupPort(8000, pythonBin);
    // Allow Windows kernel socket release
    await new Promise((r) => setTimeout(r, 600));

    function spawnBackend() {
      if (isShuttingDown) return;
      console.log("\x1b[36m[FastAPI :8000] Spawning FastAPI backend server on http://127.0.0.1:8000 (Swagger: /docs)...\x1b[0m");
      
      // Note: On Windows Python 3.12, uvicorn --reload crashes with [WinError 2] named pipe error.
      // We run uvicorn directly and handle reload cleanly via Node file-watcher.
      backendProcess = spawn(
        pythonBin,
        ["-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", "8000"],
        {
          cwd: projectRoot,
          env: { ...process.env, PYTHONPATH: projectRoot },
          shell: true,
          stdio: ["inherit", "pipe", "pipe"]
        }
      );

      backendProcess.stdout?.on("data", (data) => {
        process.stdout.write(`\x1b[32m[FastAPI :8000]\x1b[0m ${data}`);
      });

      backendProcess.stderr?.on("data", (data) => {
        process.stderr.write(`\x1b[33m[FastAPI :8000]\x1b[0m ${data}`);
      });

      backendProcess.on("exit", (code) => {
        if (!isShuttingDown) {
          console.log(`\x1b[33m[FastAPI :8000] Process exited with code ${code}. Restarting...\x1b[0m`);
          setTimeout(spawnBackend, 1000);
        }
      });
    }

    spawnBackend();

    // Node-level file watcher for Python backend hot reload (100% stable on Windows)
    try {
      const backendAppDir = path.join(projectRoot, "backend", "app");
      if (fs.existsSync(backendAppDir)) {
        fs.watch(backendAppDir, { recursive: true }, (eventType, filename) => {
          if (filename && filename.endsWith(".py") && !filename.includes("__pycache__")) {
            if (restartDebounceTimer) clearTimeout(restartDebounceTimer);
            restartDebounceTimer = setTimeout(() => {
              if (isShuttingDown || !backendProcess) return;
              console.log(`\x1b[36m[FastAPI :8000] Code change detected (${filename}). Restarting backend...\x1b[0m`);
              if (isWin && backendProcess.pid) {
                try {
                  spawnSync("taskkill", ["/F", "/T", "/PID", backendProcess.pid.toString()]);
                } catch (e) {}
              } else {
                backendProcess.kill("SIGTERM");
              }
            }, 600);
          }
        });
      }
      const envFilePath = path.join(projectRoot, ".env");
      if (fs.existsSync(envFilePath)) {
        fs.watch(envFilePath, () => {
          if (restartDebounceTimer) clearTimeout(restartDebounceTimer);
          restartDebounceTimer = setTimeout(() => {
            if (isShuttingDown || !backendProcess) return;
            console.log("\x1b[36m[FastAPI :8000] .env change detected. Restarting backend...\x1b[0m");
            if (isWin && backendProcess.pid) {
              try {
                spawnSync("taskkill", ["/F", "/T", "/PID", backendProcess.pid.toString()]);
              } catch (e) {}
            } else {
              backendProcess.kill("SIGTERM");
            }
          }, 600);
        });
      }
    } catch (e) {
      // Non-fatal if fs.watch fails
    }
  }

  // Launch Next.js frontend on localhost:3000
  function spawnFrontend() {
    if (isShuttingDown) return;
    console.log("\x1b[34m[Next.js :3000] Starting Next.js Dev Server on http://localhost:3000...\x1b[0m");
    frontendProcess = spawn(npxCmd, ["next", "dev", "-p", "3000"], {
      cwd: projectRoot,
      shell: true,
      stdio: ["ignore", "pipe", "pipe"]
    });

    frontendProcess.stdout?.on("data", (data) => {
      process.stdout.write(`\x1b[34m[Next.js :3000]\x1b[0m ${data}`);
    });

    frontendProcess.stderr?.on("data", (data) => {
      process.stderr.write(`\x1b[35m[Next.js :3000]\x1b[0m ${data}`);
    });

    frontendProcess.on("exit", (code) => {
      if (!isShuttingDown) {
        console.log(`\x1b[31m[Next.js :3000] Frontend exited with code ${code}. Restarting...\x1b[0m`);
        setTimeout(spawnFrontend, 1500);
      }
    });
  }

  spawnFrontend();
}

function cleanup() {
  isShuttingDown = true;
  console.log("\n[Dev Runner] Gracefully stopping dev processes...");
  if (isWin) {
    if (backendProcess && backendProcess.pid) {
      try {
        spawnSync("taskkill", ["/pid", backendProcess.pid.toString(), "/f", "/t"]);
      } catch (e) {}
    }
    if (frontendProcess && frontendProcess.pid) {
      try {
        spawnSync("taskkill", ["/pid", frontendProcess.pid.toString(), "/f", "/t"]);
      } catch (e) {}
    }
  } else {
    try {
      if (backendProcess) backendProcess.kill("SIGTERM");
      if (frontendProcess) frontendProcess.kill("SIGTERM");
    } catch (e) {}
  }
  process.exit();
}

process.on("SIGINT", cleanup);
process.on("SIGTERM", cleanup);

start();
