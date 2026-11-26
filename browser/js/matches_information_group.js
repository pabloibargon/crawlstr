(elements, selectors) => elements.length === selectors.length &&
    elements.every((element, index) =>
        element === element.ownerDocument.body.querySelector(selectors[index]))
