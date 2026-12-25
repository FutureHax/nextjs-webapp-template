import { execFileSync } from "node:child_process";
import {
  copyFileSync,
  existsSync,
  lstatSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";

interface Inventory {
  isTemplate: boolean;
  placeholders: { appName: string; appTitle: string; githubOrg: string; domain: string };
  files: Record<keyof Inventory["placeholders"], string[]>;
}

const INVENTORY = "template-placeholders.json";
const LOCK = ".template-release-locked";
const inventory = JSON.parse(readFileSync(INVENTORY, "utf8")) as Inventory;
const stand = inventory.placeholders;
const NEW = { name: "tavern-ledger", title: "Tavern Ledger", org: "acme-games", domain: "ledger.example.com" };

/** Tracked and not-ignored regular files. Symlinks and the submodule are left out. */
function repoFiles(root = "."): string[] {
  return execFileSync("git", ["ls-files", "-co", "--exclude-standard", "-z"], { cwd: root, encoding: "utf8" })
    .split("\0")
    .filter((file) => file && !file.startsWith(".shared-tooling") && existsSync(join(root, file)))
    .filter((file) => lstatSync(join(root, file)).isFile());
}

function isBinary(file: string): boolean {
  return readFileSync(file).subarray(0, 8000).includes(0);
}

const copies: string[] = [];

function copyRepo(): string {
  const dir = mkdtempSync(join(tmpdir(), "next-bootstrap-"));
  copies.push(dir);
  for (const file of repoFiles()) {
    mkdirSync(dirname(join(dir, file)), { recursive: true });
    copyFileSync(file, join(dir, file));
  }
  execFileSync("git", ["init", "-q"], { cwd: dir });
  return dir;
}

function run(dir: string, args: string[]): string {
  return execFileSync("node", ["scripts/bootstrap.mjs", "--root", dir, ...args], { encoding: "utf8", stdio: "pipe" });
}

const allFlags = ["--name", NEW.name, "--title", NEW.title, "--org", NEW.org, "--domain", NEW.domain];
const read = (dir: string, file: string) => readFileSync(join(dir, file), "utf8");

afterEach(() => {
  for (const dir of copies.splice(0)) rmSync(dir, { recursive: true, force: true });
});

describe("template state", () => {
  it("has no moustache tokens left in any text file", () => {
    const hits = repoFiles().filter(
      (file) => !isBinary(file) && /\{\{[A-Z][A-Z_]*\}\}/.test(readFileSync(file, "utf8")),
    );
    expect(hits).toEqual([]);
  });

  it("keeps the release lock exactly as long as the repo is a template", () => {
    expect(existsSync(LOCK)).toBe(inventory.isTemplate);
  });

  it("uses the inventory values in every file that defines them", () => {
    const pkg = JSON.parse(readFileSync("package.json", "utf8"));
    expect(pkg.name).toBe(stand.appName);
    expect(pkg.displayName).toBe(stand.appTitle);
    expect(pkg.repository.url).toBe(`https://github.com/${stand.githubOrg}/${stand.appName}.git`);
    const lock = JSON.parse(readFileSync("package-lock.json", "utf8"));
    expect(lock.name).toBe(stand.appName);
    expect(lock.packages[""].name).toBe(stand.appName);
    const manifest = JSON.parse(readFileSync("public/manifest.json", "utf8"));
    expect(manifest.name).toBe(stand.appTitle);
    expect(manifest.short_name).toBe(stand.appName);
    const site = readFileSync("src/lib/site.ts", "utf8");
    expect(site).toContain(`APP_NAME = "${stand.appName}"`);
    expect(site).toContain(`APP_TITLE = "${stand.appTitle}"`);
    expect(site).toContain(`GITHUB_ORG = "${stand.githubOrg}"`);
    expect(site).toContain(`DOMAIN = "${stand.domain}"`);
    expect(readFileSync(".github/CODEOWNERS", "utf8")).toContain(`* @${stand.githubOrg}`);
    expect(readFileSync("LICENSE", "utf8")).toContain(`Copyright (c) 2024 ${stand.githubOrg}`);
  });

  it.skipIf(!inventory.isTemplate)("lists every file that holds the title", () => {
    const listed = new Set([...inventory.files.appTitle, INVENTORY]);
    const strays = repoFiles().filter(
      (file) => !listed.has(file) && !isBinary(file) && readFileSync(file, "utf8").includes(stand.appTitle),
    );
    expect(strays).toEqual([]);
  });

  it("releases only when the lock is gone, and always builds in CI", () => {
    const release = readFileSync(".github/workflows/release.yml", "utf8");
    expect(release).toContain(LOCK);
    expect(release).not.toContain("grep -rq '{{'");
    const ci = readFileSync(".github/workflows/ci.yml", "utf8");
    expect(ci).not.toContain("steps.guard");
    expect(ci).toContain("npm run build");
  });
});

describe.skipIf(!inventory.isTemplate)("npm run bootstrap", () => {
  it("is exposed as an npm script", () => {
    expect(JSON.parse(readFileSync("package.json", "utf8")).scripts.bootstrap).toBe("node scripts/bootstrap.mjs");
  });

  it("rewrites every placeholder and unlocks the release", () => {
    const dir = copyRepo();
    const icon = readFileSync(join(dir, "public/icons/icon-512x512.png"));
    run(dir, allFlags);

    const pkg = JSON.parse(read(dir, "package.json"));
    expect(pkg.name).toBe(NEW.name);
    expect(pkg.displayName).toBe(NEW.title);
    expect(pkg.description).toBe(`${NEW.title} - Next.js Web Application`);
    expect(pkg.repository.url).toBe(`https://github.com/${NEW.org}/${NEW.name}.git`);
    const lock = JSON.parse(read(dir, "package-lock.json"));
    expect(lock.name).toBe(NEW.name);
    expect(lock.packages[""].name).toBe(NEW.name);
    const manifest = JSON.parse(read(dir, "public/manifest.json"));
    expect(manifest.name).toBe(NEW.title);
    expect(manifest.short_name).toBe(NEW.name);
    const site = read(dir, "src/lib/site.ts");
    expect(site).toContain(`APP_NAME = "${NEW.name}"`);
    expect(site).toContain(`APP_TITLE = "${NEW.title}"`);
    expect(site).toContain(`GITHUB_ORG = "${NEW.org}"`);
    expect(site).toContain(`DOMAIN = "${NEW.domain}"`);
    expect(read(dir, ".github/CODEOWNERS")).toContain(`* @${NEW.org}`);
    expect(read(dir, "LICENSE")).toContain(`Copyright (c) 2024 ${NEW.org}`);
    expect(read(dir, ".devcontainer/devcontainer.json")).toContain(`"name": "${NEW.title} Dev Container"`);

    expect(JSON.parse(read(dir, INVENTORY))).toEqual({
      ...inventory,
      isTemplate: false,
      placeholders: { appName: NEW.name, appTitle: NEW.title, githubOrg: NEW.org, domain: NEW.domain },
    });
    expect(existsSync(join(dir, LOCK))).toBe(false);

    for (const file of new Set(Object.values(inventory.files).flat())) {
      const text = read(dir, file);
      expect(text.includes(stand.appName) || text.includes(stand.appTitle), file).toBe(false);
    }
    expect(readFileSync(join(dir, "public/icons/icon-512x512.png")).equals(icon)).toBe(true);
  });

  it("changes only the name fields of package-lock.json", () => {
    const dir = copyRepo();
    run(dir, allFlags);
    const expected = readFileSync("package-lock.json", "utf8").split(`"name": "${stand.appName}"`);
    expect(expected).toHaveLength(3);
    expect(read(dir, "package-lock.json")).toBe(expected.join(`"name": "${NEW.name}"`));
  });

  it("touches only the files the inventory lists", () => {
    const dir = copyRepo();
    run(dir, allFlags);
    const listed = new Set([...Object.values(inventory.files).flat(), INVENTORY, LOCK]);
    for (const file of repoFiles().filter((name) => !listed.has(name))) {
      expect(readFileSync(join(dir, file)).equals(readFileSync(file)), file).toBe(true);
    }
    expect(read(dir, "README.md")).toContain("https://github.com/FutureHax/nextjs-webapp-template");
    expect(read(dir, "package.json")).toContain('"@futurehax/nextjs-common"');
  });

  it("fails when a listed file no longer holds its placeholder", () => {
    const dir = copyRepo();
    writeFileSync(join(dir, "LICENSE"), "MIT License\n");
    expect(() => run(dir, allFlags)).toThrow(/LICENSE.*githubOrg/);
    expect(read(dir, "package.json")).toBe(readFileSync("package.json", "utf8"));
  });

  it("does not rewrite a new value that contains an old one", () => {
    const dir = copyRepo();
    const name = `${stand.appName}-two`;
    const title = `${stand.githubOrg} Dice`;
    run(dir, ["--name", name, "--title", title, "--org", "acme"]);
    const site = read(dir, "src/lib/site.ts");
    expect(site).toContain(`APP_NAME = "${name}"`);
    expect(site).toContain(`APP_TITLE = "${title}"`);
    expect(site).toContain('GITHUB_ORG = "acme"');
    expect(site).toContain(`DOMAIN = "${stand.domain}"`);
    expect(JSON.parse(read(dir, "package.json")).repository.url).toBe(`https://github.com/acme/${name}.git`);
  });

  it("refuses to run a second time", () => {
    const dir = copyRepo();
    run(dir, allFlags);
    const before = read(dir, "package.json");
    expect(() => run(dir, ["--name", "other-app", "--title", "Other", "--org", "acme"])).toThrow(
      /already bootstrapped/,
    );
    expect(read(dir, "package.json")).toBe(before);
  });

  it.each([
    [["--name", "Bad_Name", "--title", "Fine", "--org", "acme"], /--name/],
    [["--name", "fine-app", "--title", 'Quote " here', "--org", "acme"], /--title/],
    [["--name", "fine-app", "--title", "Fine", "--org", "-acme-"], /--org/],
    [["--name", "fine-app", "--title", "Fine", "--org", "acme", "--domain", "https://x.dev"], /--domain/],
    [["--title", "Fine", "--org", "acme"], /--name/],
    [["--name", "fine-app", "--title", "Fine", "--org", "acme", "--nope"], /Unknown argument/],
  ])("rejects %j without touching files", (args, message) => {
    const dir = copyRepo();
    expect(() => run(dir, args)).toThrow(message);
    expect(read(dir, "package.json")).toBe(readFileSync("package.json", "utf8"));
    expect(existsSync(join(dir, LOCK))).toBe(true);
  });

  it("lists files on --dry-run without writing", () => {
    const dir = copyRepo();
    const output = run(dir, [...allFlags, "--dry-run"]);
    expect(output).toMatch(/Would update \d+ files/);
    for (const file of ["package.json", "package-lock.json", "public/manifest.json", "src/lib/site.ts", "LICENSE"]) {
      expect(output).toContain(`  ${file}\n`);
    }
    expect(output).not.toContain("  README.md\n");
    expect(read(dir, "package.json")).toBe(readFileSync("package.json", "utf8"));
    expect(JSON.parse(read(dir, INVENTORY)).isTemplate).toBe(true);
    expect(existsSync(join(dir, LOCK))).toBe(true);
  });
});
