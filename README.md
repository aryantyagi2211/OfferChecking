# OfferCheck

**Real-time job, internship & freelance offer verification powered by live You.com evidence.**

**Live App:** [https://offercheck-lfok.onrender.com/](https://offercheck-lfok.onrender.com/)

**Deployment status:** Render remains the active live deployment; Vercel and Firebase Hosting/Cloud Run configs are also maintained in this repository.
## The problem

Scams can borrow a real company’s name and look convincing. Candidates face impersonated recruiters, advance-fee traps, WhatsApp/Hinglish pitches, and spoofed email addresses.

## Pitch & Product Showcase

### Slides 1–4

| Slide 1 | Slide 2 |
| --- | --- |
| <img src="assets/OfferCheck%20%E2%80%94%20Real-Time%20Job%20Scam%20Verification_page-0001.jpg" alt="OfferCheck — Real-Time Job Scam Verification_page-0001.jpg" width="100%"><br>`OfferCheck — Real-Time Job Scam Verification_page-0001.jpg` | <img src="assets/OfferCheck%20%E2%80%94%20Real-Time%20Job%20Scam%20Verification_page-0002.jpg" alt="OfferCheck — Real-Time Job Scam Verification_page-0002.jpg" width="100%"><br>`OfferCheck — Real-Time Job Scam Verification_page-0002.jpg` |
| **Slide 3**<br><img src="assets/OfferCheck%20%E2%80%94%20Real-Time%20Job%20Scam%20Verification_page-0003.jpg" alt="OfferCheck — Real-Time Job Scam Verification_page-0003.jpg" width="100%"><br>`OfferCheck — Real-Time Job Scam Verification_page-0003.jpg` | **Slide 4**<br><img src="assets/OfferCheck%20%E2%80%94%20Real-Time%20Job%20Scam%20Verification_page-0004.jpg" alt="OfferCheck — Real-Time Job Scam Verification_page-0004.jpg" width="100%"><br>`OfferCheck — Real-Time Job Scam Verification_page-0004.jpg` |

<details>
<summary>Slides 5–9</summary>

| Slide 5 | Slide 6 |
| --- | --- |
| <img src="assets/OfferCheck%20%E2%80%94%20Real-Time%20Job%20Scam%20Verification_page-0005.jpg" alt="OfferCheck — Real-Time Job Scam Verification_page-0005.jpg" width="100%"><br>`OfferCheck — Real-Time Job Scam Verification_page-0005.jpg` | <img src="assets/OfferCheck%20%E2%80%94%20Real-Time%20Job%20Scam%20Verification_page-0006.jpg" alt="OfferCheck — Real-Time Job Scam Verification_page-0006.jpg" width="100%"><br>`OfferCheck — Real-Time Job Scam Verification_page-0006.jpg` |
| **Slide 7**<br><img src="assets/OfferCheck%20%E2%80%94%20Real-Time%20Job%20Scam%20Verification_page-0007.jpg" alt="OfferCheck — Real-Time Job Scam Verification_page-0007.jpg" width="100%"><br>`OfferCheck — Real-Time Job Scam Verification_page-0007.jpg` | **Slide 8**<br><img src="assets/OfferCheck%20%E2%80%94%20Real-Time%20Job%20Scam%20Verification_page-0008.jpg" alt="OfferCheck — Real-Time Job Scam Verification_page-0008.jpg" width="100%"><br>`OfferCheck — Real-Time Job Scam Verification_page-0008.jpg` |
| **Slide 9**<br><img src="assets/OfferCheck%20%E2%80%94%20Real-Time%20Job%20Scam%20Verification_page-0009.jpg" alt="OfferCheck — Real-Time Job Scam Verification_page-0009.jpg" width="100%"><br>`OfferCheck — Real-Time Job Scam Verification_page-0009.jpg` | |

</details>

## The solution

OfferCheck extracts offer claims, checks companies, recruiters, and domains against live You.com search results, and inspects available email headers for SPF, DKIM, and Reply-To signals. A deterministic rule engine—not the language model—decides the verdict. The UI reports **HIGH RISK**, **COULD NOT VERIFY**, or **NO RED FLAGS FOUND**. The last label is not a guarantee of safety; a company with no verifiable footprint is not marked safe.

## What makes it different

- **Zero-hallucination citation ledger:** links only to URLs returned by You.com; missing evidence stays unverified.
- **Rules plus extraction:** deterministic fee and domain-mismatch rules work alongside LLM extraction for Hinglish and WhatsApp-style offers, advance-fee patterns, and free-email versus official-domain mismatches.
- **Language support:** analyze offers and read reports in English or Hinglish.

## System architecture

```text
 Text / Preset / Share Screen / File / Gmail
                    |
                    v
     Offer + Email Header Extraction
                    |
          +---------+----------+
          |                    |
          v                    v
 Deterministic Risk Rules   You.com Search
          |                 (live sources)
          +---------+----------+
                    v
       Evidence & Verdict Ledger
                    |
          Report wording + SSE
                    |
                    v
        Responsive Light-theme UI
```

## Features and guardrails

- **Text and presets:** paste an offer or use a fictional demo offer to see the analysis flow.
- **Share screen and files:** share a tab, window, or screen; paste/drop an image; or upload PDF/`.eml`. Vision and file extraction focus on job, internship, and freelance offer content, rejecting unrelated material.
- **Gmail:** read-only OAuth picker returns up to the 10 most recent matching offer emails. Imported text is cleaned and formatted; SPF, DKIM, and Reply-To checks use the fetched original headers.
- **Providers and progress:** Gemini Vision extracts image text. Configured Groq and Gemini text providers provide fallback for temporary errors such as rate limits/timeouts; SSE streams analysis progress.
- **Responsive UI:** a polished light theme presents the verdict, claim ledger, sources, and next-step actions on desktop and mobile.
- The LLM extracts claims and helps write explanations; it never chooses the verdict. Unsupported claims stay unverified, and zero-footprint companies are never marked safe.
- Gmail OAuth credentials are encrypted and integrity-protected in an HttpOnly cookie (Secure on HTTPS); a stable `SESSION_SECRET` is required across serverless cold starts. Access tokens refresh from the stored refresh token.
- **Profile fit:** add multiple target roles, skills, locations, and work mode to see a transparent relevance score and match/gap breakdown alongside the legitimacy verdict.
- **Report vault:** browse history, save/unsave, reopen, or delete full reports, including citations and available Gmail metadata.
- Profile and report history use Postgres/Supabase or Upstash Redis when configured. Without remote storage they use local JSON in development and browser localStorage in the frontend; browser-only data does not sync across devices and can be cleared with browser data.
- OfferCheck is an evidence aid, not legal or financial advice. Verify important claims using contact details from the employer’s official website.

## Try the app

1. Start OfferCheck using the setup below and open [http://127.0.0.1:8000](http://127.0.0.1:8000).
2. Try a built-in preset, or paste a job, internship, or freelance offer and select **Check this offer**.
3. Use **Share screen** to select a tab, window, or screen; alternatively paste/drop an image or upload a PDF. Unrelated page text is not added as an offer.
4. Upload an `.eml` file to inspect its cleaned offer text and sender-authentication headers.
5. To try Gmail, configure Google OAuth below, select **Connect Gmail**, approve read-only access, and choose one of up to 10 recent matching messages.

The included demo offers are fictional impersonation scenarios, not claims about the named companies. Cached demo evidence may be older than live results and is labeled. **NO RED FLAGS FOUND** does not establish that an offer is genuine.

## Developer setup

**Prerequisites:** Python 3.10+, Node.js for the JavaScript syntax check, and provider credentials for live search/model calls.

```powershell
git clone https://github.com/aryantyagi2211/OfferChecking.git
Set-Location OfferChecking
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Add credentials to the local `.env` file; never commit it. **Only `YOU_API_KEY` is required for live search.** Gemini text/image features and Gmail are optional and need their corresponding credentials.

| `.env` variable | Purpose |
| --- | --- |
| `YOU_API_KEY` | You.com Search API key for live evidence and citations. |
| `GEMINI_API_KEY` | Shared Gemini key fallback for vision and analysis. |
| `VISION_API_KEY` | Preferred Gemini Vision key. |
| `GEMINI_VISION_API_KEY` | Alternate Gemini Vision key name. |
| `ANALYZE_API_KEY` | Preferred Gemini text-analysis key. |
| `GEMINI_ANALYZE_API_KEY` | Alternate Gemini analysis key name. |
| `EXTRACT_MODEL` | Gemini extraction model; sample default is `gemini-2.5-flash-lite`. |
| `ANALYZE_MODEL` | Gemini analysis model; sample default is `gemini-2.5-flash`. |
| `GROQ_API_KEY` | Optional Groq text-generation provider key. |
| `GROQ_MODEL` | Groq model; sample default is `openai/gpt-oss-20b`. |
| `SESSION_SECRET` | Stable secret for encrypted Gmail cookies, OAuth state, and browser identity. Set explicitly on Vercel; generated locally if empty. |
| `GOOGLE_CLIENT_ID` | Optional Google OAuth client ID for Gmail. |
| `GOOGLE_CLIENT_SECRET` | Optional Google OAuth client secret for Gmail. |
| `GOOGLE_REDIRECT_URI` | OAuth callback URI; default is `http://127.0.0.1:8000/auth/google/callback`. |
| `DATABASE_URL` | Optional Postgres connection string for server-side profile/report persistence. |
| `SUPABASE_DB_URL` | Optional Supabase Postgres connection string (used if `DATABASE_URL` is unset). |
| `UPSTASH_REDIS_REST_URL` | Optional Upstash Redis REST endpoint for server-side persistence. |
| `UPSTASH_REDIS_REST_TOKEN` | Upstash Redis REST bearer token. |

For Gmail, enable the Gmail API in Google Cloud, configure the OAuth consent screen, and add your account as a test user. Create a Web application OAuth client and register the redirect URI above. The app requests only `gmail.readonly`.
Google OAuth credentials can also be supplied as a `client_secret.json` in `backend/`, the repository root, or `/etc/secrets/`.
On Vercel, configure a stable random `SESSION_SECRET` in project environment variables; do not rely on an auto-generated cold-start secret. Without database credentials, profiles and reports persist in the current browser only.
Public `/analyze` requests are limited to 20,000 offer-text characters and 12 MB per request, with five requests per client address per 10 minutes and at most 16 pending jobs (15-minute TTL). The in-memory rate limit is per worker, so production deployments with multiple workers/serverless instances should also enable platform-level rate limiting.

Run the app from the repository root:

```powershell
python -m uvicorn app:app --app-dir backend --reload
```

For Render, use `pip install -r requirements.txt` as the build command and:

```text
uvicorn backend.app:app --host 0.0.0.0 --port $PORT --workers 1
```

### Firebase Hosting + Google Cloud Run

Firebase Hosting serves `frontend/`; its rewrites send `/api/**`, `/analyze`, `/stream/**`, and `/auth/**` to the `offercheck-api` Cloud Run service in `asia-south1`. The root `Dockerfile` packages the FastAPI app and its static assets for Cloud Run. This deployment is separate from the existing Vercel deployment at `https://offerchecks.vercel.app/`; keep each platform's environment variables configured independently.

1. The default Firebase project is `offercheck-3e689`; run `firebase use --add` if deploying to a different project.
2. Deploy the Cloud Run service from the repository root with the included Dockerfile, service name `offercheck-api`, region `asia-south1`, and one worker. Set a stable `SESSION_SECRET` and provider/OAuth/database settings in Cloud Run environment variables or Secret Manager. Do not copy `.env` or `client_secret.json` into the image.
3. Run `firebase deploy --only hosting` from the repository root. Firebase Hosting's Cloud Run rewrites require Cloud Run ingress to allow requests from Hosting; the service is publicly invokable, so keep app-level protections and secrets configured.
4. For Google sign-in/Gmail OAuth, add the deployed Hosting domain as an authorized JavaScript origin and set `GOOGLE_REDIRECT_URI` to `https://YOUR_FIREBASE_PROJECT_ID.web.app/auth/google/callback` (or your custom domain's matching callback). Register that exact URI in the Google OAuth client. The callback and browser APIs share the Hosting origin, so keep the session cookie host-only; do not set a broad cookie domain. A stable `SESSION_SECRET` is required across Cloud Run instances/revisions.

Cloud Run's in-memory analysis jobs are intended for a single instance/worker; a restart can interrupt an active check. Firebase Hosting rewrites also have a 60-second request timeout, so verify the SSE analysis stream stays within that limit. See [Firebase Hosting with Cloud Run](https://firebase.google.com/docs/hosting/cloud-run) for billing, region, ingress, and timeout requirements.

### API overview

| Endpoint | Purpose |
| --- | --- |
| `POST /analyze` | Submit offer text, an image/PDF/`.eml`, or a selected Gmail message. |
| `GET /stream/{job_id}` | Receive live analysis steps and the final report via SSE. |
| `GET /auth/google/start` | Begin Gmail OAuth. |
| `GET /auth/google/callback` | Complete the OAuth flow. |
| `GET /api/gmail/status` | Check whether Gmail is configured and connected. |
| `GET /api/gmail/messages` | List recent job-related messages. |
| `POST /api/gmail/disconnect` | Disconnect the local Gmail session. |
| `GET /api/profile`, `PUT /api/profile` | Read or update the browser profile used for offer relevance scoring. |
| `GET /api/reports`, `GET /api/reports/{id}` | List report history or fetch a full report. |
| `PUT /api/reports/{id}`, `POST /api/reports/{id}/save`, `DELETE /api/reports/{id}` | Store, save/unsave, or delete a report. `DELETE /api/reports` clears all history. |

### Tests

From the repository root:

```powershell
python backend\test_fixtures.py
python backend\test_gmail_oauth.py
python backend\test_profile_reports.py
node --check frontend\app.js
```

## Stack

FastAPI · Server-Sent Events · You.com Search API · Gemini Vision · Groq/Gemini text generation · vanilla HTML, CSS, and JavaScript.
