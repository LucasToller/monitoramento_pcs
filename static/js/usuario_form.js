function setupUsuarioTipoForm() {
    const select = document.getElementById("tipoUsuarioSelect");
    const form = document.getElementById("usuarioForm");
    if (!select || !form) return;

    const systemFields = Array.from(form.querySelectorAll(".system-user-field"));
    const computerFields = Array.from(form.querySelectorAll(".computer-user-field"));
    const passwordInput = form.querySelector('input[name="password"]');
    const forcePasswordChangeInput = document.getElementById("forcePasswordChangeInput");
    const profileSelect = document.getElementById("perfilUsuarioSelect");
    const viewerGroupFields = Array.from(form.querySelectorAll(".viewer-group-field"));

    const update = () => {
        const isComputer = select.value === "computador";
        const isViewer = !isComputer && profileSelect?.value === "visualizador";

        systemFields.forEach(field => {
            field.hidden = isComputer;
        });

        computerFields.forEach(field => {
            field.hidden = !isComputer;
        });

        viewerGroupFields.forEach(field => {
            field.hidden = !isViewer;
        });

        if (passwordInput) {
            const isNewUser = !form.dataset.editing || form.dataset.editing === "0";
            passwordInput.required = !isComputer && isNewUser;
        }

        if (forcePasswordChangeInput) {
            forcePasswordChangeInput.disabled = isComputer;
            if (isComputer) {
                forcePasswordChangeInput.checked = false;
            } else if (!form.dataset.editing || form.dataset.editing === "0" || passwordInput?.value) {
                forcePasswordChangeInput.checked = true;
            }
        }
    };

    passwordInput?.addEventListener("input", () => {
        if (passwordInput.value && select.value === "sistema" && forcePasswordChangeInput) {
            forcePasswordChangeInput.checked = true;
        }
    });

    select.addEventListener("change", update);
    profileSelect?.addEventListener("change", update);
    update();
}

setupUsuarioTipoForm();
function setupUserComputerPicker() {
    const picker = document.getElementById("userComputerPicker");
    const container = document.getElementById("userComputerOptions");
    const search = document.getElementById("userComputerSearch");
    const count = document.getElementById("userComputerCount");
    const summary = document.getElementById("userComputerSummary");
    const selectedContainer = document.getElementById("userComputerSelected");
    const empty = document.getElementById("userComputerEmpty");
    if (!container || !count || !selectedContainer) return;

    const options = Array.from(container.querySelectorAll(".computer-responsible-option"));
    const checkboxes = options.map(option => option.querySelector('input[name="computadores_ids"]')).filter(Boolean);

    const renderSelected = () => {
        const selected = checkboxes.filter(input => input.checked);
        const total = selected.length;
        count.textContent = `${total} selecionado${total === 1 ? "" : "s"}`;
        if (summary) summary.textContent = total ? `${total} computador${total === 1 ? "" : "es"} selecionado${total === 1 ? "" : "s"}` : "Selecionar computadores cadastrados";
        selectedContainer.replaceChildren();
        if (!total) {
            const message = document.createElement("span");
            message.className = "computer-responsible-selected-empty";
            message.textContent = "Nenhum computador selecionado.";
            selectedContainer.appendChild(message);
            return;
        }
        selected.forEach(input => {
            const chip = document.createElement("span");
            chip.className = "computer-responsible-chip";
            chip.textContent = input.dataset.computerName || "Computador";
            selectedContainer.appendChild(chip);
        });
    };

    const applyFilter = () => {
        const query = search?.value || "";
        let visible = 0;
        options.forEach(option => {
            const show = window.matchesSearchText
                ? window.matchesSearchText(option.dataset.search || "", query)
                : !query || (option.dataset.search || "").toLocaleLowerCase("pt-BR").includes(query.trim().toLocaleLowerCase("pt-BR"));
            option.hidden = !show;
            if (show) visible += 1;
        });
        if (empty) empty.hidden = visible > 0;
    };

    checkboxes.forEach(input => input.addEventListener("change", renderSelected));
    search?.addEventListener("input", applyFilter);
    picker?.addEventListener("toggle", () => { if (picker.open) window.setTimeout(() => search?.focus(), 0); });
    renderSelected();
    applyFilter();
}

setupUserComputerPicker();