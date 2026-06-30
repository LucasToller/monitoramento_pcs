const WALLBOARD_TAB_STORAGE_KEY = "monitoramento.wallboard.tab-id";

function createWallboardIdentifier() {
    if (window.crypto && typeof window.crypto.randomUUID === "function") {
        return window.crypto.randomUUID().replaceAll("-", "_");
    }
    const random = Math.random().toString(36).slice(2);
    return `wb_${Date.now().toString(36)}_${random}_${random}`;
}

function getStoredWallboardTabId() {
    try {
        const stored = window.sessionStorage.getItem(WALLBOARD_TAB_STORAGE_KEY);
        if (stored) return stored;
        const created = createWallboardIdentifier();
        window.sessionStorage.setItem(WALLBOARD_TAB_STORAGE_KEY, created);
        return created;
    } catch (_error) {
        return createWallboardIdentifier();
    }
}

function replaceStoredWallboardTabId() {
    const created = createWallboardIdentifier();
    try {
        window.sessionStorage.setItem(WALLBOARD_TAB_STORAGE_KEY, created);
    } catch (_error) {
        // O identificador ainda funciona durante a página atual.
    }
    return created;
}

let wallboardTabId = getStoredWallboardTabId();
const wallboardPageId = createWallboardIdentifier();
let wallboardSessionRegistered = false;
let wallboardSessionClosing = false;
let wallboardSessionHeartbeatTimer = null;
let wallboardSessionRecoveryTimer = null;
let wallboardLiveModeAllowed = true;
let wallboardLiveTabLimit = 0;
let wallboardPaused = false;
let wallboardPauseReason = "";
let wallboardHiddenPauseTimer = null;
let wallboardStatusAbortController = null;
let wallboardStatusRequestPromise = null;
let wallboardStatusRefreshTimer = null;
let wallboardStatusCountdownTimer = null;
let wallboardStatusNextRefreshAt = 0;
let wallboardStatusEtag = "";
let duplicateChannel = null;
let duplicateHeartbeatTimer = null;
let duplicateNoticeDismissed = false;
const duplicateTabs = new Map();
const WALLBOARD_DUPLICATE_CHANNEL = "monitoramento.wallboard.live-tabs.v1";

function updateClock() {
    const el = document.getElementById("clock");
    if (!el) return;
    el.textContent = new Date().toLocaleString("pt-BR");
}

function setupWallboardFilters() {
    const form = document.getElementById("wallboardFilters");
    if (!form) return;

    const sectorFilter = document.getElementById("wallboardSectorFilter");
    const sectorSearch = document.getElementById("wallboardSectorSearch");
    const sectorCount = document.getElementById("wallboardSectorCount");
    const sectorSummary = sectorFilter?.querySelector(".wallboard-sector-summary-text");
    const sectorCheckboxes = Array.from(form.querySelectorAll('input[name="setor"][type="checkbox"]'));

    const selectedSectorNames = () => sectorCheckboxes
        .filter(input => input.checked)
        .map(input => input.value);

    const updateSectorLabel = () => {
        const selected = selectedSectorNames();
        if (sectorCount) sectorCount.textContent = `${selected.length} selecionado(s)`;
        if (!sectorSummary) return;

        if (selected.length === 0) {
            sectorSummary.textContent = "Todos os setores";
        } else if (selected.length === 1) {
            sectorSummary.textContent = selected[0];
        } else if (selected.length === 2) {
            sectorSummary.textContent = selected.join(" + ");
        } else {
            sectorSummary.textContent = `${selected.length} setores selecionados`;
        }
    };

    const submitFilters = () => {
        closeWallboardSession("alteração de filtros");
        unloadAllVncCards();
        form.submit();
    };

    form.querySelectorAll("select").forEach(select => {
        select.addEventListener("change", submitFilters);
    });

    sectorCheckboxes.forEach(input => {
        input.addEventListener("change", updateSectorLabel);
    });

    sectorSearch?.addEventListener("input", () => {
        const term = sectorSearch.value || "";
        form.querySelectorAll(".wallboard-sector-option").forEach(option => {
            const name = option.dataset.sectorName || "";
            option.hidden = !(window.matchesSearchText
                ? window.matchesSearchText(name, term)
                : !term || name.toLocaleLowerCase("pt-BR").includes(term.trim().toLocaleLowerCase("pt-BR")));
        });
    });

    sectorFilter?.querySelector("[data-sector-select-all]")?.addEventListener("click", () => {
        sectorCheckboxes.forEach(input => { input.checked = true; });
        updateSectorLabel();
    });

    sectorFilter?.querySelector("[data-sector-clear]")?.addEventListener("click", () => {
        sectorCheckboxes.forEach(input => { input.checked = false; });
        updateSectorLabel();
        submitFilters();
    });

    sectorFilter?.querySelector("[data-sector-apply]")?.addEventListener("click", submitFilters);

    document.addEventListener("click", event => {
        if (sectorFilter?.open && !sectorFilter.contains(event.target)) {
            sectorFilter.open = false;
        }
    });

    document.addEventListener("keydown", event => {
        if (event.key === "Escape" && sectorFilter?.open) {
            sectorFilter.open = false;
            sectorFilter.querySelector("summary")?.focus();
        }
    });

    updateSectorLabel();
}


function placeholderHtmlFromData(data) {
    return `
        <div class="wall-placeholder ${data.severity || "unknown"}">
            <h2>${data.nome || "-"}</h2>
            <p>${data.statusLabel || "Sem status"}</p>
            <small>${data.categoria || "Produção"} | ${data.localLabel || "Local"}: ${data.celula || "-"} | Host: ${data.host || "-"} | SO: ${data.so || "-"} | Porta UltraVNC: ${data.portaVnc || "5900"}</small>
        </div>
    `;
}

function liveCapacityPlaceholderHtml(card) {
    const data = cardData(card);
    const limitText = wallboardLiveTabLimit > 0
        ? ` Limite atual: ${wallboardLiveTabLimit} aba(s) ao vivo por usuário.`
        : "";
    return `
        <div class="wall-placeholder warning">
            <h2>${data.nome || "-"}</h2>
            <p>Modo ao vivo ativo em outras abas deste usuário.</p>
            <small>O status continua sendo atualizado. Feche outra aba ao vivo ou altere-a para o modo compacto.${limitText}</small>
        </div>
    `;
}

function applyWallboardLiveCapacity(allowed, reason = "", limit = 0) {
    const previous = wallboardLiveModeAllowed;
    wallboardLiveModeAllowed = allowed !== false;
    wallboardLiveTabLimit = Number.parseInt(limit || "0", 10) || 0;

    if (!wallboardLiveModeAllowed && reason === "live_tab_limit") {
        unloadAllVncCards();
        document.querySelectorAll('.wall-card[data-vnc-ready="1"]').forEach(card => {
            const content = card.querySelector(".wall-content");
            if (content) content.innerHTML = liveCapacityPlaceholderHtml(card);
        });
        return;
    }

    if (wallboardLiveModeAllowed && !previous && !wallboardPaused && getWallboardMode() === "vnc") {
        refreshWallboardStatus();
        scheduleVncLoading(150);
    }
}

function cardData(card) {
    return {
        nome: card.dataset.nome || "-",
        statusLabel: card.dataset.statusLabel || "Sem status",
        severity: card.dataset.severity || "unknown",
        categoria: card.dataset.categoria || "Produção",
        localLabel: card.dataset.localLabel || "Local",
        celula: card.dataset.celula || "-",
        host: card.dataset.host || "-",
        so: card.dataset.so || "-",
        portaVnc: card.dataset.portaVnc || "5900",
    };
}

function placeholderHtml(pc) {
    return placeholderHtmlFromData({
        nome: pc.nome,
        statusLabel: pc.status_label || "Sem status",
        severity: pc.severity || "unknown",
        categoria: pc.categoria || "Produção",
        localLabel: pc.local_label || "Local",
        celula: pc.celula || "-",
        host: pc.host || "-",
        so: pc.sistema_operacional || "-",
        portaVnc: pc.porta_vnc || "5900",
    });
}

function iframeHtml(pcId) {
    const params = new URLSearchParams({
        wallboard_tab_id: wallboardTabId,
        wallboard_page_id: wallboardPageId,
    });
    return `<iframe src="/vnc_embed/${pcId}?${params.toString()}" loading="eager" title="Tela ao vivo do computador"></iframe>`;
}

function getGrid() {
    return document.getElementById("wallboardGrid");
}

function getWallboardMode() {
    return getGrid()?.dataset.mode || "compacto";
}

function getWallboardSessionHeartbeatSeconds() {
    const value = Number.parseInt(getGrid()?.dataset.sessionHeartbeat || "20", 10);
    return Number.isFinite(value) && value >= 10 ? value : 20;
}

function getWallboardHiddenPauseSeconds() {
    const value = Number.parseInt(getGrid()?.dataset.hiddenPauseSeconds || "60", 10);
    return Number.isFinite(value) && value >= 0 ? value : 60;
}

function getWallboardHiddenRefreshSeconds() {
    const value = Number.parseInt(getGrid()?.dataset.hiddenRefreshSeconds || "180", 10);
    return Number.isFinite(value) && value >= 30 ? value : 180;
}

function getWallboardRefreshJitterMs() {
    const value = Number.parseInt(getGrid()?.dataset.refreshJitterMs || "3000", 10);
    return Number.isFinite(value) && value >= 0 ? value : 3000;
}

function isDuplicateDetectionEnabled() {
    return getGrid()?.dataset.duplicateDetection !== "0";
}

function getWallboardUserKey() {
    return String(getGrid()?.dataset.userKey || "");
}

function runtimeNoticeElements() {
    const notice = document.getElementById("wallboardRuntimeNotice");
    return {
        notice,
        message: notice?.querySelector("[data-wallboard-runtime-message]"),
        pause: notice?.querySelector("[data-wallboard-pause-current]"),
        resume: notice?.querySelector("[data-wallboard-resume]"),
        dismiss: notice?.querySelector("[data-wallboard-dismiss]"),
    };
}

function showRuntimeNotice(message, actions = {}) {
    const elements = runtimeNoticeElements();
    if (!elements.notice || !elements.message) return;
    elements.message.textContent = message;
    if (elements.pause) elements.pause.hidden = !actions.pause;
    if (elements.resume) elements.resume.hidden = !actions.resume;
    if (elements.dismiss) elements.dismiss.hidden = !actions.dismiss;
    elements.notice.dataset.noticeType = actions.type || "info";
    elements.notice.hidden = false;
}

function hideRuntimeNotice() {
    const notice = document.getElementById("wallboardRuntimeNotice");
    if (notice) notice.hidden = true;
}

function pausedPlaceholderHtml(card) {
    const data = cardData(card);
    const reason = wallboardPauseReason === "hidden"
        ? "A aba ficou oculta e liberou as conexões ao vivo."
        : "Esta aba foi pausada para reduzir o consumo do servidor.";
    return `
        <div class="wall-placeholder warning">
            <h2>${data.nome || "-"}</h2>
            <p>Visualização ao vivo pausada.</p>
            <small>${reason} O monitoramento de status continua ativo.</small>
        </div>
    `;
}

function renderPausedCards() {
    document.querySelectorAll('.wall-card[data-vnc-ready="1"]').forEach(card => {
        const content = card.querySelector(".wall-content");
        if (content) content.innerHTML = pausedPlaceholderHtml(card);
        card.dataset.vncLoaded = "0";
    });
}

function currentWallboardFilters() {
    const form = document.getElementById("wallboardFilters");
    if (!form) return { url: `${window.location.pathname}${window.location.search}` };

    const selectedSectors = Array.from(form.querySelectorAll('input[name="setor"][type="checkbox"]:checked'))
        .map(input => input.value);
    return {
        categoria: form.querySelector('[name="categoria"]')?.value || "",
        setores: selectedSectors,
        status: form.querySelector('[name="status"]')?.value || "",
        ordem: form.querySelector('[name="ordem"]')?.value || "",
        url: `${window.location.pathname}${window.location.search}`,
    };
}

function currentLivePcIds() {
    return activeVncCards()
        .map(card => Number.parseInt(card.dataset.id || "", 10))
        .filter(value => Number.isInteger(value) && value > 0);
}

function wallboardSessionPayload(reason = "") {
    return {
        tab_id: wallboardTabId,
        page_instance_id: wallboardPageId,
        mode: getWallboardMode(),
        visibility: document.hidden ? "hidden" : "visible",
        filters: currentWallboardFilters(),
        live_pc_ids: currentLivePcIds(),
        reason,
    };
}

async function postWallboardSession(path, payload, keepalive = false) {
    return fetch(path, {
        method: "POST",
        cache: "no-store",
        keepalive,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
    });
}

async function registerWallboardSession(allowNewTabId = true) {
    try {
        const response = await postWallboardSession(
            "/api/wallboard/session/register",
            wallboardSessionPayload(),
        );
        const result = await response.json().catch(() => ({}));

        if (response.status === 409 && result.reason === "tab_id_in_use" && allowNewTabId) {
            wallboardTabId = replaceStoredWallboardTabId();
            return registerWallboardSession(false);
        }
        if (!response.ok || !result.ok) {
            wallboardSessionRegistered = false;
            console.warn("Não foi possível registrar esta aba do Wallboard:", result.error || result.reason || response.status);
            return false;
        }

        wallboardSessionRegistered = true;
        wallboardSessionClosing = false;
        applyWallboardLiveCapacity(
            result.live_mode_allowed,
            result.live_mode_reason || "",
            result.max_live_tabs_per_user || 0,
        );
        return true;
    } catch (error) {
        wallboardSessionRegistered = false;
        console.warn("Falha ao registrar a aba do Wallboard:", error);
        return false;
    }
}

async function heartbeatWallboardSession() {
    if (!wallboardSessionRegistered || wallboardSessionClosing) return;
    try {
        const response = await postWallboardSession(
            "/api/wallboard/session/heartbeat",
            wallboardSessionPayload(),
        );
        if (response.status === 410) {
            wallboardSessionRegistered = false;
            unloadAllVncCards();
            if (await registerWallboardSession()) {
                scheduleVncLoading(150);
            }
            return;
        }
        const result = await response.json().catch(() => ({}));
        if (response.ok && result.ok) {
            applyWallboardLiveCapacity(
                result.live_mode_allowed,
                result.live_mode_reason || "",
                result.max_live_tabs_per_user || 0,
            );
        }
    } catch (error) {
        console.warn("Falha no heartbeat da aba do Wallboard:", error);
    }
}

async function pauseWallboardSession(reason = "manual") {
    if (wallboardPaused || getWallboardMode() !== "vnc") return true;

    wallboardPaused = true;
    wallboardPauseReason = reason;
    clearVncLoadTimer();
    unloadAllVncCards();
    renderPausedCards();
    announceDuplicateState();

    if (reason !== "hidden") {
        showRuntimeNotice(
            "Esta aba foi pausada. O status dos computadores continua sendo atualizado.",
            { resume: true, type: "paused" },
        );
    }

    if (!wallboardSessionRegistered || wallboardSessionClosing) return true;
    try {
        const response = await postWallboardSession(
            "/api/wallboard/session/pause",
            wallboardSessionPayload(reason),
        );
        if (response.status === 410) {
            wallboardSessionRegistered = false;
        }
        return response.ok;
    } catch (error) {
        console.warn("Falha ao pausar a aba do Wallboard no servidor:", error);
        return false;
    }
}

async function resumeWallboardSession() {
    if (!wallboardPaused || getWallboardMode() !== "vnc") return true;

    if (!wallboardSessionRegistered) {
        if (!await setupWallboardSession()) {
            showRuntimeNotice(
                "Não foi possível retomar esta aba agora. Tente novamente em alguns segundos.",
                { resume: true, type: "warning" },
            );
            return false;
        }
    }

    try {
        const response = await postWallboardSession(
            "/api/wallboard/session/resume",
            wallboardSessionPayload("retomada"),
        );
        if (response.status === 410) {
            wallboardSessionRegistered = false;
            if (!await setupWallboardSession()) return false;
        } else if (!response.ok) {
            return false;
        } else {
            const result = await response.json().catch(() => ({}));
            applyWallboardLiveCapacity(
                result.live_mode_allowed,
                result.live_mode_reason || "",
                result.max_live_tabs_per_user || 0,
            );
        }
    } catch (error) {
        console.warn("Falha ao retomar a aba do Wallboard:", error);
        return false;
    }

    wallboardPaused = false;
    wallboardPauseReason = "";
    duplicateNoticeDismissed = false;
    hideRuntimeNotice();
    announceDuplicateState();
    await refreshWallboardStatus(true);
    scheduleNextStatusRefresh();
    scheduleVncLoading(150);
    return true;
}

function clearHiddenPauseTimer() {
    if (wallboardHiddenPauseTimer !== null) {
        window.clearTimeout(wallboardHiddenPauseTimer);
        wallboardHiddenPauseTimer = null;
    }
}

function scheduleHiddenPause() {
    clearHiddenPauseTimer();
    const seconds = getWallboardHiddenPauseSeconds();
    if (seconds <= 0 || getWallboardMode() !== "vnc" || wallboardPaused) return;
    wallboardHiddenPauseTimer = window.setTimeout(() => {
        wallboardHiddenPauseTimer = null;
        if (document.hidden && !wallboardPaused) pauseWallboardSession("hidden");
    }, seconds * 1000);
}

function duplicateMessagePayload(type = "state") {
    return {
        type,
        userKey: getWallboardUserKey(),
        tabId: wallboardTabId,
        pageId: wallboardPageId,
        mode: getWallboardMode(),
        paused: wallboardPaused,
        visible: !document.hidden,
        timestamp: Date.now(),
    };
}

function announceDuplicateState(type = "state") {
    if (!duplicateChannel) return;
    try {
        duplicateChannel.postMessage(duplicateMessagePayload(type));
    } catch (_error) {
        // A detecção de duplicidade é auxiliar e não deve interromper o Wallboard.
    }
}

function pruneDuplicateTabs() {
    const cutoff = Date.now() - 45000;
    for (const [key, state] of duplicateTabs.entries()) {
        if (!state || Number(state.timestamp || 0) < cutoff) duplicateTabs.delete(key);
    }
}

function activeDuplicateTabs() {
    pruneDuplicateTabs();
    return Array.from(duplicateTabs.values()).filter(state =>
        state.userKey === getWallboardUserKey()
        && state.pageId !== wallboardPageId
        && state.mode === "vnc"
        && !state.paused
    );
}

function updateDuplicateNotice() {
    if (wallboardPaused || document.hidden || duplicateNoticeDismissed || getWallboardMode() !== "vnc") return;
    const duplicates = activeDuplicateTabs();
    if (!duplicates.length) {
        const notice = document.getElementById("wallboardRuntimeNotice");
        if (notice?.dataset.noticeType === "duplicate") hideRuntimeNotice();
        return;
    }
    showRuntimeNotice(
        "Outro Wallboard ao vivo deste usuário está aberto neste navegador. Você pode pausar esta aba para evitar consumo duplicado.",
        { pause: true, dismiss: true, type: "duplicate" },
    );
}

function setupDuplicateDetection() {
    if (!isDuplicateDetectionEnabled() || !("BroadcastChannel" in window) || !getWallboardUserKey()) return;
    duplicateChannel = new BroadcastChannel(WALLBOARD_DUPLICATE_CHANNEL);
    duplicateChannel.addEventListener("message", event => {
        const state = event.data || {};
        if (state.userKey !== getWallboardUserKey() || state.pageId === wallboardPageId) return;
        const key = `${state.tabId || ""}:${state.pageId || ""}`;
        if (state.type === "closed") {
            duplicateTabs.delete(key);
        } else if (state.type === "probe") {
            announceDuplicateState();
            return;
        } else {
            duplicateTabs.set(key, state);
        }
        updateDuplicateNotice();
    });
    duplicateChannel.postMessage(duplicateMessagePayload("probe"));
    announceDuplicateState();
    duplicateHeartbeatTimer = window.setInterval(() => {
        announceDuplicateState();
        updateDuplicateNotice();
    }, 15000);
}

function setupRuntimeNoticeActions() {
    const elements = runtimeNoticeElements();
    elements.pause?.addEventListener("click", () => pauseWallboardSession("duplicate"));
    elements.resume?.addEventListener("click", () => resumeWallboardSession());
    elements.dismiss?.addEventListener("click", () => {
        duplicateNoticeDismissed = true;
        hideRuntimeNotice();
    });
}

function closeWallboardSession(reason = "fechamento") {
    if (!wallboardSessionRegistered || wallboardSessionClosing) return;
    wallboardSessionClosing = true;
    wallboardSessionRegistered = false;
    clearHiddenPauseTimer();
    if (wallboardSessionHeartbeatTimer !== null) {
        window.clearInterval(wallboardSessionHeartbeatTimer);
        wallboardSessionHeartbeatTimer = null;
    }
    if (wallboardSessionRecoveryTimer !== null) {
        window.clearTimeout(wallboardSessionRecoveryTimer);
        wallboardSessionRecoveryTimer = null;
    }
    postWallboardSession(
        "/api/wallboard/session/close",
        wallboardSessionPayload(reason),
        true,
    ).catch(() => { });
}

async function setupWallboardSession() {
    const registered = await registerWallboardSession();
    if (!registered) {
        if (wallboardSessionRecoveryTimer === null && !wallboardSessionClosing) {
            wallboardSessionRecoveryTimer = window.setTimeout(async () => {
                wallboardSessionRecoveryTimer = null;
                if (await setupWallboardSession()) {
                    setupVncLazyLoading();
                }
            }, 5000);
        }
        return false;
    }

    if (wallboardSessionRecoveryTimer !== null) {
        window.clearTimeout(wallboardSessionRecoveryTimer);
        wallboardSessionRecoveryTimer = null;
    }
    if (wallboardSessionHeartbeatTimer !== null) {
        window.clearInterval(wallboardSessionHeartbeatTimer);
    }
    const intervalMs = getWallboardSessionHeartbeatSeconds() * 1000;
    wallboardSessionHeartbeatTimer = window.setInterval(heartbeatWallboardSession, intervalMs);
    return true;
}

function getMaxActiveVnc() {
    const rawValue = getGrid()?.dataset.vncMaxActive || "4";
    const value = Number.parseInt(rawValue, 10);
    return Number.isFinite(value) && value > 0 ? value : 4;
}

function getVncLoadBatchSize() {
    const rawValue = getGrid()?.dataset.vncLoadBatchSize || "2";
    const value = Number.parseInt(rawValue, 10);
    return Number.isFinite(value) && value > 0 ? value : 2;
}

function getVncLoadDelayMs() {
    const rawValue = getGrid()?.dataset.vncLoadDelayMs || "500";
    const value = Number.parseInt(rawValue, 10);
    return Number.isFinite(value) && value >= 100 ? value : 500;
}

function getVncMaxConcurrentLoads() {
    const rawValue = getGrid()?.dataset.vncMaxConcurrentLoads || "2";
    const value = Number.parseInt(rawValue, 10);
    return Number.isFinite(value) && value > 0 ? value : 2;
}

let vncLoadTimer = null;

function clearVncLoadTimer() {
    if (vncLoadTimer !== null) {
        window.clearTimeout(vncLoadTimer);
        vncLoadTimer = null;
    }
}

function activeVncCards() {
    return Array.from(document.querySelectorAll(
        '.wall-card[data-vnc-loaded="1"], .wall-card[data-vnc-loading="1"]'
    ));
}

function pendingVncCards() {
    return Array.from(document.querySelectorAll('.wall-card[data-vnc-loading="1"]'));
}

function clearCardVncLoadTimeout(card) {
    if (!card?._vncLoadTimeout) return;
    window.clearTimeout(card._vncLoadTimeout);
    card._vncLoadTimeout = null;
}

function unloadVncCard(card) {
    if (!card || (card.dataset.vncLoaded !== "1" && card.dataset.vncLoading !== "1")) return;
    clearCardVncLoadTimeout(card);
    const content = card.querySelector(".wall-content");
    if (content) content.innerHTML = placeholderHtmlFromData(cardData(card));
    card.dataset.vncLoaded = "0";
    card.dataset.vncLoading = "0";
}

function unloadAllVncCards() {
    clearVncLoadTimer();
    activeVncCards().forEach(unloadVncCard);
}

function finishVncCardLoading(card) {
    if (!card || card.dataset.vncLoading !== "1") return;
    clearCardVncLoadTimeout(card);
    card.dataset.vncLoading = "0";
    card.dataset.vncLoaded = "1";
    scheduleVncLoading(getVncLoadDelayMs());
}

function loadVncCard(card) {
    if (!wallboardSessionRegistered || !wallboardLiveModeAllowed || wallboardPaused) return false;
    if (!card || card.dataset.vncReady !== "1" || card.dataset.vncLoaded === "1" || card.dataset.vncLoading === "1") return false;

    const maxActive = getMaxActiveVnc();
    if (activeVncCards().length >= maxActive) return false;
    if (pendingVncCards().length >= getVncMaxConcurrentLoads()) return false;

    const content = card.querySelector(".wall-content");
    if (!content) return false;

    content.innerHTML = iframeHtml(card.dataset.id);
    const iframe = content.querySelector("iframe");
    if (!iframe) return false;

    card.dataset.vncLoading = "1";
    card.dataset.vncLoaded = "0";
    iframe.addEventListener("load", () => finishVncCardLoading(card), { once: true });

    // Libera a fila caso o navegador ou a resposta HTTP fique preso. Ao remover
    // o iframe, a requisição pendente é cancelada e o card poderá tentar de novo.
    card._vncLoadTimeout = window.setTimeout(() => {
        if (card.dataset.vncLoading !== "1") return;
        unloadVncCard(card);
        scheduleVncLoading(5000);
    }, 45000);
    return true;
}

function isCardVisibleEnough(card) {
    const rect = card.getBoundingClientRect();
    const viewportHeight = window.innerHeight || document.documentElement.clientHeight;
    const viewportWidth = window.innerWidth || document.documentElement.clientWidth;

    return rect.bottom > 0 && rect.right > 0 && rect.top < viewportHeight && rect.left < viewportWidth;
}

function processVncLoadingQueue() {
    vncLoadTimer = null;

    if (getWallboardMode() !== "vnc") {
        unloadAllVncCards();
        return;
    }
    if (!wallboardSessionRegistered || !wallboardLiveModeAllowed || wallboardPaused) return;

    const readyCards = Array.from(document.querySelectorAll('.wall-card[data-vnc-ready="1"]'));
    const maxActive = getMaxActiveVnc();
    const loadAllFiltered = readyCards.length > 0 && maxActive >= readyCards.length;

    if (!loadAllFiltered) {
        for (const card of activeVncCards()) {
            if (!isCardVisibleEnough(card)) {
                unloadVncCard(card);
            }
        }
    }

    const candidates = (loadAllFiltered ? readyCards : readyCards.filter(isCardVisibleEnough))
        .filter(card => card.dataset.vncLoaded !== "1" && card.dataset.vncLoading !== "1");

    const availableSlots = Math.max(0, maxActive - activeVncCards().length);
    const availableStartSlots = Math.max(0, getVncMaxConcurrentLoads() - pendingVncCards().length);
    const batchLimit = Math.min(getVncLoadBatchSize(), availableSlots, availableStartSlots, candidates.length);

    for (let index = 0; index < batchLimit; index += 1) {
        loadVncCard(candidates[index]);
    }

    const stillHasCapacity = activeVncCards().length < maxActive;
    const remainingCandidates = candidates.length > batchLimit;
    const canStartAnother = pendingVncCards().length < getVncMaxConcurrentLoads();
    if (stillHasCapacity && remainingCandidates && canStartAnother) {
        vncLoadTimer = window.setTimeout(processVncLoadingQueue, getVncLoadDelayMs());
    }
}

function scheduleVncLoading(delayMs = 0) {
    // IntersectionObserver, scroll e resize podem disparar quase ao mesmo tempo.
    // Não reinicia a fila nem ignora o intervalo configurado entre os lotes.
    if (vncLoadTimer !== null) return;

    const safeDelay = Number.isFinite(delayMs) ? Math.max(0, delayMs) : 0;
    vncLoadTimer = window.setTimeout(processVncLoadingQueue, safeDelay);
}

function setupVncLazyLoading() {
    if (getWallboardMode() !== "vnc") return;

    if ("IntersectionObserver" in window) {
        const observer = new IntersectionObserver(() => {
            scheduleVncLoading(100);
        }, {
            root: null,
            rootMargin: "160px",
            threshold: 0.15,
        });

        document.querySelectorAll(".wall-card").forEach(card => observer.observe(card));
    }

    window.addEventListener("scroll", () => scheduleVncLoading(100), { passive: true });
    window.addEventListener("resize", () => scheduleVncLoading(100));
    scheduleVncLoading(250);
}

function applyWallboardStatusData(data) {
    const mode = getWallboardMode();
    const counts = { total: 0, ok: 0, warning: 0, critical: 0 };

    for (const pc of data) {
        counts.total += 1;
        if (counts[pc.severity] !== undefined) counts[pc.severity] += 1;

        const card = document.querySelector(`.wall-card[data-id="${pc.id}"]`);
        if (!card) continue;

        card.classList.remove("ok", "warning", "critical", "unknown", "disabled");
        card.classList.add(pc.severity || "unknown");

        card.dataset.vncReady = pc.vnc_ready && mode === "vnc" ? "1" : "0";
        card.dataset.nome = pc.nome || "-";
        card.dataset.statusLabel = pc.status_label || "Sem status";
        card.dataset.severity = pc.severity || "unknown";
        card.dataset.categoria = pc.categoria || "Produção";
        card.dataset.localLabel = pc.local_label || "Local";
        card.dataset.celula = pc.celula || "-";
        card.dataset.host = pc.host || "-";
        card.dataset.target = pc.target || "-";
        card.dataset.so = pc.sistema_operacional || "-";
        card.dataset.portaVnc = pc.porta_vnc || "5900";

        const text = card.querySelector(".wall-status-text");
        if (text) text.textContent = pc.status_label || "Sem status";

        const content = card.querySelector(".wall-content");
        if (!content) continue;

        const shouldLoadVnc = pc.vnc_ready && mode === "vnc";
        const loaded = card.dataset.vncLoaded === "1";
        const loading = card.dataset.vncLoading === "1";

        if (!shouldLoadVnc && (loaded || loading)) {
            unloadVncCard(card);
        }

        const stillLoaded = card.dataset.vncLoaded === "1";
        const stillLoading = card.dataset.vncLoading === "1";
        if (!shouldLoadVnc && !stillLoaded && !stillLoading) {
            content.innerHTML = placeholderHtml(pc);
        } else if (shouldLoadVnc && !stillLoaded && !stillLoading && wallboardPaused) {
            content.innerHTML = pausedPlaceholderHtml(card);
        } else if (shouldLoadVnc && !stillLoaded && !stillLoading && !wallboardLiveModeAllowed) {
            content.innerHTML = liveCapacityPlaceholderHtml(card);
        }
    }

    const map = {
        "wall-count-total": counts.total,
        "wall-count-ok": counts.ok,
        "wall-count-warning": counts.warning,
        "wall-count-critical": counts.critical,
    };
    for (const [id, value] of Object.entries(map)) {
        const el = document.getElementById(id);
        if (el) el.textContent = value;
    }

    if (!wallboardPaused) scheduleVncLoading();
}

async function refreshWallboardStatus(force = false) {
    if (wallboardStatusRequestPromise) {
        if (!force) return wallboardStatusRequestPromise;
        wallboardStatusAbortController?.abort();
        try {
            await wallboardStatusRequestPromise;
        } catch (_error) {
            // A requisição anterior foi cancelada para priorizar a atualização forçada.
        }
    }

    const controller = typeof AbortController === "function" ? new AbortController() : null;
    wallboardStatusAbortController = controller;

    const requestPromise = (async () => {
        try {
            const query = window.location.search || "";
            const headers = {};
            if (wallboardStatusEtag) headers["If-None-Match"] = wallboardStatusEtag;

            const options = { cache: "no-store", headers };
            if (controller) options.signal = controller.signal;
            const res = await fetch(`/api/status${query}`, options);

            if (res.status === 304) return true;
            if (!res.ok) throw new Error(`API de status retornou HTTP ${res.status}.`);

            const etag = res.headers.get("ETag");
            if (etag) wallboardStatusEtag = etag;
            const data = await res.json();
            if (!Array.isArray(data)) throw new Error("Resposta inválida da API de status.");
            applyWallboardStatusData(data);
            return true;
        } catch (error) {
            if (error?.name === "AbortError") return false;
            console.error("Erro ao atualizar wallboard:", error);
            return false;
        }
    })();

    wallboardStatusRequestPromise = requestPromise;
    try {
        return await requestPromise;
    } finally {
        if (wallboardStatusRequestPromise === requestPromise) {
            wallboardStatusRequestPromise = null;
            wallboardStatusAbortController = null;
        }
    }
}

function getConfiguredRefreshSeconds() {
    const grid = getGrid();
    const badge = document.getElementById("refreshBadge");
    const rawValue = grid?.dataset.refresh || badge?.dataset.seconds || "";
    const seconds = Number.parseInt(rawValue, 10);

    if (!Number.isFinite(seconds) || seconds < 5) {
        return null;
    }

    return seconds;
}

function getRefreshIntervalMs() {
    const seconds = getConfiguredRefreshSeconds();
    return (seconds || 30) * 1000;
}

function getNextStatusRefreshDelayMs() {
    if (document.hidden) return getWallboardHiddenRefreshSeconds() * 1000;
    const jitter = getWallboardRefreshJitterMs();
    const randomDelay = jitter > 0 ? Math.floor(Math.random() * (jitter + 1)) : 0;
    return getRefreshIntervalMs() + randomDelay;
}

function updateRefreshBadge() {
    const badge = document.getElementById("refreshBadge");
    if (!badge) return;
    if (wallboardStatusRequestPromise) {
        badge.textContent = "Atualizando...";
        return;
    }
    if (!wallboardStatusNextRefreshAt) {
        badge.textContent = `Atualização: ${getConfiguredRefreshSeconds() || 30}s`;
        return;
    }
    const remaining = Math.max(0, Math.ceil((wallboardStatusNextRefreshAt - Date.now()) / 1000));
    badge.textContent = `Atualização em: ${remaining}s`;
}

function setupRefreshCountdown() {
    if (wallboardStatusCountdownTimer !== null) {
        window.clearInterval(wallboardStatusCountdownTimer);
    }
    updateRefreshBadge();
    wallboardStatusCountdownTimer = window.setInterval(updateRefreshBadge, 1000);
}

function clearStatusRefreshTimer() {
    if (wallboardStatusRefreshTimer !== null) {
        window.clearTimeout(wallboardStatusRefreshTimer);
        wallboardStatusRefreshTimer = null;
    }
    wallboardStatusNextRefreshAt = 0;
}

function scheduleNextStatusRefresh(delayMs = null) {
    clearStatusRefreshTimer();
    if (wallboardSessionClosing) return;

    const delay = Number.isFinite(delayMs) ? Math.max(0, delayMs) : getNextStatusRefreshDelayMs();
    wallboardStatusNextRefreshAt = Date.now() + delay;
    updateRefreshBadge();
    wallboardStatusRefreshTimer = window.setTimeout(async () => {
        wallboardStatusRefreshTimer = null;
        wallboardStatusNextRefreshAt = 0;
        await refreshWallboardStatus(false);
        scheduleNextStatusRefresh();
    }, delay);
}

function setupRotation() {
    const grid = getGrid();
    if (!grid) return;
    const seconds = Number(grid.dataset.rotation || 0);
    const nextUrl = grid.dataset.nextUrl || "";
    if (!seconds || seconds < 10 || !nextUrl) return;

    let remaining = seconds;
    const badge = document.getElementById("rotationBadge");
    const updateBadge = () => {
        if (badge) badge.textContent = `Rotação: ${remaining}s`;
    };
    updateBadge();

    const interval = setInterval(() => {
        remaining -= 1;
        updateBadge();
        if (remaining <= 0) {
            clearInterval(interval);
            window.location.href = nextUrl;
        }
    }, 1000);
}

async function initializeWallboard() {
    setupWallboardFilters();
    setupRuntimeNoticeActions();
    setupDuplicateDetection();
    updateClock();
    setupRefreshCountdown();
    setupRotation();
    setInterval(updateClock, 1000);
    scheduleNextStatusRefresh();

    if (await setupWallboardSession()) {
        setupVncLazyLoading();
        if (document.hidden) scheduleHiddenPause();
    }
}

window.addEventListener("pagehide", () => {
    clearStatusRefreshTimer();
    if (wallboardStatusCountdownTimer !== null) window.clearInterval(wallboardStatusCountdownTimer);
    wallboardStatusAbortController?.abort();
    announceDuplicateState("closed");
    if (duplicateHeartbeatTimer !== null) window.clearInterval(duplicateHeartbeatTimer);
    duplicateChannel?.close();
    closeWallboardSession("saída da página");
    unloadAllVncCards();
});

document.addEventListener("visibilitychange", async () => {
    announceDuplicateState();
    if (document.hidden) {
        scheduleHiddenPause();
        scheduleNextStatusRefresh();
        return;
    }

    clearHiddenPauseTimer();
    if (wallboardPaused && wallboardPauseReason === "hidden") {
        await resumeWallboardSession();
    } else {
        heartbeatWallboardSession();
        await refreshWallboardStatus(true);
        scheduleNextStatusRefresh();
        updateDuplicateNotice();
    }
});

initializeWallboard();

// Recarrega a página a cada 30 minutos para limpar conexões travadas do navegador/noVNC.
setTimeout(() => {
    closeWallboardSession("recarga preventiva");
    window.location.reload();
}, 30 * 60 * 1000);