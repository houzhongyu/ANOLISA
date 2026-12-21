import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";

vi.mock("child_process", () => {
  const sym = Symbol.for("nodejs.util.promisify.custom");
  const promisifiedFn = vi.fn();
  const fn = vi.fn();
  (fn as any)[sym] = promisifiedFn;
  return { execFile: fn };
});

vi.mock("../persist.js", () => ({
  loadPersistedConfig: vi.fn(),
  persistConfig: vi.fn(() => ""),
}));

import { execFile } from "child_process";
import { CommandExecutor } from "../commands.js";
import { BtrfsManager } from "../btrfs-manager.js";
import { handleConfig } from "../handlers.js";
import { persistConfig } from "../persist.js";
import { pluginState } from "../state.js";

const execMock = (execFile as any)[
  Symbol.for("nodejs.util.promisify.custom")
] as ReturnType<typeof vi.fn>;
const persistMock = persistConfig as ReturnType<typeof vi.fn>;

describe("empty, whitespace, and control-char workspace selectors", () => {
  const origConfig = pluginState.resolvedConfig;
  const origManager = pluginState.manager;
  const baseConfig = { workspace: "/ws", autoCheckpoint: false };

  beforeEach(() => {
    vi.clearAllMocks();
    execMock.mockResolvedValue({
      stdout: JSON.stringify({ workspaces: [{ path: "/registered/other" }] }),
      stderr: "",
    });
    pluginState.resolvedConfig = { ...baseConfig };
    pluginState.manager = origManager;
  });

  afterEach(() => {
    pluginState.resolvedConfig = origConfig;
    pluginState.manager = origManager;
  });

  it("CommandExecutor.status rejects empty/whitespace/control selectors instead of running daemon-wide status", async () => {
    const exec = new CommandExecutor();

    for (const bad of ["", "   ", "\t", "/ws\0evil", "/ws\nline"]) {
      const res = await exec.status(bad, "json");
      expect(res.exitCode).toBe(1);
      expect(res.stderr).toMatch(/workspace selector/);
    }
    expect(execMock).not.toHaveBeenCalled();

    // Omitting workspace (undefined) still queries daemon-wide status.
    const daemonWide = await exec.status(undefined, "json");
    expect(daemonWide.exitCode).toBe(0);
    expect(execMock).toHaveBeenCalledTimes(1);
    expect(execMock.mock.calls[0]![1]).toEqual(["status", "--format", "json"]);
  });

  it("CommandExecutor.resolveWorkspacePath never resolves empty or malformed selectors to an unrelated workspace", async () => {
    const exec = new CommandExecutor();

    for (const bad of ["", "   ", "/ws\0evil", "/ws\nline"]) {
      await expect(exec.resolveWorkspacePath(bad)).rejects.toThrow(/Cannot resolve workspace/);
    }
    expect(execMock).not.toHaveBeenCalled();
  });

  it("BtrfsManager.ensureWorkspace and initialize reject empty/whitespace/control selectors without binding", async () => {
    const mgr = new BtrfsManager(baseConfig);

    for (const bad of ["", "   ", "/ws\0evil", "/ws\nline"]) {
      expect(await mgr.ensureWorkspace(bad)).toBe(false);
      expect(mgr.getWorkspacePath()).toBeNull();
      expect(await mgr.initialize(bad)).toBe(false);
      expect(mgr.getWorkspacePath()).toBeNull();
    }
    expect(execMock).not.toHaveBeenCalled();
  });

  it("handleConfig rejects whitespace-only and NUL/control workspace values", async () => {
    const blank = await handleConfig("update", "workspace", "   ");
    expect(blank.isError).toBe(true);
    expect(blank.text).toContain("workspace requires");

    const nul = await handleConfig("update", "workspace", "/tmp/ws\0evil");
    expect(nul.isError).toBe(true);
    expect(nul.text).toContain("control characters");

    expect(persistMock).not.toHaveBeenCalled();
    expect(execMock).not.toHaveBeenCalled();
  });
});
