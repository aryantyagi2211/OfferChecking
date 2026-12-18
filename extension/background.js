const MENU_ID = "offercheck-check-selection";
const PENDING_TEXT_KEY = "offercheckPendingText";
const PENDING_REPORT_KEY = "offercheckPendingReport";
const OFFER_CHECK_ORIGIN = "https://offercheck-lfok.onrender.com";

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: MENU_ID,
      title: "Check Offer with OfferCheck",
      contexts: ["selection"]
    });
  });
});

chrome.contextMenus.onClicked.addListener((info) => {
  if (info.menuItemId !== MENU_ID) return;

  const selectedText = (info.selectionText || "").trim();
  if (!selectedText) return;

  chrome.storage.session.set({ [PENDING_TEXT_KEY]: selectedText });
});

chrome.runtime.onMessageExternal.addListener((message, sender, sendResponse) => {
  if (sender.origin !== OFFER_CHECK_ORIGIN) {
    sendResponse({ error: "Untrusted website origin." });
    return false;
  }

  if (message && message.type === "offercheck.getPendingReport") {
    chrome.storage.local.get(PENDING_REPORT_KEY)
      .then((stored) => sendResponse({ pendingReport: stored[PENDING_REPORT_KEY] || null }))
      .catch(() => sendResponse({ error: "Could not read the pending report." }));
    return true;
  }

  if (message && message.type === "offercheck.clearPendingReport") {
    chrome.storage.local.get(PENDING_REPORT_KEY)
      .then(async (stored) => {
        const pending = stored[PENDING_REPORT_KEY];
        if (pending && pending.id === message.reportId) {
          await chrome.storage.local.remove(PENDING_REPORT_KEY);
        }
        sendResponse({ cleared: true });
      })
      .catch(() => sendResponse({ error: "Could not clear the pending report." }));
    return true;
  }

  sendResponse({ error: "Unsupported OfferCheck message." });
  return false;
});
