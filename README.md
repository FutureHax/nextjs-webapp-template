# Next.js Web Application Template

[![CI](https://github.com/FutureHax/nextjs-webapp-template/actions/workflows/ci.yml/badge.svg)](https://github.com/FutureHax/nextjs-webapp-template/actions/workflows/ci.yml) [![Release](https://github.com/FutureHax/nextjs-webapp-template/actions/workflows/release.yml/badge.svg)](https://github.com/FutureHax/nextjs-webapp-template/actions/workflows/release.yml) [![Doctor](https://github.com/FutureHax/nextjs-webapp-template/actions/workflows/doctor.yml/badge.svg)](https://github.com/FutureHax/nextjs-webapp-template/actions/workflows/doctor.yml) ![License: All Rights Reserved](https://img.shields.io/badge/license-All%20Rights%20Reserved-red)

UI scaffold for a FutureHax Next.js app: Chakra UI, TypeScript, and the shared commons packages. This template does not include a database, Prisma, Docker, Helm, or a cluster deploy path.

For new product apps that need Auth, Firestore, and Firebase App Hosting, use
[`nextjs-firebase-webapp-template`](https://github.com/FutureHax/nextjs-firebase-webapp-template).

Hello-world UI uses FutureHax commons from **GitHub Packages**:

- `@futurehax/nextjs-common` (env, CMS, links, SEO)
- `@futurehax/nextjs-common-ui` (landing sections, header, footer, login, Full access)

Set `NODE_AUTH_TOKEN` (PAT with `read:packages`, FutureHax SSO) for `npm ci`. See [CONSUMING.md](../nextjs-common/docs/CONSUMING.md).

**Local library verify (recommended):** run the monorepo starter so React stays single-instance:

```bash
cd ../nextjs-common && npm install && npm run dev:starter
# http://localhost:3010
```

Bump commons versions manually (`npm i @futurehax/nextjs-common@latest @futurehax/nextjs-common-ui@latest`). Prefer `apps/starter` when iterating on the libraries.

## Features

- **Next.js 15** with App Router
- **Chakra UI v3** for component library
- **@futurehax/nextjs-common** + **@futurehax/nextjs-common-ui** shared patterns
- **TypeScript** with strict mode
- **React 19** with latest features
- **Zod** for validation
- **Semantic Release** for GitHub versioning (no npm publish)
- **Devcontainer**, **ESLint + Prettier**, **Husky + commitlint**, and **Vitest**

## Quick Start

### 1. Use This Template

Click "Use this template" on GitHub or clone and rename:

```bash
git clone https://github.com/FutureHax/nextjs-webapp-template.git my-app
cd my-app
git submodule update --init --recursive
```

### 2. Bootstrap

The template builds as it is, with stand-in values recorded in `template-placeholders.json`. Swap them for yours:

```bash
npm run bootstrap -- --name my-web-app --title "My Web App" --org FutureHax
```

| Flag        | Description                                  | Example           |
| ----------- | -------------------------------------------- | ----------------- |
| `--name`    | Application name (kebab-case)                | `my-web-app`      |
| `--title`   | Display title                                | `My Web App`      |
| `--org`     | GitHub org/username                          | `FutureHax`       |
| `--domain`  | Production host, optional (`localhost:3000`) | `app.example.com` |
| `--dry-run` | List the files it would change, write none   |                   |

The script rewrites only the files listed in `template-placeholders.json`, sets `isTemplate` to `false`, and deletes `.template-release-locked`. It runs once. While `.template-release-locked` exists, the Release workflow skips the release.

### 3. Install and start

```bash
npm install
npm run dev
```

## Project Structure

```
├── .devcontainer/           # Dev container configuration
├── .github/
│   └── workflows/
│       └── ci.yml           # CI pipeline
├── src/
│   ├── app/                 # Next.js App Router
│   ├── components/
│   ├── lib/
│   ├── providers/
│   └── styles/
├── Taskfile.yml
└── package.json
```

## Available Scripts

```bash
npm run dev              # Start dev server
npm run build            # Build for production
npm run start            # Start production server
npm run lint             # Run linter
npm run type-check       # TypeScript checking
npm run test             # Run tests (watch)
npm run test:run         # Run tests once
npm run test:e2e         # Build, start, and run the Playwright smoke test (needs `npx playwright install chromium` once)
```

## Deploy

This template does not document a deploy path. It has no Dockerfile, Helm chart, Flux manifests, or Firebase App Hosting config. Add a deploy target in the app you create from it.

## License

MIT

## Local commons packages

`.npmrc` sets `install-links=true` so `file:` deps to `../nextjs-common` are **copied** (not symlinked). That keeps a single React tree for production builds. Re-run `npm install` after changing the commons packages.
