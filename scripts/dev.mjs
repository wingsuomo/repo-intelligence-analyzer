import { spawn, spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import path from "node:path";
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const env = {
  ...process.env,
  REPO_NODE: process.execPath,
  PYTHONUNBUFFERED: "1",
  NEXT_TELEMETRY_DISABLED: "1",
};
const compiler = spawnSync(
  process.execPath,
  [
    path.join(root, "node_modules/typescript/bin/tsc"),
    "-p",
    path.join(
      root,
      "vendor/understand-anything/packages/core/tsconfig.build.json",
    ),
  ],
  { cwd: root, env, stdio: "inherit" },
);
if (compiler.status !== 0) process.exit(compiler.status || 1);
const api = spawn(
  path.join(root, ".venv/bin/python"),
  [
    "-m",
    "uvicorn",
    "apps.api.main:app",
    "--host",
    "127.0.0.1",
    "--port",
    "8007",
    "--reload",
    "--reload-dir",
    "apps/api",
    "--reload-dir",
    "services",
  ],
  { cwd: root, env, stdio: "inherit" },
);
const web = spawn(
  process.execPath,
  [
    path.join(root, "node_modules/next/dist/bin/next"),
    "dev",
    "--hostname",
    "127.0.0.1",
    "--port",
    "3007",
  ],
  { cwd: path.join(root, "apps/web"), env, stdio: "inherit" },
);
let stopping = false;
function stop(code = 0) {
  if (stopping) return;
  stopping = true;
  api.kill("SIGTERM");
  web.kill("SIGTERM");
  setTimeout(() => process.exit(code), 500);
}
api.on("error", (e) => {
  console.error(e.message);
  stop(1);
});
web.on("error", (e) => {
  console.error(e.message);
  stop(1);
});
api.on("exit", (code) => stop(code || 0));
web.on("exit", (code) => stop(code || 0));
process.on("SIGINT", () => stop());
process.on("SIGTERM", () => stop());
