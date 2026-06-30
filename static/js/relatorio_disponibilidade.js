function setupAvailabilityReportFilters() {
    const form = document.getElementById("availabilityReportFilters");
    if (!form) return;

    const search = form.querySelector('input[name="q"]');
    window.setupAutoSubmitSearch?.({ form, input: search, delay: 800 });

    form.querySelectorAll('select, input[type="datetime-local"]').forEach(field => {
        field.addEventListener("change", () => form.requestSubmit());
    });
}

setupAvailabilityReportFilters();