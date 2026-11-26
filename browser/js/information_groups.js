(root, {maxGroups, maxExampleLength}) => {
    function selector(element) {
        const indices = [];
        while (element !== root) {
            const parent = element.parentElement;
            indices.unshift(Array.from(parent.children).indexOf(element) + 1);
            element = parent;
        }
        return ':scope' + indices.map(i => ` > :nth-child(${i})`).join('');
    }

    const chrome = 'nav, header, footer, [role="navigation"], ' +
        '[role="menu"], [role="menubar"], [role="banner"], [role="contentinfo"]';
    const main = Array.from(root.querySelectorAll('main, [role="main"]'))
        .find(element => element.getClientRects().length > 0 &&
            getComputedStyle(element).visibility === 'visible' &&
            !element.closest('[aria-hidden="true"]'));
    const scope = main ?? root;
    const groups = [];
    const texts = new Map();
    for (const parent of [scope, ...scope.querySelectorAll('*')]) {
        if (parent.children.length < 2 || parent.closest(chrome)) continue;

        const exact = new Map();
        const similar = new Map();
        for (const child of parent.children) {
            if (child.matches(chrome) ||
                !child.getClientRects().length ||
                getComputedStyle(child).visibility !== 'visible' ||
                child.closest('[aria-hidden="true"]')) continue;
            const text = child.innerText?.trim().replace(/\s+/g, ' ');
            if (!text) continue;
            texts.set(child, text);

            const role = [child.localName, child.getAttribute('role')];
            const children = Array.from(child.children, node => node.localName);
            for (const [map, signature] of [
                [exact, JSON.stringify([...role, children])],
                [similar, JSON.stringify([...role, children[0] ?? null])],
            ]) {
                if (!map.has(signature)) map.set(signature, []);
                map.get(signature).push(child);
            }
        }

        const exactSizes = new Map();
        for (const members of exact.values()) {
            exactSizes.set(members[0], members.length);
            if (members.length >= 2) groups.push(members);
        }
        for (const members of similar.values()) {
            // Keep relaxed groups only when they add a new candidate.
            if (members.length >= 2 &&
                members.length !== exactSizes.get(members[0])) {
                groups.push(members);
            }
        }
    }

    // Repeated copies of the same field contribute little information.
    // Cap each distinct item's contribution at the example budget.
    const ranked = groups.map(group => ({
        group,
        score: [...new Set(group.map(element => texts.get(element)))]
            .reduce((sum, text) => sum + Math.min(text.length, maxExampleLength), 0),
    }))
        .sort((a, b) => b.score - a.score || b.group.length - a.group.length);

    const selected = [];
    for (const {group} of ranked) {
        // All members share a parent. Skip groups nested inside one
        // member of a higher-ranked group of at least the same size.
        if (selected.some(outer => outer.length >= group.length &&
            outer.some(member => member.contains(group[0].parentElement)))) continue;
        selected.push(group);
        if (selected.length >= maxGroups) break;
    }
    return selected.map(group => group.map(selector));
}
