import RFB from "../novnc/core/rfb.js";

function readVncConfig() {
    const element = document.getElementById("vncConfig");
    if (!element) {
        throw new Error("Configuração da tela VNC não encontrada.");
    }

    const raw = JSON.parse(element.textContent || "{}");
    const pcId = Number(raw.pcId);
    const websockifyPort = Number(raw.websockifyPort);

    if (!Number.isInteger(pcId) || pcId <= 0) {
        throw new Error("Identificador do computador inválido.");
    }
    if (!Number.isInteger(websockifyPort) || websockifyPort < 1 || websockifyPort > 65535) {
        throw new Error("Porta Websockify inválida.");
    }

    return {
        pcId,
        embedded: Boolean(raw.embedded),
        publicHost: String(raw.publicHost || window.location.hostname),
        websockifyPort,
        passwordOptions: Array.isArray(raw.passwordOptions) ? raw.passwordOptions : [],
        autoPasswordsEnabled: Boolean(raw.autoPasswordsEnabled),
        safeAutoDiscoveryEnabled: Boolean(raw.safeAutoDiscoveryEnabled),
        authFailureCooldownSeconds: Math.max(15, Number(raw.authFailureCooldownSeconds) || 125),
        heartbeatSeconds: Math.max(10, Number(raw.heartbeatSeconds) || 30),
        clientToken: String(raw.clientToken || ""),
        wallboardTabId: String(raw.wallboardTabId || ""),
        wallboardPageId: String(raw.wallboardPageId || ""),
        knownSlot: Number(raw.knownSlot) || 0,
        targetAddress: String(raw.targetAddress || ""),
        accessMode: String(raw.accessMode || "Automático"),
    };
}

const config = readVncConfig();
const statusBox = document.getElementById("vncStatus");
const screen = document.getElementById("vncScreen");

if (!statusBox || !screen) {
    throw new Error("Elementos da tela VNC não foram encontrados.");
}

const wsProtocol = window.location.protocol === "https:" ? "wss:" : "ws:";
const wsUrl = `${wsProtocol}//${config.publicHost}:${config.websockifyPort}`;

let rfb = null;
let currentOption = null;
let connected = false;
let pageClosing = false;
let credentialsResent = false;
let attemptHandled = false;
let retryTimer = null;
let countdownTimer = null;
let cooldownUntil = 0;
let discoveryOptions = [];
let discoveryIndex = 0;
let connectionMode = "idle";
let knownSlotRetryUsed = false;
let slotSavePromise = null;

function setStatus(title, message, severity = "info", actions = []) {
    const titleElement = document.createElement("strong");
    const messageElement = document.createElement("span");
    titleElement.textContent = title;
    messageElement.textContent = message;

    statusBox.style.display = "flex";
    statusBox.className = `vnc-status-panel ${severity}${actions.length ? " interactive" : ""}`;
    statusBox.replaceChildren(titleElement, messageElement);

    if (actions.length) {
        const actionBox = document.createElement("div");
        actionBox.className = "vnc-status-actions";
        actions.forEach(action => {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "button ghost";
            button.textContent = action.label;
            button.disabled = Boolean(action.disabled);
            button.addEventListener("click", action.handler);
            actionBox.appendChild(button);
        });
        statusBox.appendChild(actionBox);
    }
}

async function reportAuthEvent(eventName, reason = "", credentialTypes = []) {
    try {
        const response = await fetch(`/api/vnc/auth-event/${config.pcId}`, {
            method: "POST",
            cache: "no-store",
            keepalive: true,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                event: eventName,
                slot: currentOption?.slot || 0,
                reason,
                credential_types: credentialTypes,
                target: config.targetAddress,
                client_token: config.clientToken,
            }),
        });
        if (!response.ok) return null;
        return await response.json();
    } catch (error) {
        console.warn("Falha ao registrar diagnóstico de autenticação VNC:", error);
        return null;
    }
}

async function sendHeartbeat() {
    try {
        const response = await fetch(`/api/vnc/heartbeat/${config.pcId}`, {
            method: "POST",
            cache: "no-store",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                client_token: config.clientToken,
                wallboard_tab_id: config.wallboardTabId,
                wallboard_page_id: config.wallboardPageId,
            }),
        });
        if (!response.ok && response.status !== 410) {
            console.warn("Heartbeat Websockify recusado:", response.status);
        }
    } catch (error) {
        console.warn("Falha no heartbeat Websockify:", error);
    }
}

function wait(milliseconds) {
    return new Promise(resolve => window.setTimeout(resolve, milliseconds));
}

function updateSlotLabel(slot) {
    const label = document.querySelector(".vnc-slot-info");
    if (!label) return;
    label.textContent = `Senha ${slot} validada (******)`;
}

async function saveSlot(slot) {
    const numericSlot = Number(slot) || 0;
    if (!numericSlot) return null;
    if (slotSavePromise) return slotSavePromise;

    slotSavePromise = (async () => {
        const delays = [0, 500, 1500];
        let lastError = null;

        for (const delay of delays) {
            if (delay) await wait(delay);
            try {
                const response = await fetch(`/api/vnc/password-slot/${config.pcId}`, {
                    method: "POST",
                    cache: "no-store",
                    keepalive: true,
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ slot: numericSlot, client_token: config.clientToken }),
                });
                if (!response.ok) {
                    lastError = new Error(`HTTP ${response.status}`);
                    continue;
                }

                const result = await response.json();
                config.knownSlot = Number(result.slot) || numericSlot;
                updateSlotLabel(config.knownSlot);
                return result;
            } catch (error) {
                lastError = error;
            }
        }

        console.warn("Falha ao confirmar o slot UltraVNC após três tentativas:", lastError);
        return null;
    })();

    try {
        return await slotSavePromise;
    } finally {
        slotSavePromise = null;
    }
}

function clearTimers() {
    if (retryTimer !== null) {
        window.clearTimeout(retryTimer);
        retryTimer = null;
    }
    if (countdownTimer !== null) {
        window.clearInterval(countdownTimer);
        countdownTimer = null;
    }
}

function cleanupRfb() {
    if (!rfb) return;
    const currentRfb = rfb;
    rfb = null;
    try {
        currentRfb.removeEventListener("connect", onConnect);
        currentRfb.removeEventListener("disconnect", onDisconnect);
        currentRfb.removeEventListener("securityfailure", onSecurityFailure);
        currentRfb.removeEventListener("credentialsrequired", onCredentialsRequired);
        currentRfb.disconnect();
    } catch (error) {
        console.warn("Falha ao limpar RFB:", error);
    }
}

function formatDuration(totalSeconds) {
    const seconds = Math.max(0, Math.ceil(totalSeconds));
    const minutes = Math.floor(seconds / 60);
    const remainder = seconds % 60;
    if (minutes > 0) return `${minutes}m ${String(remainder).padStart(2, "0")}s`;
    return `${remainder}s`;
}

function optionByKnownSlot() {
    return config.passwordOptions.find(option => Number(option.slot) === Number(config.knownSlot)) || null;
}

function humanizeFailure(reason) {
    const text = String(reason || "").trim();
    const lower = text.toLowerCase();

    if (lower.includes("authentication rejected") || lower.includes("senha ultravnc recusada")) {
        return "A senha UltraVNC foi recusada.";
    }
    if (lower.includes("connection has been rejected")) {
        return "O servidor UltraVNC recusou uma nova conexão após a falha de autenticação.";
    }
    return text || "Não foi possível autenticar ou conectar ao UltraVNC.";
}

function isGenericConnectionRejection(reason) {
    return String(reason || "").toLowerCase().includes("connection has been rejected");
}

function matchConfiguredPassword(manualPassword) {
    return config.passwordOptions.find(option => option.password === manualPassword) || null;
}

function connectWithOption(option, mode) {
    clearTimers();
    cleanupRfb();
    connected = false;
    attemptHandled = false;
    credentialsResent = false;
    currentOption = option || null;
    connectionMode = mode;

    const credentials = option?.password ? { password: option.password } : {};
    const slotLabel = option?.slot ? `senha ${option.slot}` : "senha informada manualmente";
    setStatus(
        "Conectando...",
        `Destino ${config.targetAddress} | Acesso ${config.accessMode}. Tentando ${slotLabel}.`,
        "info"
    );

    rfb = new RFB(screen, wsUrl, { credentials, shared: true });
    rfb.viewOnly = config.embedded;
    rfb.scaleViewport = true;
    rfb.resizeSession = false;
    rfb.addEventListener("connect", onConnect);
    rfb.addEventListener("disconnect", onDisconnect);
    rfb.addEventListener("securityfailure", onSecurityFailure);
    rfb.addEventListener("credentialsrequired", onCredentialsRequired);
}

function calibrationActions() {
    if (config.embedded) return [];

    const actions = config.passwordOptions.map(option => ({
        label: `Testar senha ${option.slot}`,
        handler: () => requestManualAttempt(option),
    }));

    actions.push({
        label: "Informar a senha usada no VNC",
        handler: () => {
            const manual = window.prompt("Informe a mesma senha usada no UltraVNC Viewer:");
            if (!manual) return;
            const configured = matchConfiguredPassword(manual);
            requestManualAttempt(configured || { slot: null, password: manual });
        },
    });

    if (config.safeAutoDiscoveryEnabled && config.passwordOptions.length > 1) {
        actions.push({
            label: "Descobrir automaticamente",
            handler: () => startSafeDiscovery(),
        });
    }

    return actions;
}

function showCalibrationRequired(reason = "") {
    const prefix = reason ? `${humanizeFailure(reason)} ` : "";
    const message = config.embedded
        ? `${prefix}A senha deste computador ainda não foi calibrada. Abra a tela individual para selecionar o slot correto.`
        : `${prefix}Selecione uma senha configurada ou informe a mesma senha usada no UltraVNC Viewer.`;
    setStatus("Calibrar acesso UltraVNC", message, "warning", calibrationActions());
}

function requestManualAttempt(option) {
    const remainingMs = cooldownUntil - Date.now();
    if (remainingMs > 0) {
        showCooldown(
            "UltraVNC em período de segurança",
            "Aguarde antes de testar outra senha.",
            () => connectWithOption(option, "manual"),
            cooldownUntil
        );
        return;
    }
    connectWithOption(option, "manual");
}

function showCooldown(title, explanation, callback, existingEndAt = 0) {
    clearTimers();
    const now = Date.now();
    const endAt = existingEndAt > now
        ? existingEndAt
        : now + config.authFailureCooldownSeconds * 1000;
    cooldownUntil = endAt;

    const update = () => {
        const remaining = Math.max(0, (endAt - Date.now()) / 1000);
        setStatus(
            title,
            `${explanation} Próxima tentativa em ${formatDuration(remaining)}.`,
            "warning"
        );
    };

    update();
    countdownTimer = window.setInterval(update, 1000);
    retryTimer = window.setTimeout(() => {
        clearTimers();
        if (!pageClosing) callback();
    }, Math.max(0, endAt - Date.now()));
}

function startSafeDiscovery(excludedSlot = 0) {
    if (!config.passwordOptions.length) {
        showCalibrationRequired("Nenhuma senha UltraVNC está configurada no .env.");
        return;
    }

    discoveryOptions = config.passwordOptions.filter(
        option => Number(option.slot) !== Number(excludedSlot || 0)
    );
    if (!discoveryOptions.length) {
        showCalibrationRequired("O único slot configurado foi recusado e precisa ser revisado.");
        return;
    }

    discoveryIndex = 0;
    knownSlotRetryUsed = false;
    connectNextDiscoveryOption();
}

function connectNextDiscoveryOption() {
    if (pageClosing) return;
    if (discoveryIndex >= discoveryOptions.length) {
        finishFailure(
            "Nenhuma senha configurada foi aceita. A senha usada no UltraVNC Viewer pode não estar cadastrada no .env."
        );
        return;
    }

    const option = discoveryOptions[discoveryIndex];
    discoveryIndex += 1;
    connectWithOption(option, "discovery");
}

function scheduleDiscoveryNext(reason) {
    if (discoveryIndex >= discoveryOptions.length) {
        finishFailure(
            `${reason} Nenhuma das senhas configuradas foi aceita. A senha usada no UltraVNC Viewer pode não estar cadastrada no .env.`
        );
        return;
    }

    void reportAuthEvent("safe_discovery_cooldown", reason);
    showCooldown(
        "Aguardando desbloqueio do UltraVNC",
        `${humanizeFailure(reason)} O sistema não testará outra senha imediatamente para não bloquear o servidor remoto.`,
        connectNextDiscoveryOption,
        cooldownUntil
    );
}

function scheduleKnownSlotRetry(reason) {
    if (knownSlotRetryUsed) {
        finishFailure(reason);
        return;
    }
    knownSlotRetryUsed = true;
    const option = currentOption;
    void reportAuthEvent("known_slot_cooldown", reason);
    showCooldown(
        "Aguardando desbloqueio do UltraVNC",
        `${humanizeFailure(reason)} O slot ${option?.slot || config.knownSlot} será repetido uma vez.`,
        () => connectWithOption(option, "known-retry"),
        cooldownUntil
    );
}

function finishFailure(reason) {
    clearTimers();
    cleanupRfb();
    void reportAuthEvent("terminal_failure", reason);

    const message = config.embedded
        ? `${humanizeFailure(reason)} Abra a tela individual para calibrar a senha deste computador.`
        : humanizeFailure(reason);
    setStatus("Falha na conexão", message, "error", calibrationActions());
}

async function handlePreAuthFailure(reason) {
    if (attemptHandled || pageClosing) return;
    attemptHandled = true;
    connected = false;
    cooldownUntil = Math.max(
        cooldownUntil,
        Date.now() + config.authFailureCooldownSeconds * 1000
    );
    const failedSlot = Number(currentOption?.slot) || 0;
    cleanupRfb();
    const authResult = await reportAuthEvent("attempt_failed", reason);
    const cacheResult = authResult?.cache || {};

    if (cacheResult.slot_invalidated) {
        config.knownSlot = 0;
        knownSlotRetryUsed = false;
        const explanation = `${humanizeFailure(reason)} O slot ${failedSlot} foi invalidado após recusas consecutivas.`;

        if (config.embedded && config.safeAutoDiscoveryEnabled) {
            showCooldown(
                "Recalibrando a credencial UltraVNC",
                `${explanation} A descoberta segura testará outro slot após o período de proteção.`,
                () => startSafeDiscovery(failedSlot),
                cooldownUntil
            );
        } else {
            showCooldown(
                "Credencial UltraVNC precisa ser recalibrada",
                explanation,
                () => showCalibrationRequired(reason),
                cooldownUntil
            );
        }
        return;
    }

    if (connectionMode === "discovery") {
        scheduleDiscoveryNext(reason);
        return;
    }

    if ((connectionMode === "known" || connectionMode === "known-retry") && isGenericConnectionRejection(reason)) {
        scheduleKnownSlotRetry(reason);
        return;
    }

    finishFailure(reason);
}

function onConnect() {
    attemptHandled = true;
    connected = true;
    clearTimers();
    cooldownUntil = 0;
    statusBox.style.display = "none";
    void reportAuthEvent("connected", "Autenticação concluída.");
    if (currentOption?.slot) {
        void saveSlot(currentOption.slot);
    }
}

function onDisconnect(event) {
    if (pageClosing) return;

    if (connected) {
        connected = false;
        const clean = Boolean(event?.detail?.clean);
        const message = clean
            ? "A sessão VNC foi finalizada."
            : "A sessão VNC caiu ou foi encerrada pelo computador remoto.";
        void reportAuthEvent("disconnected", message);
        setStatus("Conexão encerrada", message, "warning", calibrationActions());
        return;
    }

    handlePreAuthFailure("A conexão foi encerrada antes da autenticação.");
}

function onSecurityFailure(event) {
    const reason = event?.detail?.reason || "Senha UltraVNC recusada.";
    const status = event?.detail?.status;
    const fullReason = status ? `${reason} Código RFB: ${status}.` : reason;
    handlePreAuthFailure(fullReason);
}

function onCredentialsRequired(event) {
    const types = Array.isArray(event?.detail?.types) ? event.detail.types : [];
    void reportAuthEvent("credentials_required", "O servidor solicitou credenciais adicionais.", types);

    const onlyPassword = types.length > 0 && types.every(type => type === "password");
    if (onlyPassword && currentOption?.password && !credentialsResent && rfb) {
        credentialsResent = true;
        rfb.sendCredentials({ password: currentOption.password });
        return;
    }

    if (types.some(type => type === "username" || type === "target")) {
        handlePreAuthFailure(
            `O UltraVNC solicitou credenciais adicionais (${types.join(", ")}). O equipamento não está usando somente senha VNC.`
        );
        return;
    }

    handlePreAuthFailure("O UltraVNC solicitou outra credencial.");
}

function startInitialConnection() {
    if (!config.autoPasswordsEnabled || !config.passwordOptions.length) {
        showCalibrationRequired("Nenhuma senha automática está disponível.");
        return;
    }

    const knownOption = optionByKnownSlot();
    if (knownOption) {
        knownSlotRetryUsed = false;
        connectWithOption(knownOption, "known");
        return;
    }

    if (config.embedded && config.safeAutoDiscoveryEnabled) {
        startSafeDiscovery();
        return;
    }

    showCalibrationRequired();
}

startInitialConnection();
sendHeartbeat();
const heartbeatTimer = window.setInterval(sendHeartbeat, config.heartbeatSeconds * 1000);

document.addEventListener("visibilitychange", () => {
    if (!document.hidden) sendHeartbeat();
});

window.addEventListener("pagehide", () => {
    pageClosing = true;
    window.clearInterval(heartbeatTimer);
    clearTimers();
    fetch(`/api/vnc/release/${config.pcId}`, {
        method: "POST",
        keepalive: true,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
            client_token: config.clientToken,
            wallboard_tab_id: config.wallboardTabId,
            wallboard_page_id: config.wallboardPageId,
        }),
    }).catch(() => { });
    cleanupRfb();
});