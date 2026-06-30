"use strict";

(() => {
    const retrySeconds = Number.parseInt(document.body?.dataset.vncRetrySeconds || "", 10);
    if (!Number.isFinite(retrySeconds) || retrySeconds <= 0) return;

    window.setTimeout(() => {
        window.location.reload();
    }, retrySeconds * 1000);
})();