elements => elements.map(element => {
    const text = (element.innerText ?? '').trim().replace(/\s+/g, ' ');
    const links = [...(element.matches('a[href]') ? [element] : []),
        ...element.querySelectorAll('a[href]')].map(link => link.href);
    return text ? JSON.stringify([text, links]) : '';
})
