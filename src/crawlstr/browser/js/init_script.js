(() => {
    if (location.origin !== "https://ec.europa.eu") return;

    const listing = "/info/funding-tenders/opportunities/portal/screen/opportunities/calls-for-proposals";
    const primed = new WeakSet();

    document.addEventListener("click", event => {
        if (location.pathname !== listing || !event.isTrusted || !(event.target instanceof Element)) return;

        const button = event.target.closest("button");
        const paginator = button?.closest('eui-paginator nav[aria-label="Pagination"]');
        if (!paginator || primed.has(paginator)) return;

        const loadedPage = new URLSearchParams(location.search).get("pageNumber") ?? "1";
        const current = Array.from(paginator.querySelectorAll("button[aria-current]"))
            .find(option => option.textContent.trim() === loadedPage && !option.disabled);
        if (!current) return;

        // The portal ignores its first pagination event. Re-select the loaded
        // page before the real click so that event is harmless.
        primed.add(paginator);
        if (current !== button) current.click();
    }, { capture: true });
})();
