# OfferCheck Chrome Extension (v1)

The Manifest V3 extension checks pasted offer text or a PNG/JPEG/WebP screenshot with the live OfferCheck backend. Signed-in users can save reports from the popup; if signed out, the extension hands the pending report to the OfferCheck site and imports it after sign-in.

Verdicts display as **Verified**, **Ask to Confirm**, or **High Risk**. Stored verdict enum values remain unchanged for compatibility.

## Load unpacked

1. Open `chrome://extensions` and enable **Developer mode**.
2. Select **Load unpacked** and choose this repository's `extension/` folder.
3. Copy the extension ID shown on its card. The web handoff is currently configured for `mkpacickekcohnkpkjhdihneeaccifpj`; if Chrome shows a different ID, update `OFFER_CHECK_EXTENSION_ID` in `popup.js` and `frontend/app.js`, then reload the extension.
4. In Render, add `chrome-extension://mkpacickekcohnkpkjhdihneeaccifpj` to `CHROME_EXTENSION_ORIGINS` (comma-separated if other origins are already configured), then redeploy the backend.
5. After deploying the cookie change, sign out and back in once if you want popup saves to work directly with an existing session.
6. Click the extension icon to paste an offer, or select offer text on a page and right-click **Check Offer with OfferCheck**.

The live API is `https://offercheck-lfok.onrender.com/`. Extension requests need the exact extension origin allowed by backend CORS; until Render is configured and redeployed, Chrome may report a network/CORS error. With a configured extension origin, secure auth cookies use `SameSite=None` so credentialed extension requests can send them; the Google OAuth state cookie remains `SameSite=Lax`. The pending-report web handoff uses the extension's external messaging bridge and is limited to the OfferCheck Render origin. The extension sends only the text or optional image you submit. Analysis jobs are process-local on the backend, so a worker restart or cross-worker stream can make a job unavailable; retry the check if that happens.

## Verification checklist

- **Verified:** analyze a known company offer with corroborating sources; confirm the green **Verified** label and citation links.
- **Ask to Confirm / High Risk:** use an offer with unconfirmed claims, then a clearly suspicious offer; confirm the amber and red labels respectively, review signals, and copy the summary.
- **Not an offer:** analyze a newsletter or receipt; confirm the neutral/amber information card appears and Save is unavailable.
- **Save:** with an existing signed-in session, confirm **Saved to OfferCheck** and check History and Saved. Signed-out, confirm the web handoff imports the report after sign-in without adding a duplicate entry.

## Extension authentication v2 note

Keep the current Render cookie handoff for v1: it reuses the site's Google sign-in and report ownership, and avoids adding a separate token lifecycle to the extension. A v2 bearer option should only be introduced with a short-lived, explicitly revocable, user-scoped token flow; do not persist a long-lived access token in extension storage. The existing cookie path remains the recommended approach until a concrete extension-only requirement justifies token auth.
