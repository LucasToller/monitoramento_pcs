(function () {
    const typeSelect = document.getElementById("alertProblemType");
    const thresholdField = document.getElementById("alertThresholdField");
    const thresholdInput = thresholdField?.querySelector('input[name="limite_valor"]');
    const thresholdHelp = document.getElementById("alertThresholdHelp");

    function syncThreshold() {
        if (!typeSelect || !thresholdField || !thresholdInput || !thresholdHelp) return;
        const type = typeSelect.value;
        const usesThreshold = type !== "computador_critico_offline";
        thresholdField.hidden = !usesThreshold;
        thresholdInput.disabled = !usesThreshold;
        thresholdInput.required = usesThreshold;
        if (type === "perda_pacotes_elevada") {
            thresholdInput.max = "100";
            thresholdHelp.textContent = "Percentual de perda que confirma a condição na janela.";
            if (!thresholdInput.value || Number(thresholdInput.value) > 100) thresholdInput.value = "30";
        } else if (type === "latencia_elevada") {
            thresholdInput.max = "10000";
            thresholdHelp.textContent = "Latência limite em milissegundos.";
            if (!thresholdInput.value) thresholdInput.value = "150";
        }
    }

    function checkboxesFor(name) {
        return Array.from(document.querySelectorAll(`input[type="checkbox"][name="${name}"]`));
    }

    function updateCount(name) {
        const checkboxes = checkboxesFor(name);
        const target = document.querySelector(`[data-alert-count="${name}"]`);
        if (!target) return;
        const selected = checkboxes.filter((checkbox) => checkbox.checked).length;
        target.textContent = selected
            ? `${selected} de ${checkboxes.length} selecionado(s).`
            : `Nenhum selecionado: a regra considerará todos os valores deste filtro.`;
    }

    document.querySelectorAll("[data-alert-select]").forEach((button) => {
        button.addEventListener("click", () => {
            const name = button.dataset.alertSelect;
            const shouldCheck = button.dataset.action === "all";
            checkboxesFor(name).forEach((checkbox) => {
                checkbox.checked = shouldCheck;
            });
            updateCount(name);
        });
    });

    ["criticidades", "categorias", "setores", "dias_semana"].forEach((name) => {
        checkboxesFor(name).forEach((checkbox) => {
            checkbox.addEventListener("change", () => updateCount(name));
        });
        updateCount(name);
    });

    typeSelect?.addEventListener("change", syncThreshold);
    syncThreshold();
})();