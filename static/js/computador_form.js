function onlyIpCharacters(value) {
    return value.replace(/[^0-9.]/g, "");
}

function normalizeDots(value) {
    return value
        .replace(/\.{2,}/g, ".")
        .replace(/^\./, "");
}

function setupIpMask() {
    const input = document.getElementById("ipInput");
    if (!input) return;

    input.addEventListener("input", () => {
        let value = onlyIpCharacters(input.value);
        value = normalizeDots(value);
        input.value = value.slice(0, 15);
    });

    input.addEventListener("blur", () => {
        input.value = input.value.replace(/\.$/, "");
    });
}

function setupHostNormalization() {
    const input = document.querySelector('input[name="host"]');
    if (!input) return;

    input.addEventListener("input", () => {
        input.value = input.value
            .replace(/\s+/g, "")
            .replace(/[^A-Za-z0-9._-]/g, "")
            .toUpperCase()
            .slice(0, 64);
    });
}

function setupPortValidation() {
    const input = document.getElementById("portaVncInput");
    if (!input) return;

    input.addEventListener("input", () => {
        input.value = input.value.replace(/[^0-9]/g, "").slice(0, 5);
    });

    input.addEventListener("blur", () => {
        if (!input.value) {
            input.value = "5900";
            return;
        }

        const port = Number(input.value);
        if (port < 1) input.value = "1";
        if (port > 65535) input.value = "65535";
    });
}


function setupSectorNormalization() {
    const input = document.getElementById("setorInput");
    if (!input) return;

    input.addEventListener("blur", () => {
        input.value = input.value.trim().replace(/\s{2,}/g, " ").slice(0, 60);
    });
}

function setupObservationCounter() {
    const input = document.getElementById("observacaoInput");
    const counter = document.getElementById("observacaoCounter");
    if (!input || !counter) return;

    const update = () => {
        counter.textContent = input.value.length.toString();
    };

    input.addEventListener("input", update);
    update();
}

function setupTrimOnSubmit() {
    const form = document.getElementById("computadorForm");
    if (!form) return;

    form.addEventListener("submit", () => {
        form.querySelectorAll("input[type='text'], input:not([type]), textarea").forEach(input => {
            input.value = input.value.trim().replace(/\s{2,}/g, " ");
        });
    });
}


function setupModoAcessoBehavior() {
    const modo = document.getElementById("modoAcessoInput");
    const host = document.querySelector('input[name="host"]');
    const ip = document.getElementById("ipInput");
    const hostHelp = document.getElementById("hostHelpText");
    const ipHelp = document.getElementById("ipHelpText");
    if (!modo || !host || !ip) return;

    const update = () => {
        host.required = false;
        ip.required = false;

        if (modo.value === "host") {
            host.required = true;
            if (hostHelp) hostHelp.textContent = "Obrigatório neste modo. Será usado para ping, teste da porta UltraVNC e acesso remoto.";
            if (ipHelp) ipHelp.textContent = "Opcional. Use apenas se quiser manter o IP como informação complementar.";
        } else if (modo.value === "ip") {
            ip.required = true;
            if (hostHelp) hostHelp.textContent = "Opcional. Use apenas se quiser manter o nome do PC como informação complementar.";
            if (ipHelp) ipHelp.textContent = "Obrigatório neste modo. Será usado para ping, teste da porta UltraVNC e acesso remoto.";
        } else {
            if (hostHelp) hostHelp.textContent = "Recomendado. No modo automático, o sistema usa Host/Nome do PC e, se estiver vazio, usa IP.";
            if (ipHelp) ipHelp.textContent = "Opcional, mas será usado automaticamente se o Host/Nome do PC estiver vazio.";
        }
    };

    modo.addEventListener("change", update);
    update();
}

setupIpMask();
setupHostNormalization();
setupPortValidation();
setupSectorNormalization();
setupObservationCounter();
setupTrimOnSubmit();
setupModoAcessoBehavior();

function setupCategoriaBehavior() {
    const categoria = document.getElementById("categoriaInput");
    const label = document.getElementById("celulaLabelText");
    const input = document.getElementById("celulaInput");
    const help = document.getElementById("celulaHelpText");
    if (!categoria || !label || !input || !help) return;

    const update = () => {
        if (categoria.value === "Produção") {
            label.textContent = "Célula";
            input.placeholder = "Ex: 590, 020 ou Corte 120";
            help.textContent = "Informe a célula, linha ou posto de produção. Máximo de 80 caracteres.";
        } else if (categoria.value === "Administrativo") {
            label.textContent = "Local";
            input.placeholder = "Ex: Sala de Reuniões, Portaria ou Administração";
            help.textContent = "Informe o local físico do computador. Máximo de 80 caracteres.";
        } else {
            label.textContent = "Local / Referência";
            input.placeholder = "Ex: Laboratório, TV Monitoramento ou Área comum";
            help.textContent = "Informe o local ou referência do equipamento. Máximo de 80 caracteres.";
        }
    };

    categoria.addEventListener("change", update);
    update();
}

setupCategoriaBehavior();

function setupComputerResponsibles() {
    const picker = document.getElementById("computerResponsiblePicker");
    const optionsContainer = document.getElementById("computerResponsibleOptions");
    const search = document.getElementById("computerResponsibleSearch");
    const count = document.getElementById("computerResponsibleCount");
    const summary = document.getElementById("computerResponsibleSummary");
    const selectedContainer = document.getElementById("computerResponsibleSelected");
    const empty = document.getElementById("computerResponsibleEmpty");
    const manualField = document.getElementById("computerResponsibleManualField");
    const manualInput = document.getElementById("responsavelInput");

    if (!optionsContainer || !count || !selectedContainer) return;

    const options = Array.from(optionsContainer.querySelectorAll(".computer-responsible-option"));
    const checkboxes = options
        .map(option => option.querySelector('input[name="responsaveis_ids"]'))
        .filter(Boolean);
    let previousSelectedCount = checkboxes.filter(input => input.checked).length;

    const renderSelected = () => {
        const selected = checkboxes.filter(input => input.checked);
        const total = selected.length;
        count.textContent = `${total} selecionado${total === 1 ? "" : "s"}`;
        if (summary) {
            summary.textContent = total
                ? `${total} ${total === 1 ? "responsável selecionado" : "responsáveis selecionados"}`
                : "Selecionar responsáveis cadastrados";
        }

        selectedContainer.replaceChildren();
        if (!total) {
            const message = document.createElement("span");
            message.className = "computer-responsible-selected-empty";
            message.textContent = "Nenhum responsável cadastrado selecionado.";
            selectedContainer.appendChild(message);
        } else {
            selected.forEach(input => {
                const chip = document.createElement("span");
                chip.className = "computer-responsible-chip";
                chip.textContent = input.dataset.responsibleName || "Usuário";
                selectedContainer.appendChild(chip);
            });
        }

        if (manualInput && manualField) {
            const hasRegisteredResponsibles = total > 0;
            if (!hasRegisteredResponsibles && previousSelectedCount > 0) {
                manualInput.value = "";
            }
            manualInput.disabled = hasRegisteredResponsibles;
            manualField.classList.toggle("is-disabled", hasRegisteredResponsibles);
        }
        previousSelectedCount = total;
    };

    const applyFilter = () => {
        const query = search?.value || "";
        let visible = 0;

        options.forEach(option => {
            const searchable = option.dataset.search || "";
            const show = window.matchesSearchText
                ? window.matchesSearchText(searchable, query)
                : !query || searchable.toLocaleLowerCase("pt-BR").includes(query.trim().toLocaleLowerCase("pt-BR"));
            option.hidden = !show;
            if (show) visible += 1;
        });

        if (empty) empty.hidden = visible > 0;
    };

    checkboxes.forEach(input => input.addEventListener("change", renderSelected));
    search?.addEventListener("input", applyFilter);

    picker?.addEventListener("toggle", () => {
        if (picker.open) {
            window.setTimeout(() => search?.focus(), 0);
        }
    });

    renderSelected();
    applyFilter();
}

setupComputerResponsibles();