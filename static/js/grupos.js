function normalizeGroupsText(value) {
    return window.normalizeSearchText ? window.normalizeSearchText(value) : (value || "").toString().trim().toLowerCase();
}

const groupFilterIds = {
    q: "gruposSearch",
    status: "gruposStatus",
    categoria: "gruposCategoria",
    setor: "gruposSetor",
    modo: "gruposModo",
    vinculo: "gruposVinculo",
};

function restoreGroupFilters() {
    const params = new URLSearchParams(window.location.search);
    Object.entries(groupFilterIds).forEach(([key, id]) => {
        const element = document.getElementById(id);
        if (element) element.value = params.get(key) || "";
    });
}

function syncGroupFilterUrl() {
    const params = new URLSearchParams();
    Object.entries(groupFilterIds).forEach(([key, id]) => {
        const value = document.getElementById(id)?.value?.trim() || "";
        if (value) params.set(key, value);
    });
    const query = params.toString();
    const listUrl = `${window.location.pathname}${query ? `?${query}` : ""}`;
    window.history.replaceState(null, "", listUrl);

    document.querySelectorAll("[data-group-return-link='1']").forEach(link => {
        const url = new URL(link.href, window.location.origin);
        url.searchParams.set("return_to", listUrl);
        link.href = `${url.pathname}${url.search}${url.hash}`;
    });

    document.querySelectorAll(".grupo-row form[action*='/excluir']").forEach(form => {
        let input = form.querySelector('input[name="return_to"]');
        if (!input) {
            input = document.createElement("input");
            input.type = "hidden";
            input.name = "return_to";
            form.appendChild(input);
        }
        input.value = listUrl;
    });
}

function updateGroupSummary(rows) {
    let total = 0;
    let active = 0;
    let live = 0;
    let links = 0;
    rows.forEach(row => {
        if (row.hidden) return;
        total += 1;
        if (row.dataset.groupActive === "1") active += 1;
        if (["vnc", "ambos"].includes(row.dataset.groupMode || "")) live += 1;
        links += Number.parseInt(row.dataset.groupUserCount || "0", 10) || 0;
    });
    const values = {
        gruposResumoTotal: total,
        gruposResumoAtivos: active,
        gruposResumoVnc: live,
        gruposResumoVinculos: links,
    };
    Object.entries(values).forEach(([id, value]) => {
        const element = document.getElementById(id);
        if (element) element.textContent = String(value);
    });
}

function setupGroupFilters() {
    const rows = Array.from(document.querySelectorAll(".grupo-row"));
    const result = document.getElementById("gruposResultado");
    const empty = document.getElementById("gruposSemResultado");
    restoreGroupFilters();

    const apply = () => {
        const query = normalizeGroupsText(document.getElementById("gruposSearch")?.value || "");
        const status = document.getElementById("gruposStatus")?.value || "";
        const category = normalizeGroupsText(document.getElementById("gruposCategoria")?.value || "");
        const sector = normalizeGroupsText(document.getElementById("gruposSetor")?.value || "");
        const mode = document.getElementById("gruposModo")?.value || "";
        const link = document.getElementById("gruposVinculo")?.value || "";
        let visible = 0;

        rows.forEach(row => {
            const userCount = Number.parseInt(row.dataset.groupUserCount || "0", 10) || 0;
            const matches = ((window.matchesSearchText
                ? window.matchesSearchText(row.dataset.groupSearch || "", query)
                : !query || normalizeGroupsText(row.dataset.groupSearch).includes(query)))
                && (!status || row.dataset.groupActive === status)
                && (!category || normalizeGroupsText(row.dataset.groupCategories).split("|").includes(category))
                && (!sector || normalizeGroupsText(row.dataset.groupSectors).split("|").includes(sector))
                && (!mode || row.dataset.groupMode === mode)
                && (!link || (link === "com" ? userCount > 0 : userCount === 0));
            row.hidden = !matches;
            if (matches) visible += 1;
        });

        if (result) result.innerHTML = `Exibindo <strong>${visible}</strong> grupo(s).`;
        if (empty) empty.hidden = visible !== 0;
        updateGroupSummary(rows);
        syncGroupFilterUrl();
    };

    Object.values(groupFilterIds).forEach(id => {
        const element = document.getElementById(id);
        element?.addEventListener(element.tagName === "INPUT" ? "input" : "change", apply);
    });
    document.getElementById("gruposLimpar")?.addEventListener("click", () => {
        Object.values(groupFilterIds).forEach(id => {
            const element = document.getElementById(id);
            if (element) element.value = "";
        });
        apply();
    });

    apply();
}

setupGroupFilters();