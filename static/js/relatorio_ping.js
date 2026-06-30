function setupPingReportFilters() {
    const form = document.getElementById("pingReportFilters");
    if (!form) return;

    const search = form.querySelector('input[name="q"]');
    window.setupAutoSubmitSearch?.({ form, input: search, delay: 800 });

    form.querySelectorAll('select, input[type="datetime-local"]').forEach(field => {
        field.addEventListener("change", () => form.requestSubmit());
    });
}

setupPingReportFilters();