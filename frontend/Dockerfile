FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

FROM node:22-alpine AS builder
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
ARG NEXT_PUBLIC_SUPABASE_URL
ARG NEXT_PUBLIC_SUPABASE_ANON_KEY
ARG NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY
ARG NEXT_PUBLIC_API_URL
ARG NEXT_PUBLIC_STRIPE_PUBLISHABLE_KEY
ARG API_PROXY_URL
ENV NEXT_PUBLIC_SUPABASE_URL=$NEXT_PUBLIC_SUPABASE_URL \
    NEXT_PUBLIC_SUPABASE_ANON_KEY=$NEXT_PUBLIC_SUPABASE_ANON_KEY \
    NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=$NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY \
    NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL \
    NEXT_PUBLIC_STRIPE_PUBLISHABLE_KEY=$NEXT_PUBLIC_STRIPE_PUBLISHABLE_KEY \
    API_PROXY_URL=$API_PROXY_URL
COPY --from=deps /app/node_modules ./node_modules
ARG GIT_SHA=unknown
ARG BUILD_TIME=
ARG DEPLOYMENT_TARGET=hostinger-vps
ENV NEXT_PUBLIC_GIT_SHA=$GIT_SHA \
    NEXT_PUBLIC_BUILD_TIME=$BUILD_TIME \
    NEXT_PUBLIC_DEPLOYMENT_TARGET=$DEPLOYMENT_TARGET
COPY . .
# Host `.next` / leftover `pages`/`src` survive `git clean -fd` (they are gitignored)
# and Docker COPY will include them if `.dockerignore` is missing. Stale webpack
# cache previously compiled AppShell into `/` even when app/page.tsx was LandingPage.
RUN rm -rf .next pages src \
  && rm -f app/page.js app/page.jsx app/page.tsx
# `/` lives in app/(marketing)/page.tsx. Buyer routes live in app/(buyer)/app/
# so OverlayFS/Alpine cannot compile app/app/layout.tsx as the root layout
# (that sibling previously shipped AppOnboardingGuard without IntlProvider).
RUN test -f 'app/(marketing)/page.tsx' \
  && test -f 'app/(buyer)/app/page.tsx' \
  && test ! -e app/page.tsx \
  && test ! -e app/app \
  && grep -F 'from "@/components/landing/landing-page"' 'app/(marketing)/page.tsx' \
  && grep -F 'return <LandingPage />' 'app/(marketing)/page.tsx' \
  && grep -F 'data-muju-surface="landing"' components/landing/landing-page.tsx \
  && grep -F 'IntlProvider' app/layout.tsx \
  && ! grep -F 'AppOnboardingGuard' app/layout.tsx \
  && ! grep -F 'AppShell' 'app/(marketing)/page.tsx'
RUN npm run build
RUN node -e "const fs=require('fs'); const p='.next/server/app/(marketing)/page.js'; if (fs.existsSync('.next/server/app/page.js')) { console.log('unexpected sibling app/page.js'); process.exit(1);} const t=fs.readFileSync(p,'utf8'); const m=fs.readFileSync('.next/app-path-routes-manifest.json','utf8'); console.log('page.js', t.length, 'LandingPage', t.includes('LandingPage'), 'projectsTitle', t.includes('projectsTitle')); console.log(m); if (!t.includes('LandingPage') || !t.includes('data-muju-surface\":\"landing\"') || t.includes('data-muju-surface\":\"app\"')) { console.log(t.slice(0,1500)); process.exit(1); }"
RUN node -e "const fs=require('fs'); const path=require('path'); const dir='.next/static/chunks/app'; const files=fs.readdirSync(dir).filter((f)=>f.startsWith('layout-')&&f.endsWith('.js')); if (!files.length) { console.log('missing root layout client chunk'); process.exit(1);} const t=files.map((f)=>fs.readFileSync(path.join(dir,f),'utf8')).join('\\n'); console.log('root layout chunks', files.join(','), 'IntlProvider', t.includes('IntlProvider'), 'AppOnboardingGuard', t.includes('AppOnboardingGuard')); if (!t.includes('IntlProvider') || t.includes('AppOnboardingGuard')) { console.log(t.slice(0,500)); process.exit(1); }"

FROM node:22-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=3000
RUN addgroup --system --gid 1001 nodejs \
    && adduser --system --uid 1001 nextjs
COPY --from=builder --chown=nextjs:nodejs /app/public ./public
COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static
USER nextjs
EXPOSE 3000
CMD ["node", "server.js"]
