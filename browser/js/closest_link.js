element => {
    const link = element.closest('a[href]');
    return link ? new URL(link.getAttribute('href'), document.baseURI).href : null;
}
