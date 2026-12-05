element => {
    if (!element.matches('a[href]') || element.hasAttribute('download')) {
        return null;
    }
    const target = element.getAttribute('target') ||
        document.querySelector('base[target]')?.getAttribute('target') || '';
    const href = element.getAttribute('href').trim();
    if (!href || (target && target.toLowerCase() !== '_self')) return null;
    return new URL(href, document.baseURI).href;
}
