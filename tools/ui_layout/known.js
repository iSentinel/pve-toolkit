/* Compare the problems that were found with the list of known ones.
 *
 * known.json holds layout problems that nobody has repaired yet. They do not
 * fail the check, so it only stops on problems that are new.
 */
'use strict';

// Does the entry "known" describe this problem? "look" and "page" are parts of
// the names, so "1280" covers all small windows, and one entry can cover a page
// of the node and the cluster. An empty "look" stands for every look.
function matches(known, {look, page, problem}) {
    return look.includes(known.look) && page.includes(known.page) && known.rule === problem.rule && known.place === problem.place;
}

// Split "found" ([{look, page, problem}]) into new and known problems. "gone" lists
// the entries that matched nothing: somebody repaired them.
function compare(found, known) {
    const isKnown = item => known.some(entry => matches(entry, item));
    return {
        fresh: found.filter(item => !isKnown(item)),
        known: found.filter(isKnown),
        gone: known.filter(entry => !found.some(item => matches(entry, item))),
    };
}

module.exports = {compare};
