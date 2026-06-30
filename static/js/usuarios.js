function normalizarTexto(valor) {
    return window.normalizeSearchText ? window.normalizeSearchText(valor) : (valor || "").toString().trim().toLowerCase();
}

const usuariosFiltros = {
    q: "usuariosSearch",
    tipo: "usuariosTipo",
    perfil: "usuariosPerfil",
    status: "usuariosStatus",
    grupo: "usuariosGrupo",
    origem: "usuariosOrigem",
    vinculo: "usuariosVinculo",
};

function restoreUsuariosFiltersFromUrl() {
    const params = new URLSearchParams(window.location.search);
    Object.entries(usuariosFiltros).forEach(([key, id]) => {
        const element = document.getElementById(id);
        if (element) element.value = params.get(key) || "";
    });
}

function currentUsuariosListUrl() {
    const params = new URLSearchParams();
    Object.entries(usuariosFiltros).forEach(([key, id]) => {
        const value = document.getElementById(id)?.value?.trim() || "";
        if (value) params.set(key, value);
    });
    const query = params.toString();
    return `${window.location.pathname}${query ? `?${query}` : ""}`;
}

function syncUsuariosNavigationState() {
    const listUrl = currentUsuariosListUrl();
    window.history.replaceState(null, "", listUrl);

    document.querySelectorAll("[data-user-return-link='1']").forEach(link => {
        const url = new URL(link.href, window.location.origin);
        url.searchParams.set("return_to", listUrl);
        link.href = `${url.pathname}${url.search}${url.hash}`;
    });

    document.querySelectorAll(".usuario-row form[action*='/excluir']").forEach(form => {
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

function atualizarResumoUsuarios(rows) {
    const counters = {
        total: 0,
        ativos: 0,
        admins: 0,
        visualizadores: 0,
        sistema: 0,
        computador: 0,
        vinculosComputadores: 0,
        vinculosGrupos: 0,
        desativados: 0,
    };

    rows.forEach(row => {
        if (row.hidden) return;
        counters.total += 1;
        const active = row.dataset.userActive === "1";
        const type = row.dataset.userType || "sistema";
        const profile = row.dataset.userProfile || "";
        if (active) counters.ativos += 1;
        else counters.desativados += 1;
        if (type === "sistema") counters.sistema += 1;
        if (type === "computador") counters.computador += 1;
        if (type === "sistema" && profile === "admin") counters.admins += 1;
        if (type === "sistema" && profile === "visualizador") counters.visualizadores += 1;
        counters.vinculosComputadores += Number.parseInt(row.dataset.userComputerCount || "0", 10) || 0;
        counters.vinculosGrupos += Number.parseInt(row.dataset.userGroupCount || "0", 10) || 0;
    });

    const map = {
        usuariosResumoTotal: counters.total,
        usuariosResumoAtivos: counters.ativos,
        usuariosResumoAdmins: counters.admins,
        usuariosResumoVisualizadores: counters.visualizadores,
        usuariosResumoSistema: counters.sistema,
        usuariosResumoComputador: counters.computador,
        usuariosResumoVinculosComputadores: counters.vinculosComputadores,
        usuariosResumoVinculosGrupos: counters.vinculosGrupos,
        usuariosResumoDesativados: counters.desativados,
    };
    Object.entries(map).forEach(([id, value]) => {
        const element = document.getElementById(id);
        if (element) element.textContent = String(value);
    });
}

function setupUsuariosFilters() {
    const result = document.getElementById("usuariosResultado");
    const emptyRow = document.getElementById("usuariosSemResultado");
    const rows = Array.from(document.querySelectorAll(".usuario-row"));

    restoreUsuariosFiltersFromUrl();

    const applyFilters = () => {
        const query = normalizarTexto(document.getElementById("usuariosSearch")?.value || "");
        const tipo = document.getElementById("usuariosTipo")?.value || "";
        const perfil = document.getElementById("usuariosPerfil")?.value || "";
        const status = document.getElementById("usuariosStatus")?.value || "";
        const grupo = document.getElementById("usuariosGrupo")?.value || "";
        const origem = normalizarTexto(document.getElementById("usuariosOrigem")?.value || "");
        const vinculo = document.getElementById("usuariosVinculo")?.value || "";
        let visibleCount = 0;

        rows.forEach(row => {
            const groupIds = (row.dataset.userGroups || "").split("|").filter(Boolean);
            const computerCount = Number.parseInt(row.dataset.userComputerCount || "0", 10) || 0;
            const matchesGroup = !grupo
                || (grupo === "sem" ? groupIds.length === 0 : groupIds.includes(grupo));
            const matchesLink = !vinculo
                || (vinculo === "com" ? computerCount > 0 : computerCount === 0);
            const visible = ((window.matchesSearchText
                ? window.matchesSearchText(row.dataset.userSearch || "", query)
                : !query || normalizarTexto(row.dataset.userSearch).includes(query)))
                && (!tipo || row.dataset.userType === tipo)
                && (!perfil || row.dataset.userProfile === perfil)
                && (!status || row.dataset.userActive === status)
                && matchesGroup
                && (!origem || normalizarTexto(row.dataset.userOrigin) === origem)
                && matchesLink;

            row.hidden = !visible;
            if (visible) visibleCount += 1;
        });

        if (result) result.innerHTML = `Exibindo <strong>${visibleCount}</strong> usuário(s).`;
        if (emptyRow) emptyRow.hidden = visibleCount !== 0;
        atualizarResumoUsuarios(rows);
        syncUsuariosNavigationState();
        syncUsuariosExport();
    };

    Object.values(usuariosFiltros).forEach(id => {
        const element = document.getElementById(id);
        element?.addEventListener(element.tagName === "INPUT" ? "input" : "change", applyFilters);
    });
    document.getElementById("usuariosLimpar")?.addEventListener("click", () => {
        Object.values(usuariosFiltros).forEach(id => {
            const element = document.getElementById(id);
            if (element) element.value = "";
        });
        applyFilters();
    });

    applyFilters();
}

function syncUsuariosExport() {
    const map = {
        userExportQ: "usuariosSearch",
        userExportTipo: "usuariosTipo",
        userExportPerfil: "usuariosPerfil",
        userExportStatus: "usuariosStatus",
        userExportGrupo: "usuariosGrupo",
        userExportOrigem: "usuariosOrigem",
        userExportVinculo: "usuariosVinculo",
    };
    Object.entries(map).forEach(([targetId, sourceId]) => {
        const target = document.getElementById(targetId);
        const source = document.getElementById(sourceId);
        if (target) target.value = source?.value?.trim() || "";
    });
}

function setupUsuariosExport() {
    const form = document.getElementById("userExportForm");
    if (!form) return;
    form.addEventListener("submit", syncUsuariosExport);
    document.addEventListener("click", event => {
        const menu = document.getElementById("userExportMenu");
        if (menu?.open && !menu.contains(event.target)) menu.removeAttribute("open");
    });
    syncUsuariosExport();
}

setupUsuariosExport();
setupUsuariosFilters();