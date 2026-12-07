(first, members) => {
    // The accessibility tree can omit the DOM wrappers around each record.
    let parent = first.parentElement;
    while (parent && !members.every(member => member !== parent && parent.contains(member))) {
        parent = parent.parentElement;
    }
    if (!parent) return null;

    const depths = members.map(() => 0);
    members = members.map((member, index) => {
        while (member.parentElement !== parent) {
            member = member.parentElement;
            depths[index]++;
        }
        return member;
    });
    if (new Set(members).size !== members.length) return null;
    first = members[0];

    const tag = members.every(member => member.localName === first.localName)
        ? CSS.escape(first.localName) : "*";
    const role = first.getAttribute("role");
    const typed = tag + (role === null ? ":not([role])" : `[role="${CSS.escape(role)}"]`);
    const classes = [...first.classList]
        .filter(name => members.every(member => member.classList.contains(name)))
        .map(name => "." + CSS.escape(name));
    const childTags = [...first.children].map(child => CSS.escape(child.localName));
    const shape = childTags.map((name, i) => `:has(> ${name}:nth-child(${i + 1}))`).join("")
        + `:not(:has(> :nth-child(${childTags.length + 1})))`;
    const selectors = [...new Set([tag, typed, ...classes.map(name => tag + name),
        tag + classes.join(""), typed + shape])].map(selector => ":scope > " + selector);
    return {selectors, depths};
}
