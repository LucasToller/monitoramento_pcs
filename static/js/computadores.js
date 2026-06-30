const STATUS_ORDER = {
    critical: 0,
    warning: 1,
    unknown: 2,
    ok: 3,
    disabled: 4
};

const CRITICIDADE_ORDER = {
    "crítica": 0,
    "critica": 0,
    "alta": 1,
    "normal": 2,
    "baixa": 3,
    "": 4
};

let activeHeaderSort = null;

const COMPUTER_FILTER_PARAM_KEYS = ["q", "categoria", "setor", "status", "tipo_dispositivo", "ordem", "sort", "dir"];

function restoreComputerFiltersFromUrl() {
    const params = new URLSearchParams(window.location.search);
    const mapping = {
        q: "filterText",
        categoria: "filterCategoria",
        setor: "filterSetor",
        status: "filterStatus",
        tipo_dispositivo: "filterTipoDispositivo",
        ordem: "filterOrdem"
    };
    Object.entries(mapping).forEach(([param, id]) => {
        const element = document.getElementById(id);
        if (!element || !params.has(param)) return;
        element.value = params.get(param) || (param === "ordem" ? "problemas" : "");
    });
    const sortKey = params.get("sort");
    const direction = params.get("dir");
    if (sortKey && ["asc", "desc"].includes(direction || "")) {
        activeHeaderSort = { key: sortKey, direction };
    }
}

function currentComputerFilterParams() {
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
    if (ordem !== "problemas") params.set("ordem", ordem);
    if (activeHeaderSort) {
        params.set("sort", activeHeaderSort.key);
        params.set("dir", activeHeaderSort.direction);
    }
    return params;
}

function syncComputerListState() {
    const params = currentComputerFilterParams();
    const query = params.toString();
    const listUrl = `${window.location.pathname}${query ? `?${query}` : ""}`;
    window.history.replaceState(null, "", listUrl);

    document.querySelectorAll("[data-return-link='1']").forEach(link => {
        const url = new URL(link.href, window.location.origin);
        url.searchParams.set("return_to", listUrl);
        link.href = `${url.pathname}${url.search}${url.hash}`;
    });
}

function normalizeText(value) {
    return window.normalizeSearchText ? window.normalizeSearchText(value) : (value || "").toString().trim().toLowerCase();
}

function compareNatural(a, b) {
    return (a || "").toString().localeCompare((b || "").toString(), "pt-BR", {
        numeric: true,
        sensitivity: "base"
    });
}

function rowStatusRank(row) {
    return STATUS_ORDER[row.dataset.status || "unknown"] ?? 9;
}

function rowCriticidadeRank(row) {
    return CRITICIDADE_ORDER[normalizeText(row.dataset.criticidade)] ?? 5;
}

function getHeaderSortValue(row, key) {
    const values = {
        nome: row.dataset.nome || "",
        host: row.dataset.host || "",
        ip: row.dataset.ip || "",
        categoria: row.dataset.categoria || "",
        setor: row.dataset.setor || "",
        celula: row.dataset.celula || "",
        sistema: row.dataset.sistema || "",
        tipoDispositivo: row.dataset.tipoDispositivo || "",
        criticidade: row.dataset.criticidade || "",
        porta: row.dataset.porta || "",
        status: row.dataset.status || "",
        ultimoCheck: row.dataset.ultimoCheck || "",
        ativo: row.dataset.ativo || "0"
    };
    return values[key] ?? "";
}

function compareIpAddresses(a, b) {
    const parse = value => {
        const parts = value.split(".");
        if (parts.length !== 4 || parts.some(part => !/^\d{1,3}$/.test(part) || Number(part) > 255)) {
            return null;
        }
        return parts.map(part => Number(part));
    };

    const aParts = parse(a);
    const bParts = parse(b);
    if (!aParts || !bParts) return compareNatural(a, b);

    for (let index = 0; index < 4; index += 1) {
        const result = aParts[index] - bParts[index];
        if (result !== 0) return result;
    }
    return 0;
}

function compareHeaderRows(a, b, key, direction) {
    const aValue = getHeaderSortValue(a, key).trim();
    const bValue = getHeaderSortValue(b, key).trim();
    const aEmpty = aValue === "";
    const bEmpty = bValue === "";

    if (aEmpty || bEmpty) {
        if (aEmpty && bEmpty) return compareNatural(a.dataset.nome, b.dataset.nome);
        return aEmpty ? 1 : -1;
    }

    let result = 0;
    if (key === "status") {
        result = rowStatusRank(a) - rowStatusRank(b);
    } else if (key === "criticidade") {
        result = rowCriticidadeRank(a) - rowCriticidadeRank(b);
    } else if (key === "porta" || key === "ativo") {
        result = Number(aValue) - Number(bValue);
    } else if (key === "ip") {
        result = compareIpAddresses(aValue, bValue);
    } else {
        result = compareNatural(aValue, bValue);
    }

    if (result === 0) {
        result = compareNatural(a.dataset.nome, b.dataset.nome);
    }
    return direction === "desc" ? -result : result;
}

function updateHeaderSortIndicators() {
    document.querySelectorAll(".sortable-header-button").forEach(button => {
        const th = button.closest("th");
        const indicator = button.querySelector(".sort-indicator");
        const isActive = activeHeaderSort?.key === button.dataset.sortKey;
        const direction = isActive ? activeHeaderSort.direction : null;

        button.classList.toggle("is-active", isActive);
        if (indicator) indicator.textContent = direction === "asc" ? "▲" : direction === "desc" ? "▼" : "↕";
        if (th) th.setAttribute("aria-sort", direction === "asc" ? "ascending" : direction === "desc" ? "descending" : "none");
    });
}

function resetHeaderSort() {
    activeHeaderSort = null;
    updateHeaderSortIndicators();
}

function setupSortableHeaders() {
    document.querySelectorAll(".sortable-header-button").forEach(button => {
        button.addEventListener("click", () => {
            const key = button.dataset.sortKey;
            if (!key) return;

            if (activeHeaderSort?.key === key) {
                activeHeaderSort.direction = activeHeaderSort.direction === "asc" ? "desc" : "asc";
            } else {
                activeHeaderSort = { key, direction: "asc" };
            }

            updateHeaderSortIndicators();
            applyTableFilters();
        });
    });
    updateHeaderSortIndicators();
}

function sortTableRows() {
    const tbody = document.querySelector("#computadoresTable tbody");
    if (!tbody) return;

    const ordem = document.getElementById("filterOrdem")?.value || "problemas";
    const rows = Array.from(tbody.querySelectorAll("tr[data-computer-row='1']"));

    const getNome = row => normalizeText(row.dataset.nome);
    const getSetor = row => normalizeText(row.dataset.setor);
    const getCategoria = row => normalizeText(row.dataset.categoria);
    const getSistema = row => normalizeText(row.dataset.sistema);
    const getUltimoCheck = row => row.dataset.ultimoCheck || "";

    rows.sort((a, b) => {
        if (activeHeaderSort) {
            return compareHeaderRows(a, b, activeHeaderSort.key, activeHeaderSort.direction);
        }

        let result = 0;
        if (ordem === "criticos") {
            result = rowCriticidadeRank(a) - rowCriticidadeRank(b)
                || rowStatusRank(a) - rowStatusRank(b)
                || compareNatural(getSetor(a), getSetor(b))
                || compareNatural(getNome(a), getNome(b));
        } else if (ordem === "az") {
            result = compareNatural(getNome(a), getNome(b));
        } else if (ordem === "za") {
            result = compareNatural(getNome(b), getNome(a));
        } else if (ordem === "setor") {
            result = compareNatural(getSetor(a), getSetor(b))
                || rowStatusRank(a) - rowStatusRank(b)
                || compareNatural(getNome(a), getNome(b));
        } else if (ordem === "categoria") {
            result = compareNatural(getCategoria(a), getCategoria(b))
                || compareNatural(getSetor(a), getSetor(b))
                || rowStatusRank(a) - rowStatusRank(b)
                || compareNatural(getNome(a), getNome(b));
        } else if (ordem === "sistema") {
            result = compareNatural(getSistema(a), getSistema(b))
                || rowStatusRank(a) - rowStatusRank(b)
                || compareNatural(getNome(a), getNome(b));
        } else if (ordem === "check_recente") {
            result = getUltimoCheck(b).localeCompare(getUltimoCheck(a))
                || compareNatural(getNome(a), getNome(b));
        } else if (ordem === "check_antigo") {
            const aEmpty = getUltimoCheck(a) === "" ? 1 : 0;
            const bEmpty = getUltimoCheck(b) === "" ? 1 : 0;
            result = aEmpty - bEmpty
                || getUltimoCheck(a).localeCompare(getUltimoCheck(b))
                || compareNatural(getNome(a), getNome(b));
        } else {
            result = rowStatusRank(a) - rowStatusRank(b)
                || compareNatural(getSetor(a), getSetor(b))
                || compareNatural(getNome(a), getNome(b));
        }
        return result;
    });

    rows.forEach(row => tbody.appendChild(row));
}

function applyTableFilters() {
    sortTableRows();

    const text = document.getElementById("filterText")?.value || "";
    const status = document.getElementById("filterStatus")?.value || "";
    const setor = document.getElementById("filterSetor")?.value || "";
    const categoria = document.getElementById("filterCategoria")?.value || "";
    const tipoDispositivo = document.getElementById("filterTipoDispositivo")?.value || "";

    const counters = {
        total: 0,
        ok: 0,
        warning: 0,
        critical: 0,
        disabled: 0
    };

    document.querySelectorAll("#computadoresTable tbody tr[data-computer-row='1']").forEach(row => {
        const matchesText = window.matchesSearchText
            ? window.matchesSearchText(row.dataset.search || "", text)
            : (row.dataset.search || "").toLowerCase().includes(text.trim().toLowerCase());
        const matchesStatus = !status || row.dataset.status === status;
        const matchesSetor = !setor || normalizeText(row.dataset.setor) === setor;
        const matchesCategoria = !categoria || normalizeText(row.dataset.categoria) === categoria;
        const matchesTipoDispositivo = !tipoDispositivo || normalizeText(row.dataset.tipoDispositivo) === tipoDispositivo;
        const visible = matchesText && matchesStatus && matchesSetor && matchesCategoria && matchesTipoDispositivo;

        row.style.display = visible ? "" : "none";

        if (visible) {
            counters.total += 1;
            const rowStatus = row.dataset.status || "unknown";
            if (Object.prototype.hasOwnProperty.call(counters, rowStatus)) {
                counters[rowStatus] += 1;
            }
        }
    });

    updateSummaryCounters(counters);
    syncComputerListState();
}

function updateSummaryCounters(counters) {
    const setText = (id, value) => {
        const el = document.getElementById(id);
        if (el) el.textContent = String(value);
    };

    setText("summaryTotal", counters.total || 0);
    setText("summaryOk", counters.ok || 0);
    setText("summaryWarning", counters.warning || 0);
    setText("summaryCritical", counters.critical || 0);
    setText("summaryDisabled", counters.disabled || 0);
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

function setupCheckRows() {
    document.querySelectorAll(".js-check-row-form").forEach(form => {
        form.addEventListener("submit", async event => {
            event.preventDefault();
            const row = form.closest("tr");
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

                if (row) {
                    row.dataset.status = data.computador.severity || "unknown";
                    row.dataset.ultimoCheck = data.computador.ultimo_check || "";
                    const statusPill = row.querySelector(".status-pill");
                    if (statusPill) {
                        statusPill.className = `status-pill status-${data.computador.severity || "unknown"}`;
                        statusPill.textContent = data.computador.status_label || "Sem status";
                    }
                    const checkCell = row.querySelector(".ultimo-check-cell");
                    if (checkCell) checkCell.textContent = data.computador.ultimo_check || "-";
                }

                showToast(data.message || "Teste concluído.", "success");
                applyTableFilters();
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

function clearTableFilters() {
    const ids = ["filterText", "filterCategoria", "filterSetor", "filterStatus", "filterTipoDispositivo"];
    ids.forEach(id => {
        const el = document.getElementById(id);
        if (el) el.value = "";
    });

    const ordem = document.getElementById("filterOrdem");
    if (ordem) ordem.value = "problemas";

    resetHeaderSort();
    applyTableFilters();
    syncComputerExportFilters();
}

function syncComputerExportFilters() {
    const values = {
        q: document.getElementById("filterText")?.value?.trim() || "",
        categoria: document.getElementById("filterCategoria")?.value || "",
        setor: document.getElementById("filterSetor")?.value || "",
        status: document.getElementById("filterStatus")?.value || "",
        tipo_dispositivo: document.getElementById("filterTipoDispositivo")?.value || "",
        ordem: document.getElementById("filterOrdem")?.value || "problemas"
    };
    Object.entries(values).forEach(([key, value]) => {
        const input = document.querySelector(`[data-export-filter="${key}"]`);
        if (input) input.value = value;
    });
}

function setupComputerExport() {
    const form = document.getElementById("computerExportForm");
    const configNode = document.getElementById("computerExportConfig");
    if (!form || !configNode) return;

    let presets = {};
    try {
        presets = JSON.parse(configNode.textContent || "{}");
    } catch (error) {
        console.error("Configuração de exportação inválida:", error);
    }

    const checkboxes = Array.from(form.querySelectorAll('input[name="columns"]'));
    const count = document.getElementById("computerExportCount");

    const updateCount = () => {
        const total = checkboxes.filter(item => item.checked).length;
        if (count) count.textContent = `${total} coluna${total === 1 ? "" : "s"} selecionada${total === 1 ? "" : "s"}`;
    };

    const selectKeys = keys => {
        const selected = new Set(keys || []);
        checkboxes.forEach(item => { item.checked = selected.has(item.value); });
        updateCount();
    };

    form.querySelectorAll("[data-export-preset]").forEach(button => {
        button.addEventListener("click", event => {
            event.preventDefault();
            const preset = button.dataset.exportPreset;
            if (preset === "all") {
                checkboxes.forEach(item => { item.checked = true; });
                updateCount();
                return;
            }
            selectKeys(presets[preset] || []);
        });
    });

    checkboxes.forEach(item => item.addEventListener("change", updateCount));
    form.addEventListener("submit", event => {
        syncComputerExportFilters();
        const selected = checkboxes.filter(item => item.checked).length;
        if (!selected) {
            event.preventDefault();
            window.alert("Selecione ao menos uma coluna para exportar.");
        }
    });

    document.addEventListener("click", event => {
        const menu = document.getElementById("computerExportMenu");
        if (menu?.open && !menu.contains(event.target)) menu.removeAttribute("open");
    });

    syncComputerExportFilters();
    updateCount();
}

document.getElementById("filterText")?.addEventListener("input", applyTableFilters);
document.getElementById("filterCategoria")?.addEventListener("change", applyTableFilters);
document.getElementById("filterSetor")?.addEventListener("change", applyTableFilters);
document.getElementById("filterStatus")?.addEventListener("change", applyTableFilters);
document.getElementById("filterTipoDispositivo")?.addEventListener("change", applyTableFilters);
document.getElementById("filterOrdem")?.addEventListener("change", () => {
    resetHeaderSort();
    applyTableFilters();
});
document.getElementById("clearTableFilters")?.addEventListener("click", clearTableFilters);

["filterText", "filterCategoria", "filterSetor", "filterStatus", "filterTipoDispositivo", "filterOrdem"].forEach(id => {
    document.getElementById(id)?.addEventListener(id === "filterText" ? "input" : "change", syncComputerExportFilters);
});

restoreComputerFiltersFromUrl();
setupSortableHeaders();
setupCheckRows();
setupComputerExport();
applyTableFilters();
syncComputerExportFilters();