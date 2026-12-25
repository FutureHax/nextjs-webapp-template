#!/usr/bin/env node
// Turns a fresh copy of the template into your app: swaps the stand-in values
// recorded in template-placeholders.json for yours, in the files that file
// lists, then marks the repo as bootstrapped and removes the release lock.
//
//   npm run bootstrap -- --name my-web-app --title "My Web App" --org FutureHax \
//     [--domain app.example.com] [--dry-run]

/* global console, process */

import { existsSync, lstatSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const INVENTORY = "template-placeholders.json";
const LOCK = ".template-release-locked";
const LOCKFILE = "package-lock.json";
const USAGE =
  'usage: npm run bootstrap -- --name <kebab-case-name> --title "<Display Title>" --org <github-org> [--domain <host[:port]>] [--dry-run]';

const FLAGS = { "--name": "appName", "--title": "appTitle", "--org": "githubOrg", "--domain": "domain" };
const FLAG_OF = Object.fromEntries(Object.entries(FLAGS).map(([flag, key]) => [key, flag]));
const OPTIONAL = new Set(["domain"]);

const VALIDATORS = {
  appName: (value) =>
    value.length <= 214 && /^[a-z][a-z0-9]*(-[a-z0-9]+)*$/.test(value) ? null : "must be kebab-case like my-web-app",
  // The title lands inside JSON and double-quoted TypeScript strings.
  appTitle: (value) =>
    /^[^\s"\\<>{}`$\p{Cc}](?:[^"\\<>{}`$\p{Cc}]{0,58}[^\s"\\<>{}`$\p{Cc}])?$/u.test(value)
      ? null
      : 'must be 1-60 characters with none of " \\ < > { } ` $',
  githubOrg: (value) =>
    /^[A-Za-z0-9](?:-?[A-Za-z0-9]){0,38}$/.test(value) ? null : "must be a GitHub org or user name like FutureHax",
  domain: (value) =>
    /^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*(:\d{1,5})?$/.test(value)
      ? null
      : "must be a host with an optional port and no scheme, like app.example.com",
};

function parseArgs(argv) {
  const options = { values: {}, dryRun: false, root: join(dirname(fileURLToPath(import.meta.url)), "..") };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "--dry-run") options.dryRun = true;
    else if (arg === "--root" || FLAGS[arg]) {
      const value = argv[++i];
      if (value === undefined) throw new Error(`${arg} needs a value`);
      if (arg === "--root") options.root = value;
      else options.values[FLAGS[arg]] = value;
    } else throw new Error(`Unknown argument ${arg}`);
  }
  return options;
}

function escapeRegExp(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** Replaces every `from` in one pass, so a new value that contains an old one is not rewritten again. */
function replaceAll(text, pairs) {
  const longestFirst = [...pairs].sort((a, b) => b[0].length - a[0].length);
  const pattern = new RegExp(longestFirst.map(([from]) => escapeRegExp(from)).join("|"), "g");
  const to = new Map(pairs);
  return text.replace(pattern, (match) => to.get(match));
}

function rewriteLockfile(text, from, to) {
  const lock = JSON.parse(text);
  if (lock.name === from) lock.name = to;
  if (lock.packages?.[""]?.name === from) lock.packages[""].name = to;
  return `${JSON.stringify(lock, null, 2)}\n`;
}

/** Edits the inventory as text so its formatting stays as committed. */
function rewriteInventory(text, current, next) {
  const entry = (key, value) => `${JSON.stringify(key)}: ${JSON.stringify(value)}`;
  const pairs = Object.keys(current).map((key) => [entry(key, current[key]), entry(key, next[key])]);
  return replaceAll(text, [['"isTemplate": true', '"isTemplate": false'], ...pairs]);
}

export function bootstrap({ root, values, dryRun = false, log = console.log }) {
  const inventoryPath = join(root, INVENTORY);
  const inventory = JSON.parse(readFileSync(inventoryPath, "utf8"));
  if (!inventory.isTemplate) {
    throw new Error(`This repo is already bootstrapped (${INVENTORY} has isTemplate: false). Edit the values by hand.`);
  }
  const current = inventory.placeholders;

  const errors = [];
  const next = {};
  for (const key of Object.keys(current)) {
    const value = values[key];
    if (value === undefined) {
      if (OPTIONAL.has(key)) next[key] = current[key];
      else errors.push(`missing ${FLAG_OF[key]}`);
      continue;
    }
    const problem = VALIDATORS[key](value);
    if (problem) errors.push(`${FLAG_OF[key]} "${value}" ${problem}`);
    next[key] = value;
  }

  // Which placeholders each listed file holds.
  const plan = new Map();
  for (const [key, files] of Object.entries(inventory.files)) {
    for (const file of files) {
      const path = join(root, file);
      if (!existsSync(path) || !lstatSync(path).isFile()) errors.push(`${file} is missing (listed for ${key})`);
      else if (!readFileSync(path, "utf8").includes(current[key]))
        errors.push(`${file} no longer holds ${key} "${current[key]}"`);
      else if (next[key] !== current[key]) plan.set(file, [...(plan.get(file) ?? []), [current[key], next[key]]]);
    }
  }
  if (errors.length) throw new Error(errors.join("\n"));

  const changed = [];
  for (const [file, pairs] of [...plan].sort(([a], [b]) => a.localeCompare(b))) {
    const path = join(root, file);
    const before = readFileSync(path, "utf8");
    const after = file === LOCKFILE ? rewriteLockfile(before, ...pairs[0]) : replaceAll(before, pairs);
    if (after === before) continue;
    changed.push(file);
    if (!dryRun) writeFileSync(path, after);
  }

  if (!dryRun) {
    writeFileSync(inventoryPath, rewriteInventory(readFileSync(inventoryPath, "utf8"), current, next));
    rmSync(join(root, LOCK), { force: true });
  }

  log(`${dryRun ? "Would update" : "Updated"} ${changed.length} files:`);
  for (const file of changed) log(`  ${file}`);
  log(dryRun ? `Would remove ${LOCK}` : `Removed ${LOCK}. Releases run from the next push to main.`);
  return changed;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  try {
    bootstrap(parseArgs(process.argv.slice(2)));
  } catch (error) {
    console.error(error instanceof Error ? error.message : error);
    console.error(`\n${USAGE}`);
    process.exit(1);
  }
}
