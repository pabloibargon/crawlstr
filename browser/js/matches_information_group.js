(elements, selectors) => {
    const body = document.body;
    const expected = selectors.map(selector =>
        selector === null ? body : body.querySelector(selector));
    const matched = new Set(elements);
    const expectedSet = new Set(expected);
    const missing = expected.filter(element => !matched.has(element));
    const unexpected = elements.filter(element => !expectedSet.has(element));
    return {
        matches: elements.length === expected.length &&
            elements.every((element, index) => element === expected[index]),
        matched: elements.length,
        missing: missing.length,
        unexpected: unexpected.length,
        unexpectedExamples: unexpected.slice(0, 3).map(element => ({
            tag: element.localName,
            classes: element.getAttribute('class'),
            role: element.getAttribute('role'),
            ariaHidden: Boolean(element.closest('[aria-hidden="true"]')),
            visibility: getComputedStyle(element).visibility,
            text: (element.innerText ?? '').trim().replace(/\s+/g, ' ').slice(0, 120),
        })),
    };
}
