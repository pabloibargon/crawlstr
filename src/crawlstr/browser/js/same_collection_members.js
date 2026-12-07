(matches, members) =>
    matches.length === members.length &&
    matches.every((element, index) => element === members[index])
