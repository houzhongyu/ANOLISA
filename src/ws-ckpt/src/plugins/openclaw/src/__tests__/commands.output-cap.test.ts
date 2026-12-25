/**
 * Real-subprocess coverage of the CLI output capacity.
 *
 * Unlike commands.test.ts, this file does NOT mock child_process: the
 * default 1 MiB execFile maxBuffer is a property of the real spawn path,
 * and only a real child emitting oversized stdout demonstrates it.
 */
import { describe, it, expect } from "vitest";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { CommandExecutor, runCrontab } from "../commands.js";
import { EnvironmentChecker } from "../environment-check.js";

// Just above execFile's 1 MiB default, far below the raised cap. The
// daemon's single response frame may be 16 MiB (MAX_FRAME_SIZE) and
// `ws-ckpt list` aggregates every page into one stdout stream.
const OVERSIZED_BYTES = 1024 * 1024 + 512 * 1024;

describe("CommandExecutor output capacity", () => {
  it("captures CLI output larger than execFile's 1 MiB default", async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "ws-ckpt-cli-cap-"));
    const bin = path.join(dir, "ws-ckpt");
    fs.writeFileSync(
      bin,
      "#!/bin/sh\nhead -c 1572864 /dev/zero | tr '\\0' 'x'\n",
      "utf-8",
    );
    fs.chmodSync(bin, 0o755);
    const previousPath = process.env.PATH;
    process.env.PATH = `${dir}${path.delimiter}${previousPath}`;
    try {
      const executor = new CommandExecutor(10_000);
      const result = await executor.list("/ws", "json");
      expect(result.exitCode).toBe(0);
      expect(result.stdout.length).toBe(OVERSIZED_BYTES);
    } finally {
      process.env.PATH = previousPath;
      fs.rmSync(dir, { recursive: true, force: true });
    }
  }, 30_000);

  it("EnvironmentChecker.check() succeeds when ws-ckpt status exceeds 1 MiB", async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "ws-ckpt-env-cap-"));
    const bin = path.join(dir, "ws-ckpt");
    fs.writeFileSync(
      bin,
      [
        "#!/bin/sh",
        'case "$1" in',
        "  --version) printf 'ws-ckpt 0.7.6\\n'; exit 0 ;;",
        "  status) head -c 1572864 /dev/zero | tr '\\0' 'x'; exit 0 ;;",
        "  *) exit 2 ;;",
        "esac",
        "",
      ].join("\n"),
      "utf-8",
    );
    fs.chmodSync(bin, 0o755);
    const previousPath = process.env.PATH;
    process.env.PATH = `${dir}${path.delimiter}${previousPath}`;
    try {
      const checker = new EnvironmentChecker();
      const result = await checker.check();
      expect(result).toEqual({
        passed: true,
        cliAvailable: true,
        daemonRunning: true,
        errors: [],
        warnings: [],
      });
    } finally {
      process.env.PATH = previousPath;
      fs.rmSync(dir, { recursive: true, force: true });
    }
  }, 30_000);

  it("runCrontab captures output larger than execFile's 1 MiB default", async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "ws-ckpt-cron-cap-"));
    const bin = path.join(dir, "crontab");
    fs.writeFileSync(
      bin,
      "#!/bin/sh\nhead -c 1572864 /dev/zero | tr '\\0' 'x'\n",
      "utf-8",
    );
    fs.chmodSync(bin, 0o755);
    const previousPath = process.env.PATH;
    process.env.PATH = `${dir}${path.delimiter}${previousPath}`;
    try {
      const listResult = await runCrontab(["-l"]);
      expect(listResult.exitCode).toBe(0);
      expect(listResult.stdout.length).toBe(OVERSIZED_BYTES);
      expect(listResult.stderr).toBe("");

      const writeResult = await runCrontab(["-"], { input: "0 * * * * true\n" });
      expect(writeResult.exitCode).toBe(0);
      expect(writeResult.stdout.length).toBe(OVERSIZED_BYTES);
      expect(writeResult.stderr).toBe("");
    } finally {
      process.env.PATH = previousPath;
      fs.rmSync(dir, { recursive: true, force: true });
    }
  }, 30_000);
});
