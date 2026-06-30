function normalizeGroupValue(value) {
    return window.normalizeSearchText ? window.normalizeSearchText(value) : (value || "").toString().trim().toLowerCase();
}

function checkedValues(name) {
    return new Set(
        Array.from(document.querySelectorAll(`input[name="${name}"]:checked`))
            .map(input => normalizeGroupValue(input.value))
    );
}

function syncDefaultSelect(selectId, checkboxName) {
    const select = document.getElementById(selectId);
    if (!select) return;
    const allowed = checkedValues(checkboxName);
    Array.from(select.options).forEach(option => {
        if (!option.value) return;
        option.disabled = !allowed.has(normalizeGroupValue(option.value));
    });
    if (select.value && !allowed.has(normalizeGroupValue(select.value))) {
        select.value = "";
    }
}

function defaultSectorInputs() {
    return Array.from(document.querySelectorAll('input[name="filtro_setores"]'));
}

function updateDefaultSectorSummary() {
    const allowedInputs = defaultSectorInputs().filter(input => !input.disabled);
    const inputs = allowedInputs.filter(input => input.checked);
    const summary = document.getElementById("grupoSetoresPadraoResumo");
    const count = document.getElementById("grupoSetoresPadraoCount");
    if (summary) {
        if (!allowedInputs.length) {
            summary.textContent = "Nenhum setor liberado";
        } else if (!inputs.length) {
            summary.textContent = "Todos os setores liberados";
        } else if (inputs.length === 1) {
            summary.textContent = inputs[0].value;
        } else if (inputs.length === 2) {
            summary.textContent = inputs.map(input => input.value).join(" + ");
        } else {
            summary.textContent = `${inputs.length} setores selecionados`;
        }
    }
    if (count) count.textContent = `${inputs.length} selecionado(s)`;
}

function syncDefaultSectorOptions() {
    const allowed = checkedValues("setores");
    defaultSectorInputs().forEach(input => {
        const option = input.closest("[data-default-sector-option]");
        const isAllowed = allowed.has(normalizeGroupValue(input.value));
        input.disabled = !isAllowed;
        if (!isAllowed) input.checked = false;
        if (option) option.hidden = !isAllowed;
    });
    updateDefaultSectorSummary();
    filterDefaultSectorOptions();
}

function filterDefaultSectorOptions() {
    const search = normalizeGroupValue(document.getElementById("grupoSetoresPadraoBusca")?.value);
    document.querySelectorAll("[data-default-sector-option]").forEach(option => {
        const input = option.querySelector('input[name="filtro_setores"]');
        if (!input || input.disabled) {
            option.hidden = true;
            return;
        }
        option.hidden = Boolean(search) && !(window.matchesSearchText
            ? window.matchesSearchText(input.value, search)
            : normalizeGroupValue(input.value).includes(search));
    });
}

function setupDefaultSectorPicker() {
    const details = document.getElementById("grupoSetoresPadrao");
    if (!details) return;

    defaultSectorInputs().forEach(input => {
        input.addEventListener("change", updateDefaultSectorSummary);
    });
    document.getElementById("grupoSetoresPadraoBusca")?.addEventListener("input", filterDefaultSectorOptions);
    details.querySelector("[data-default-sector-select-all]")?.addEventListener("click", () => {
        defaultSectorInputs().forEach(input => {
            if (!input.disabled) input.checked = true;
        });
        updateDefaultSectorSummary();
    });
    details.querySelector("[data-default-sector-clear]")?.addEventListener("click", () => {
        defaultSectorInputs().forEach(input => {
            input.checked = false;
        });
        updateDefaultSectorSummary();
    });
    details.querySelector("[data-default-sector-apply]")?.addEventListener("click", () => {
        details.open = false;
    });
    document.addEventListener("click", event => {
        if (details.open && !details.contains(event.target)) details.open = false;
    });
}

function syncModeDefault() {
    const allowedSelect = document.getElementById("grupoModosPermitidos");
    const defaultSelect = document.getElementById("grupoModoPadrao");
    if (!allowedSelect || !defaultSelect) return;

    const access = allowedSelect.value || "compacto";
    const compactOption = defaultSelect.querySelector('option[value="compacto"]');
    const liveOption = defaultSelect.querySelector('option[value="vnc"]');
    if (compactOption) compactOption.disabled = access === "vnc";
    if (liveOption) liveOption.disabled = access === "compacto";

    if (access === "compacto") defaultSelect.value = "compacto";
    if (access === "vnc") defaultSelect.value = "vnc";
}

function updateSelectionCount(name, elementId, singular, plural) {
    const element = document.getElementById(elementId);
    if (!element) return;
    const total = document.querySelectorAll(`input[name="${name}"]:checked`).length;
    element.innerHTML = `<strong>${total}</strong> ${total === 1 ? singular : plural} selecionado${total === 1 ? "" : "s"}.`;
}

function syncGroupFormPermissions() {
    syncDefaultSelect("grupoCategoriaPadrao", "categorias");
    syncDefaultSectorOptions();
    syncModeDefault();
    updateSelectionCount("categorias", "grupoCategoriasCount", "categoria", "categorias");
    updateSelectionCount("setores", "grupoSetoresCount", "setor", "setores");
}

function setupGroupSelectionActions() {
    document.querySelectorAll("[data-group-select]").forEach(button => {
        button.addEventListener("click", () => {
            const name = button.dataset.groupSelect;
            const checked = button.dataset.action === "all";
            document.querySelectorAll(`input[name="${name}"]`).forEach(input => {
                input.checked = checked;
            });
            syncGroupFormPermissions();
        });
    });
}

function setupGroupForm() {
    document.querySelectorAll('input[name="categorias"], input[name="setores"]').forEach(input => {
        input.addEventListener("change", syncGroupFormPermissions);
    });
    document.getElementById("grupoModosPermitidos")?.addEventListener("change", syncGroupFormPermissions);
    setupGroupSelectionActions();
    setupDefaultSectorPicker();
    syncGroupFormPermissions();
    filterDefaultSectorOptions();
}

setupGroupForm();