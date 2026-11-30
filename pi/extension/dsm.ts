/**
 * dsm (Debian Source Manager) — pi integration
 *
 * Registers:
 *  - tool `dsm`            : drive the dsm CLI (list / current / use / speedtest / add / remove / ping / restore)
 *  - command `/dsm`        : interactive mirror picker that switches the apt mirror
 *
 * The CLI lives at ~/.pi/agent/bin/dsm (Python). This extension only shells out
 * to it, so the tool and a plain terminal `dsm` invocation behave identically.
 */

import os from "node:os";
import path from "node:path";
import { defineTool, type ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "@earendil-works/pi-ai";

const DSM_PATH = path.join(os.homedir(), ".pi", "agent", "bin", "dsm");

type DsmArgs = {
  action:
    | "list"
    | "current"
    | "use"
    | "speedtest"
    | "add"
    | "remove"
    | "ping"
    | "restore";
  mirror?: string;
  archive?: string;
  security?: string;
  dryRun?: boolean;
  useFastest?: boolean;
  codename?: string;
  root?: string;
  json?: boolean;
};

function buildArgv(p: DsmArgs): string[] {
  const argv: string[] = [];
  if (p.root) argv.push("--root", p.root);
  if (p.codename) argv.push("--codename", p.codename);
  if (p.json) argv.push("--json");

  switch (p.action) {
    case "list":
    case "current":
      argv.push(p.action);
      break;
    case "use":
      if (!p.mirror) throw new Error("`use` requires a mirror name");
      argv.push("use", p.mirror);
      if (p.dryRun) argv.push("--dry-run");
      break;
    case "speedtest":
      argv.push("speedtest");
      if (p.useFastest) argv.push("--use-fastest");
      if (p.dryRun) argv.push("--dry-run");
      break;
    case "add":
      if (!p.mirror || !p.archive) throw new Error("`add` requires mirror and archive");
      argv.push("add", p.mirror, p.archive);
      if (p.security) argv.push(p.security);
      break;
    case "remove":
      if (!p.mirror) throw new Error("`remove` requires a mirror name");
      argv.push("remove", p.mirror);
      break;
    case "ping":
      if (!p.mirror) throw new Error("`ping` requires a mirror name");
      argv.push("ping", p.mirror);
      break;
    case "restore":
      argv.push("restore");
      if (p.dryRun) argv.push("--dry-run");
      break;
    default:
      throw new Error(`unknown action: ${String(p.action)}`);
  }
  return argv;
}

const paramsSchema = Type.Object({
  action: Type.Union(
    [
      Type.Literal("list"),
      Type.Literal("current"),
      Type.Literal("use"),
      Type.Literal("speedtest"),
      Type.Literal("add"),
      Type.Literal("remove"),
      Type.Literal("ping"),
      Type.Literal("restore"),
    ],
    { description: "dsm subcommand" },
  ),
  mirror: Type.Optional(
    Type.String({ description: "Mirror key (e.g. tuna, ustc, aliyun, official)" }),
  ),
  archive: Type.Optional(Type.String({ description: "Archive base URL for `add`" })),
  security: Type.Optional(Type.String({ description: "Security base URL for `add`" })),
  dryRun: Type.Optional(
    Type.Boolean({ description: "Preview changes without writing (use/speedtest/restore)" }),
  ),
  useFastest: Type.Optional(
    Type.Boolean({ description: "With speedtest: switch to the fastest reachable mirror" }),
  ),
  codename: Type.Optional(Type.String({ description: "Override Debian codename" })),
  root: Type.Optional(Type.String({ description: "Alternative Debian root (default /)" })),
  json: Type.Optional(Type.Boolean({ description: "Emit JSON where supported" })),
});

const dsmTool = defineTool({
  name: "dsm",
  label: "Debian Source Manager",
  description:
    "Manage Debian apt mirrors (nrm-style). List mirrors, show/switch the current one, " +
    "benchmark mirrors by latency and switch to the fastest, manage custom mirrors, " +
    "or restore the last backups. Writes need root; use dryRun to preview, and expect " +
    "an interactive sudo password prompt for real switches.",
  promptSnippet:
    "List, benchmark, and switch Debian apt mirrors; preview with dryRun before writing.",
  promptGuidelines: [
    "Use dsm to change Debian apt sources instead of hand-editing /etc/apt/sources.list.",
    "Call dsm with action \"use\" and dryRun: true first to preview a mirror switch.",
    "After a real dsm switch, remind the user to run `sudo apt update`.",
  ],
  parameters: paramsSchema,

  async execute(_toolCallId, params, signal) {
    const argv = buildArgv(params as DsmArgs);
    // pi.exec takes no shell, so an interactive sudo prompt still attaches to the user's tty.
    const result = await piExec(["python3", DSM_PATH, ...argv], signal);

    const text = [result.stdout, result.stderr].filter(Boolean).join("\n").trim();
    const failed = result.code !== 0;

    return {
      isError: failed || undefined,
      content: [
        {
          type: "text",
          text:
            text ||
            (failed ? `dsm exited with code ${result.code}` : "dsm completed with no output"),
        },
      ],
      details: {
        argv,
        code: result.code,
        stdout: result.stdout,
        stderr: result.stderr,
      },
    };
  },

  renderResult(result, _options, theme) {
    const code = (result.details as { code?: number } | undefined)?.code;
    const body = result.content
      .filter((c): c is { type: "text"; text: string } => c.type === "text")
      .map((c) => c.text)
      .join("\n");
    const head =
      code === undefined || code === 0
        ? theme.fg("success", "dsm")
        : theme.fg("error", `dsm (exit ${code})`);
    return `${head}\n${body}`;
  },
});

// pi.exec is captured from the extension closure inside registerTool; keep a
// module-level handle so execute() can call it.
let piExec: (
  argv: string[],
  signal?: AbortSignal,
) => Promise<{ stdout: string; stderr: string; code: number }> = async () => {
  throw new Error("dsm extension: pi.exec not initialised");
};

export default function (pi: ExtensionAPI) {
  piExec = async (argv, signal) => {
    const [cmd, ...rest] = argv;
    const r = await pi.exec(cmd, rest, { signal, timeout: 120_000 });
    return { stdout: r.stdout, stderr: r.stderr, code: r.code };
  };

  pi.registerTool(dsmTool);

  pi.registerCommand("dsm", {
    description: "Switch the Debian apt mirror (interactive)",
    handler: async (args, ctx) => {
      // Fetch mirror list as JSON.
      const list = await pi.exec("python3", [DSM_PATH, "--json", "list"], {
        timeout: 20_000,
      });
      if (list.code !== 0) {
        ctx.ui.notify(`dsm list failed: ${list.stderr || list.code}`, "error");
        return;
      }

      let parsed: {
        current: string | null;
        codename: string;
        mirrors: { key: string; name: string; archive: string; current: boolean }[];
      };
      try {
        parsed = JSON.parse(list.stdout);
      } catch {
        ctx.ui.notify("dsm returned unparsable JSON", "error");
        return;
      }

      const direct = (args || "").trim();
      if (direct) {
        await applyMirror(pi, ctx, direct, parsed.codename);
        return;
      }

      const labels = parsed.mirrors.map(
        (m) => `${m.current ? "● " : "  "}${m.key} — ${m.name}`,
      );
      const picked = await ctx.ui.select(
        `Pick a Debian mirror (codename ${parsed.codename})`,
        labels,
      );
      if (!picked) return;
      const key = picked.replace(/^[●\s]+/, "").split(" ")[0];
      await applyMirror(pi, ctx, key, parsed.codename);
    },
  });
}

async function applyMirror(
  pi: ExtensionAPI,
  ctx: {
    ui: {
      confirm: (title: string, body: string) => Promise<boolean>;
      notify: (msg: string, level: "info" | "warn" | "error") => void;
    };
  },
  key: string,
  codename: string,
) {
  const preview = await pi.exec("python3", [DSM_PATH, "use", key, "--dry-run"], {
    timeout: 20_000,
  });
  if (preview.code !== 0) {
    ctx.ui.notify(preview.stderr || `cannot preview ${key}`, "error");
    return;
  }

  const go = await ctx.ui.confirm(
    `Switch Debian (${codename}) to ${key}?`,
    `${preview.stdout}\n\nThis writes /etc/apt/sources.list (a backup is kept). ` +
      `A sudo password prompt may appear in your terminal.`,
  );
  if (!go) return;

  const applied = await pi.exec("python3", [DSM_PATH, "use", key], {
    timeout: 120_000,
  });
  if (applied.code !== 0) {
    ctx.ui.notify(
      `switch failed: ${(applied.stderr || "").trim() || applied.code}`,
      "error",
    );
    return;
  }
  ctx.ui.notify(`Switched to ${key}. Run \`sudo apt update\` to refresh.`, "info");
}
