elements => {
    const canonicalHref = link => {
        const href = link.href;
        if (typeof href !== 'string') return href;
        try {
            const url = new URL(href);
            if (url.protocol !== 'http:' && url.protocol !== 'https:') return href;
            url.searchParams.sort();
            return url.href;
        } catch {
            return href;
        }
    };

    return elements.map(element => {
        const text = (element.innerText ?? '').trim().replace(/\s+/g, ' ');
        const links = [...(element.matches('a[href]') ? [element] : []),
            ...element.querySelectorAll('a[href]')].map(canonicalHref);
        return text ? JSON.stringify([text, links]) : '';
    });
}
