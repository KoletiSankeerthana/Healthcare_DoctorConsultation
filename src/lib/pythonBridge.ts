import path from "path";
import fs from "fs";
import { spawnSync } from "child_process";
import { callDbBridge as dbBridgeCall } from "./dbBridge";

let cachedPythonPath: string | null = null;

export function getPythonBinary(): string {
  if (cachedPythonPath) return cachedPythonPath;

  const candidates = [
    "C:\\Users\\saipa\\AppData\\Local\\Programs\\Python\\Python312\\python.exe",
    "python",
    "py -3.12",
    "py -3",
    "python3"
  ];

  for (const candidate of candidates) {
    try {
      if (candidate.includes("\\") && fs.existsSync(candidate)) {
        cachedPythonPath = candidate;
        return candidate;
      }
      const parts = candidate.split(" ");
      const bin = parts[0];
      const args = parts.slice(1).concat(["-c", "import sqlalchemy, fastapi; print('OK')"]);
      const res = spawnSync(bin, args, { encoding: "utf-8", timeout: 2000, shell: process.platform === "win32" });
      if (res.status === 0 && res.stdout && res.stdout.includes("OK")) {
        cachedPythonPath = bin;
        return bin;
      }
    } catch (e) {}
  }

  cachedPythonPath = "python";
  return cachedPythonPath;
}

export const callDbBridge = dbBridgeCall;
