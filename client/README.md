# Photon website

The Next.js app people use: sign-in, the dashboard where sources are connected,
the live call page and the private whisper page.

```bash
npm install
cp .env.local.example .env.local   # LiveKit keys and the server's address
npm run dev                        # http://localhost:3000
```

| Folder | What is in it |
|---|---|
| `app/_landing` | Landing page |
| `app/login`, `app/auth` | Sign in with email or GitHub |
| `app/dashboard` | Workspaces, sources, repositories, members |
| `app/call` | Call setup and the call itself: video, captions, evidence, code, trace |
| `app/whisper` | Private answers for your team during someone else's meeting |
| `app/api/livekit-token` | Mints LiveKit tokens on the server, so the secret never reaches a browser |
| `lib/api.ts` | Every request to the Photon server, in one place |

Check a change with `npm run lint`, `npx tsc --noEmit` and `npm run build`.
Setup for the whole project is in the [main README](../README.md).
