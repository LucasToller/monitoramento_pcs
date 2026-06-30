(() => {
    const panel = document.getElementById("capacityPanel");
    if (!panel) return;

    const endpoint = panel.dataset.endpoint;
    const refreshButton = document.getElementById("capacityRefreshButton");
    const liveIndicator = document.getElementById("capacityLiveIndicator");
    const refreshIntervalMs = 10000;
    let refreshTimer = null;
    let activeController = null;

    function setText(id, value, fallback = "0") {
        const element = document.getElementById(id);
        if (!element) return;
        const safeValue = value === null || value === undefined || value === "" ? fallback : value;
        element.textContent = String(safeValue);
    }

    function setIndicator(state) {
        if (!liveIndicator) return;
        liveIndicator.classList.remove("ok", "loading", "error");
        liveIndicator.classList.add(state);
    }

    function setMeter(id, percent, severity) {
        const element = document.getElementById(id);
        if (!element) return;
        const safePercent = Math.max(0, Math.min(100, Number(percent) || 0));
        element.style.width = `${safePercent}%`;
        element.classList.remove("ok", "warning", "danger");
        element.classList.add(["ok", "warning", "danger"].includes(severity) ? severity : "ok");
    }

    function initializeMeters() {
        panel.querySelectorAll(".capacity-meter > span[data-percent]").forEach(element => {
            setMeter(
                element.id,
                element.dataset.percent,
                element.dataset.severity || "ok",
            );
        });
    }

    function appendCell(row, value, className = "") {
        const cell = document.createElement("td");
        cell.textContent = value === null || value === undefined || value === "" ? "—" : String(value);
        if (className) cell.className = className;
        row.appendChild(cell);
        return cell;
    }

    function appendBadgeCell(row, value, className = "") {
        const cell = document.createElement("td");
        const badge = document.createElement("span");
        badge.className = `badge ${className}`.trim();
        badge.textContent = value === null || value === undefined || value === "" ? "—" : String(value);
        cell.appendChild(badge);
        row.appendChild(cell);
    }

    function renderEmptyRow(body, columns, text) {
        const row = document.createElement("tr");
        row.className = "capacity-empty-row";
        const cell = document.createElement("td");
        cell.colSpan = columns;
        cell.textContent = text;
        row.appendChild(cell);
        body.appendChild(row);
    }

    function renderActiveTabs(items) {
        const body = document.getElementById("capActiveTabsBody");
        if (!body) return;
        body.replaceChildren();
        if (!Array.isArray(items) || items.length === 0) {
            renderEmptyRow(body, 6, "Nenhuma aba ativa.");
            return;
        }
        items.forEach(item => {
            const row = document.createElement("tr");
            appendCell(row, item.username);
            appendCell(row, item.mode);
            appendBadgeCell(row, item.state, item.state_class || "");
            appendCell(row, item.vnc_clients);
            appendCell(row, item.open_for);
            appendCell(row, `há ${item.last_seen_for || "0s"}`);
            body.appendChild(row);
        });
    }

    function renderRecentFailures(items) {
        const body = document.getElementById("capRecentFailuresBody");
        if (!body) return;
        body.replaceChildren();
        if (!Array.isArray(items) || items.length === 0) {
            renderEmptyRow(body, 4, "Nenhuma falha VNC registrada desde a inicialização.");
            return;
        }
        items.forEach(item => {
            const row = document.createElement("tr");
            appendCell(row, item.occurred_at);
            appendCell(row, item.computer);
            appendBadgeCell(row, item.reason, item.capacity_limited ? "warning" : "");
            appendCell(row, item.message);
            body.appendChild(row);
        });
    }

    function renderRecentClosed(items) {
        const body = document.getElementById("capRecentClosedBody");
        if (!body) return;
        body.replaceChildren();
        if (!Array.isArray(items) || items.length === 0) {
            renderEmptyRow(body, 5, "Nenhuma aba encerrada recentemente.");
            return;
        }
        items.forEach(item => {
            const row = document.createElement("tr");
            appendCell(row, item.closed_at);
            appendCell(row, item.username);
            appendBadgeCell(row, item.reason, item.expired ? "warning" : "");
            appendCell(row, item.duration);
            appendCell(row, item.vnc_clients);
            body.appendChild(row);
        });
    }

    function renderRanking(containerId, items, emptyText, includeSector = false) {
        const container = document.getElementById(containerId);
        if (!container) return;
        container.replaceChildren();
        if (!Array.isArray(items) || items.length === 0) {
            const empty = document.createElement("p");
            empty.className = "subtle capacity-empty-text";
            empty.textContent = emptyText;
            container.appendChild(empty);
            return;
        }
        items.forEach(item => {
            const row = document.createElement("div");
            row.className = "capacity-ranking-row";
            const label = document.createElement("div");
            const name = document.createElement("strong");
            name.textContent = item.name || "—";
            label.appendChild(name);
            if (includeSector) {
                const sector = document.createElement("small");
                sector.textContent = item.sector || "Sem setor";
                label.appendChild(sector);
            }
            const count = document.createElement("span");
            count.textContent = String(item.clients || 0);
            row.append(label, count);
            container.appendChild(row);
        });
    }

    function renderAlerts(alerts) {
        const container = document.getElementById("capacityAlerts");
        if (!container) return;
        container.replaceChildren();
        if (!Array.isArray(alerts) || alerts.length === 0) {
            container.hidden = true;
            return;
        }
        alerts.forEach(alert => {
            const item = document.createElement("div");
            item.className = `capacity-alert ${alert.severity || "warning"}`;
            item.textContent = alert.percent === null || alert.percent === undefined
                ? alert.label
                : `${alert.label}: ${alert.percent}%`;
            container.appendChild(item);
        });
        container.hidden = false;
    }

    function renderDashboard(data) {
        const server = data.server || {};
        const wallboard = data.wallboard || {};
        const vnc = data.vnc || {};
        const api = data.api || {};
        const runtime = data.vnc_runtime || {};

        setText("capacityUpdatedAt", `Atualizado: ${data.updated_at || "agora"}`, "Atualizado: agora");
        setText("capActiveTabs", wallboard.active_tabs);
        setText("capLiveTabs", wallboard.live_tabs);
        setText("capPausedTabs", wallboard.paused_tabs);
        setText("capActiveUsers", wallboard.active_users);
        setText("capVisibleTabs", wallboard.visible_tabs);
        setText("capHiddenTabs", wallboard.hidden_tabs);
        setText("capExpiredRecently", wallboard.expired_recently);

        setText("capVncClients", vnc.total_clients);
        setText("capVncClientLimit", vnc.client_limit);
        setText("capPendingClients", vnc.pending_clients);
        setText("capProxies", vnc.total_proxies);
        setText("capProxyLimit", vnc.proxy_limit);
        setText("capPendingProxies", vnc.pending_proxies);
        setText("capClientPercent", `${Number(vnc.client_percent || 0).toFixed(1)}%`);
        setText("capProxyPercent", `${Number(vnc.proxy_percent || 0).toFixed(1)}%`);
        setText("capQueuePercent", `${Number(vnc.queue_percent || 0).toFixed(1)}%`);
        setMeter("capClientMeter", vnc.client_percent, vnc.client_severity);
        setMeter("capProxyMeter", vnc.proxy_percent, vnc.proxy_severity);
        setMeter("capQueueMeter", vnc.queue_percent, vnc.queue_severity);
        setText("capStartsActive", vnc.starts_active);
        setText("capStartLimit", vnc.start_limit);
        setText("capStartsWaiting", vnc.starts_waiting);
        setText("capQueueLimit", vnc.queue_limit);
        setText("capWaitressThreads", vnc.waitress_threads);
        setText("capReservedHttpThreads", vnc.reserved_http_threads);

        setText("capApiAverage", Number(api.duration_average_ms || 0).toFixed(2));
        setText("capApiFailures", api.requests_failed);
        setText("capApiPeak", api.requests_active_peak);
        setText("capApiRequests", api.requests_total);
        setText("capApiActive", api.requests_active);
        setText("capCacheHit", Number(api.cache_hit_percent || 0).toFixed(1));
        setText("capNotModified", api.not_modified);
        setText("capSlowRequests", api.slow_requests);
        setText("capDurationLast", Number(api.duration_last_ms || 0).toFixed(2));
        setText("capDurationMax", Number(api.duration_max_ms || 0).toFixed(2));
        setText("capPayloadLast", api.payload_last, "0 B");
        setText("capPayloadMax", api.payload_max, "0 B");

        setText("capTotalMemory", server.total_memory, "0 B");
        setText("capServerUptime", server.uptime, "0s");
        setText("capServerThreads", server.threads_active);
        setText("capManagedProcesses", server.managed_processes);
        setText("capMainMemory", server.main_memory, "0 B");
        setText("capProxyMemory", server.proxy_memory, "0 B");

        setText("capVncStartRequests", runtime.start_requests_total);
        setText("capVncSuccess", runtime.start_success_total);
        setText("capVncReused", runtime.start_reused_total);
        setText("capVncFailures", runtime.start_failed_total);
        setText("capCapacityDenied", runtime.capacity_denied_total);
        setText("capUnexpectedExits", runtime.unexpected_exits_total);
        setText("capIdleStops", runtime.idle_stops_total);

        renderActiveTabs(wallboard.tabs);
        renderRecentClosed(wallboard.recently_closed);
        renderRecentFailures(runtime.recent_failures);
        renderRanking("capTopComputers", vnc.top_computers, "Nenhum computador sendo visualizado.", true);
        renderRanking("capTopUsers", vnc.top_users, "Nenhum cliente VNC ativo.", false);
        renderAlerts(data.alerts);
    }

    function scheduleRefresh() {
        window.clearTimeout(refreshTimer);
        if (document.hidden) return;
        refreshTimer = window.setTimeout(() => refreshDashboard(false), refreshIntervalMs);
    }

    async function refreshDashboard(manual = false) {
        if (!endpoint || document.hidden) {
            scheduleRefresh();
            return;
        }
        if (activeController) {
            if (!manual) return;
            activeController.abort();
        }
        const controller = new AbortController();
        activeController = controller;
        setIndicator("loading");
        refreshButton?.setAttribute("disabled", "disabled");
        try {
            const response = await fetch(endpoint, {
                method: "GET",
                credentials: "same-origin",
                cache: "no-store",
                headers: { "Accept": "application/json" },
                signal: controller.signal,
            });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const data = await response.json();
            if (!data?.ok) throw new Error(data?.error || "Resposta inválida");
            renderDashboard(data);
            setIndicator("ok");
        } catch (error) {
            if (error?.name !== "AbortError") {
                setIndicator("error");
                setText("capacityUpdatedAt", "Atualização temporariamente indisponível", "Atualização indisponível");
            }
        } finally {
            if (activeController === controller) {
                activeController = null;
                refreshButton?.removeAttribute("disabled");
                scheduleRefresh();
            }
        }
    }

    refreshButton?.addEventListener("click", () => refreshDashboard(true));
    document.addEventListener("visibilitychange", () => {
        if (document.hidden) {
            window.clearTimeout(refreshTimer);
            activeController?.abort();
            activeController = null;
            return;
        }
        refreshDashboard(true);
    });

    initializeMeters();
    setIndicator("ok");
    scheduleRefresh();
})();