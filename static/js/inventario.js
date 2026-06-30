(() => {
    const scheduleList = document.getElementById("inventoryScheduleList");
    const schedulesJson = document.getElementById("inventorySchedulesJson");
    const addScheduleButton = document.getElementById("inventoryAddSchedule");
    const settingsForm = document.getElementById("inventorySettingsForm");

    const relabelSchedules = () => {
        if (!scheduleList) return;
        scheduleList.querySelectorAll(".inventory-schedule-row").forEach((row, index) => {
            const label = row.querySelector(".inventory-schedule-label");
            if (label) label.textContent = `Horário ${index + 1}`;
            const removeButton = row.querySelector(".inventory-schedule-remove");
            if (removeButton) {
                removeButton.disabled = scheduleList.children.length <= 1;
            }
        });
    };

    const syncSchedules = () => {
        if (!scheduleList || !schedulesJson) return;
        const schedules = Array.from(scheduleList.querySelectorAll(".inventory-schedule-row")).map((row) => ({
            hora: row.querySelector(".inventory-schedule-time")?.value || "",
            ativo: Boolean(row.querySelector(".inventory-schedule-active")?.checked),
        }));
        schedulesJson.value = JSON.stringify(schedules);
    };

    const createScheduleRow = (time = "17:30", enabled = false) => {
        const row = document.createElement("div");
        row.className = "inventory-schedule-row";

        const enabledLabel = document.createElement("label");
        enabledLabel.className = "check inventory-schedule-enabled";
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.className = "inventory-schedule-active";
        checkbox.checked = enabled;
        enabledLabel.append(checkbox, document.createTextNode(" Ativo"));

        const timeLabel = document.createElement("label");
        timeLabel.className = "inventory-time-control";
        const title = document.createElement("span");
        title.className = "inventory-schedule-label";
        const input = document.createElement("input");
        input.type = "time";
        input.className = "inventory-schedule-time";
        input.value = time;
        input.required = true;
        timeLabel.append(title, input);

        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "button ghost inventory-schedule-remove";
        remove.title = "Remover horário";
        remove.textContent = "Remover";

        row.append(enabledLabel, timeLabel, remove);
        return row;
    };

    if (scheduleList) {
        scheduleList.addEventListener("click", (event) => {
            const removeButton = event.target.closest(".inventory-schedule-remove");
            if (!removeButton) return;
            if (scheduleList.children.length <= 1) return;
            removeButton.closest(".inventory-schedule-row")?.remove();
            relabelSchedules();
            syncSchedules();
        });
        scheduleList.addEventListener("change", syncSchedules);
        scheduleList.addEventListener("input", syncSchedules);
        relabelSchedules();
        syncSchedules();
    }

    addScheduleButton?.addEventListener("click", () => {
        scheduleList?.appendChild(createScheduleRow());
        relabelSchedules();
        syncSchedules();
    });
    settingsForm?.addEventListener("submit", syncSchedules);

    const statusNode = document.getElementById("inventoryLiveStatus");
    if (!statusNode) return;

    const endpoint = statusNode.dataset.statusUrl;
    let signature = statusNode.dataset.signature || "empty";
    const activeId = statusNode.dataset.activeId || "";
    if (!endpoint) return;

    const itemLabels = {
        pendente: "Pendente",
        em_execucao: "Coletando",
        concluido: "Concluído",
        falha: "Falha",
    };

    const setText = (id, value) => {
        const node = document.getElementById(id);
        if (node) node.textContent = value;
    };

    const renderItems = (items) => {
        const body = document.getElementById("inventoryLiveItems");
        if (!body) return;
        body.replaceChildren();
        if (!Array.isArray(items) || items.length === 0) {
            const row = document.createElement("tr");
            row.className = "inventory-live-empty";
            const cell = document.createElement("td");
            cell.colSpan = 3;
            cell.textContent = "Preparando a lista de computadores...";
            row.appendChild(cell);
            body.appendChild(row);
            return;
        }

        items.forEach((item) => {
            const row = document.createElement("tr");
            row.dataset.status = item.status || "pendente";

            const computerCell = document.createElement("td");
            computerCell.textContent = item.computador || "—";

            const statusCell = document.createElement("td");
            const badge = document.createElement("span");
            badge.className = `inventory-item-status ${item.status || "pendente"}`;
            badge.textContent = itemLabels[item.status] || item.status || "Pendente";
            statusCell.appendChild(badge);

            const detailCell = document.createElement("td");
            detailCell.textContent = item.mensagem || item.categoria || "Aguardando coleta.";

            row.append(computerCell, statusCell, detailCell);
            body.appendChild(row);
        });
    };

    const updateLiveStatus = (active, items) => {
        const total = Number(active.total_alvos || 0);
        const successes = Number(active.coleta_sucessos || 0);
        const failures = Number(active.coleta_falhas || 0);
        const completed = Number(active.concluidos || successes + failures);
        const percentage = Number(active.percentual || 0);

        setText("inventoryLiveMessage", active.mensagem || "Coleta em andamento.");
        setText("inventoryProgressText", `${completed}/${total} computadores`);
        setText("inventoryProgressPercent", `${percentage.toFixed(1)}%`);
        setText("inventorySuccessCount", String(successes));
        setText("inventoryFailureCount", String(failures));
        setText("inventoryPendingCount", String(Math.max(total - completed, 0)));

        const bar = document.getElementById("inventoryProgressBar");
        if (bar) bar.style.width = `${Math.min(Math.max(percentage, 0), 100)}%`;

        const cancelButton = document.getElementById("inventoryCancelButton");
        if (cancelButton && active.status === "cancelamento_solicitado") {
            cancelButton.disabled = true;
            cancelButton.textContent = "Cancelamento solicitado";
        }
        renderItems(items);
    };

    const poll = async () => {
        try {
            const response = await fetch(endpoint, {
                headers: { Accept: "application/json" },
                cache: "no-store",
            });
            if (!response.ok) return;
            const data = await response.json();

            if (data.active) {
                if (!activeId || String(data.active.id) !== String(activeId)) {
                    window.location.reload();
                    return;
                }
                updateLiveStatus(data.active, data.items);
            } else if (activeId) {
                window.location.reload();
                return;
            } else if (data.signature && data.signature !== signature) {
                window.location.reload();
                return;
            }
            signature = data.signature || signature;
        } catch (_) {
            // Uma falha temporária na consulta não interrompe a coleta em execução.
        }
    };

    window.setInterval(poll, 2000);
    if (activeId) poll();
})();
(() => {
    const form = document.getElementById("inventoryHistoryForm");
    const selectAll = document.getElementById("inventoryHistorySelectAll");
    const deleteSelected = document.getElementById("inventoryDeleteSelected");
    if (!form || !selectAll || !deleteSelected) return;

    const enabledCheckboxes = () => Array.from(form.querySelectorAll(".inventory-history-checkbox:not(:disabled)"));
    const sync = () => {
        const checkboxes = enabledCheckboxes();
        const selected = checkboxes.filter((item) => item.checked);
        deleteSelected.disabled = selected.length === 0;
        selectAll.checked = checkboxes.length > 0 && selected.length === checkboxes.length;
        selectAll.indeterminate = selected.length > 0 && selected.length < checkboxes.length;
    };

    selectAll.addEventListener("change", () => {
        enabledCheckboxes().forEach((item) => {
            item.checked = selectAll.checked;
        });
        sync();
    });
    form.addEventListener("change", (event) => {
        if (event.target.matches(".inventory-history-checkbox")) sync();
    });
    form.addEventListener("submit", (event) => {
        const submitter = event.submitter;
        const scope = submitter?.value || "selecionados";
        const selectedCount = enabledCheckboxes().filter((item) => item.checked).length;
        const message = scope === "todos"
            ? "Excluir todo o histórico finalizado do Inventário TI? As planilhas e TXTs gerados serão preservados."
            : `Excluir ${selectedCount} execução(ões) selecionada(s) do histórico?`;
        if (!window.confirm(message)) event.preventDefault();
    });
    sync();
})();