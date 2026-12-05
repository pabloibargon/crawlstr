([url, html]) => location.href !== url ||
    (document.body?.innerHTML ?? '') !== html
