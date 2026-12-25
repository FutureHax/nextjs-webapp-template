// Template stand-ins. `npm run bootstrap` rewrites these four values (see template-placeholders.json).
export const APP_NAME = "nextjs-webapp-template";
export const APP_TITLE = "Next.js Web App Template";
export const GITHUB_ORG = "FutureHax";
export const DOMAIN = "localhost:3000";

export const SITE_URL =
  process.env.NEXT_PUBLIC_SITE_URL ?? (DOMAIN.startsWith("localhost") ? `http://${DOMAIN}` : `https://${DOMAIN}`);
