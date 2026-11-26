(root, selectors) => {
    const members = selectors.map(selector => root.querySelector(selector));
    if (!members.length) return {error: 'No discovered member selectors'};
    const missing = members.filter(member => !member).length;
    if (missing) return {error: `${missing} discovered members no longer resolve`};
    const first = members[0];
    const parent = first.parentElement;
    if (members.some(member => member.parentElement !== parent)) {
        return {error: 'Discovered members no longer share a parent'};
    }

    // Use the same tag, role and immediate-child structure as discovery.
    // The parent itself is normalized by Playwright, not by this script.
    const tag = `:scope > ${CSS.escape(first.localName)}`;
    const role = first.getAttribute('role');
    const typed = tag + (role === null ? ':not([role])' : `[role="${CSS.escape(role)}"]`);
    const sharedClasses = Array.from(first.classList)
        .filter(token => members.every(member => member.classList.contains(token)))
        .map(token => `.${CSS.escape(token)}`);
    const classSelectors = sharedClasses.map(token => tag + token);
    if (sharedClasses.length > 1) {
        classSelectors.push(tag + sharedClasses.join(''));
    }
    const children = Array.from(first.children, child => CSS.escape(child.localName));
    const similar = typed + (children.length
        ? `:has(> ${children[0]}:first-child)`
        : ':not(:has(> *))');
    const exact = typed + children.map((name, i) =>
        `:has(> ${name}:nth-child(${i + 1}))`).join('') +
        `:not(:has(> :nth-child(${children.length + 1})))`;

    const candidates = [...new Set([tag, typed, ...classSelectors, similar, exact])];
    return {
        parent: parent === root ? null : selectors[0].slice(0, selectors[0].lastIndexOf(' > ')),
        selectors: candidates,
        nativeCounts: Object.fromEntries(candidates.map(selector =>
            [selector, parent.querySelectorAll(selector).length])),
    };
}
