import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { expect, test } from "vitest";

const WEB = resolve(import.meta.dirname, "..");
const read = (path: string) => readFileSync(path, "utf8").replaceAll("\r\n", "\n");

test("the committed API types match the committed schema", { timeout: 60_000 }, () => {
  const folder = mkdtempSync(join(tmpdir(), "api-types-"));
  try {
    const output = join(folder, "schema.d.ts");
    const cli = join(WEB, "node_modules/openapi-typescript/bin/cli.js");
    execFileSync(process.execPath, [cli, "../openapi.json", "-o", output], {
      cwd: WEB,
      stdio: "pipe",
    });
    expect(read(join(WEB, "src/api/schema.d.ts"))).toBe(read(output));
  } finally {
    rmSync(folder, { recursive: true, force: true });
  }
});
