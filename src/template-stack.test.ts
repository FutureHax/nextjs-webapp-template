import { execSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const forbiddenDeps = [
  "@prisma/adapter-pg",
  "@prisma/client",
  "prisma",
  "prisma-field-encryption",
  "pg",
  "@types/pg",
  "semantic-release-helm3",
];

const forbiddenPaths = [
  "Dockerfile",
  ".dockerignore",
  "docker-bake.hcl",
  "prisma",
  "prisma.config.ts",
  "src/lib/db.ts",
  "chart",
  "flux",
  "scripts/publish-release.sh",
  "docs/DATABASE_SETUP.md",
  "docs/DEPLOYMENT.md",
  "docs/GCP_SETUP.md",
  "docs/KUBERNETES_SETUP.md",
  "docs/SECRET_MANAGEMENT.md",
];

describe("template stack", () => {
  it("does not depend on Prisma, Postgres, or Helm release tooling", () => {
    const pkg = JSON.parse(readFileSync("package.json", "utf8")) as {
      dependencies?: Record<string, string>;
      devDependencies?: Record<string, string>;
      scripts?: Record<string, string>;
    };
    const deps = { ...pkg.dependencies, ...pkg.devDependencies };
    for (const name of forbiddenDeps) {
      expect(deps[name], name).toBeUndefined();
    }
    for (const script of ["db:generate", "db:push", "db:migrate", "db:migrate:deploy", "db:seed", "db:studio"]) {
      expect(pkg.scripts?.[script], script).toBeUndefined();
    }
  });

  it("does not ship Prisma, Docker, or Helm files", () => {
    for (const path of forbiddenPaths) {
      expect(existsSync(path), path).toBe(false);
    }
  });
});

describe("template hygiene", () => {
  it("tracks the current major of both commons packages", () => {
    const { dependencies } = JSON.parse(readFileSync("package.json", "utf8"));
    expect(dependencies["@futurehax/nextjs-common"]).toMatch(/^\^4\./);
    expect(dependencies["@futurehax/nextjs-common-ui"]).toMatch(/^\^4\./);
  });

  it("runs the test suite in CI", () => {
    const ci = readFileSync(".github/workflows/ci.yml", "utf8");
    expect(ci).toContain("npm run test:run");
  });

  it("keeps the Playwright smoke test out of Vitest and in CI", () => {
    const { scripts } = JSON.parse(readFileSync("package.json", "utf8"));
    expect(scripts["test:e2e"]).toBe("playwright test");
    expect(existsSync("e2e/smoke.spec.ts")).toBe(true);
    expect(readFileSync("vitest.config.mjs", "utf8")).toContain('"e2e"');
    const ci = readFileSync(".github/workflows/ci.yml", "utf8");
    expect(ci).toContain("npx playwright install --with-deps chromium");
    expect(ci).toContain("npm run test:e2e");
  });

  it("keeps a single ESLint config and a single commitlint config", () => {
    expect(existsSync(".eslintrc.json")).toBe(false);
    expect(existsSync("commitlint.config.ts")).toBe(false);
    expect(existsSync("eslint.config.mjs")).toBe(true);
    expect(existsSync("commitlint.config.cjs")).toBe(true);
  });

  it("lets predev pass when there is no sibling nextjs-common checkout", () => {
    const { scripts } = JSON.parse(readFileSync("package.json", "utf8"));
    const emptyParent = mkdtempSync(join(tmpdir(), "predev-"));
    const appDir = join(emptyParent, "app");
    mkdirSync(appDir);
    expect(() => execSync(scripts.predev, { cwd: appDir, stdio: "pipe" })).not.toThrow();
  });
});
