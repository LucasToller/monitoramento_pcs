function getDashboardTextQuery() {
    return document.getElementById("filterText")?.value || "";
}

function currentDashboardUrl() {
    const params = new URLSearchParams();
    const q = document.getElementById("filterText")?.value?.trim() || "";
    const categoria = document.getElementById("filterCategoria")?.value || "";
    const setor = document.getElementById("filterSetor")?.value || "";
    const status = document.getElementById("filterStatus")?.value || "";
    const tipoDispositivo = document.getElementById("filterTipoDispositivo")?.value || "";
    const ordem = document.getElementById("filterOrdem")?.value || "problemas";
    if (q) params.set("q", q);
    if (categoria) params.set("categoria", categoria);
    if (setor) params.set("setor", setor);
    if (status) params.set("status", status);
    if (tipoDispositivo) params.set("tipo_dispositivo", tipoDispositivo);
    if (ordem && ordem !== "problemas") params.set("ordem", ordem);
    const query = params.toString();
    return `${window.location.pathname}${query ? `?${query}` : ""}`;
}

function syncDashboardNavigationState() {
    const dashboardUrl = currentDashboardUrl();
    window.history.replaceState(null, "", dashboardUrl);
    document.querySelectorAll("[data-dashboard-return-link='1']").forEach(link => {
        const url = new URL(link.href, window.location.origin);
        url.searchParams.set("return_to", dashboardUrl);
        link.href = `${url.pathname}${url.search}${url.hash}`;
    });
}

function applyDashboardTextFilter() {
    const q = getDashboardTextQuery();
    const counts = { total: 0, ok: 0, warning: 0, critical: 0 };

    document.querySelectorAll(".pc-card").forEach(card => {
        const text = card.dataset.search || "";
        const visible = window.matchesSearchText
            ? window.matchesSearchText(text, q)
            : !q || text.toLowerCase().includes(q.trim().toLowerCase());
        card.style.display = visible ? "" : "none";

        if (visible) {
            counts.total += 1;
            const status = card.dataset.status || "unknown";
            if (Object.prototype.hasOwnProperty.call(counts, status)) {
                counts[status] += 1;
            }
        }
    });

    updateDashboardCounters(counts);
    updateWallboardFilteredLink();
    syncDashboardNavigationState();
}

function updateDashboardCounters(counts) {
    const map = {
        "count-total": counts.total,
        "count-ok": counts.ok,
        "count-warning": counts.warning,
        "count-critical": counts.critical,
    };
    for (const [id, value] of Object.entries(map)) {
        const el = document.getElementById(id);
        if (el) el.textContent = value;
    }
}

function updateWallboardFilteredLink() {
    const link = document.getElementById("openWallboardFiltered");
    if (!link) return;

    const params = new URLSearchParams();
    const q = document.getElementById("filterText")?.value?.trim() || "";
    const categoria = document.getElementById("filterCategoria")?.value || "";
    const setor = document.getElementById("filterSetor")?.value || "";
    const status = document.getElementById("filterStatus")?.value || "";
    const tipoDispositivo = document.getElementById("filterTipoDispositivo")?.value || "";
    const ordem = document.getElementById("filterOrdem")?.value || "problemas";

    if (q) params.set("q", q);
    if (categoria) params.set("categoria", categoria);
    if (setor) params.set("setor", setor);
    if (status) params.set("status", status);
    if (tipoDispositivo) params.set("tipo_dispositivo", tipoDispositivo);
    if (ordem) params.set("ordem", ordem);
    params.set("modo", "compacto");

    link.href = `/wallboard?${params.toString()}`;
}

function setupFilter() {
    const input = document.getElementById("filterText");
    if (!input) return;
    input.addEventListener("input", applyDashboardTextFilter);
}

function setupAutoSubmit() {
    const form = document.getElementById("dashboardFilters");
    if (!form) return;
    form.querySelectorAll("select").forEach(select => {
        select.addEventListener("change", () => form.submit());
    });
}

function showToast(message, type = "success") {
    const area = document.getElementById("toastArea");
    if (!area) return;

    const toast = document.createElement("div");
    toast.className = `toast ${type}`;
    toast.textContent = message;
    area.appendChild(toast);

    setTimeout(() => toast.remove(), 4500);
}

function updateCardFromApi(pc) {
    const card = document.querySelector(`.pc-card[data-id="${pc.id}"]`);
    if (!card) return;

    card.classList.remove("ok", "warning", "critical", "unknown", "disabled");
    card.classList.add(pc.severity || "unknown");
    card.dataset.status = pc.severity || "unknown";

    const pill = card.querySelector(".combined-status");
    if (pill) {
        pill.className = `status-pill status-${pc.severity || "unknown"} combined-status`;
        pill.textContent = pc.status_label || "Sem status";
    }

    const vnc = card.querySelector(".vnc-status");
    if (vnc) vnc.textContent = pc.vnc_status || "-";

    const ultimoCheck = card.querySelector(".ultimo-check");
    if (ultimoCheck) ultimoCheck.textContent = pc.ultimo_check || "-";

    const ultimoOnline = card.querySelector(".ultimo-online");
    if (ultimoOnline) ultimoOnline.textContent = pc.ultimo_online || "-";
}

function updateDetailSummaryFromApi(pc) {
    const status = document.querySelector(".detail-summary .combined-status");
    if (status) status.textContent = pc.status_label || "Sem status";

    const ultimoCheck = document.querySelector(".detail-summary .ultimo-check");
    if (ultimoCheck) ultimoCheck.textContent = pc.ultimo_check || "-";

    const ultimoOnline = document.querySelector(".detail-summary .ultimo-online");
    if (ultimoOnline) ultimoOnline.textContent = pc.ultimo_online || "-";

    const statusCard = document.querySelector(".detail-summary .summary-card");
    if (statusCard) {
        statusCard.classList.remove("ok", "warning", "critical", "unknown", "disabled");
        statusCard.classList.add(pc.severity || "unknown");
    }
}

function setupCheckForms() {
    document.querySelectorAll(".js-check-form").forEach(form => {
        form.addEventListener("submit", async event => {
            event.preventDefault();
            const button = form.querySelector("button");
            const originalText = button ? button.textContent : "";
            if (button) {
                button.disabled = true;
                button.textContent = "Testando...";
            }

            try {
                const res = await fetch(form.dataset.apiUrl, { method: "POST", cache: "no-store" });
                const data = await res.json();
                if (!res.ok || !data.ok) {
                    showToast(data.error || "Erro ao testar computador.", "error");
                    return;
                }

                updateCardFromApi(data.computador);
                updateDetailSummaryFromApi(data.computador);
                showToast(data.message || "Teste concluído.", "success");
                await refreshStatus();
            } catch (err) {
                console.error("Erro ao testar computador:", err);
                showToast("Erro ao testar computador.", "error");
            } finally {
                if (button) {
                    button.disabled = false;
                    button.textContent = originalText;
                }
            }
        });
    });
}

async function refreshStatus() {
    try {
        const query = window.location.search || "";
        const res = await fetch(`/api/status${query}`, { cache: "no-store" });
        const data = await res.json();

        for (const pc of data) {
            updateCardFromApi(pc);
        }

        applyDashboardTextFilter();
    } catch (err) {
        console.error("Erro ao atualizar status:", err);
    }
}

["filterCategoria", "filterSetor", "filterStatus", "filterTipoDispositivo", "filterOrdem"].forEach(id => {
    document.getElementById(id)?.addEventListener("change", updateWallboardFilteredLink);
});

setupFilter();
setupAutoSubmit();
setupCheckForms();
updateWallboardFilteredLink();
syncDashboardNavigationState();
applyDashboardTextFilter();
refreshStatus();
setInterval(refreshStatus, 10000);