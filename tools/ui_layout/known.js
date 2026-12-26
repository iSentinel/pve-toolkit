/* Compare the problems that were found with the list of known ones.
 *
 * known.json holds layout problems that nobody has repaired yet. They do not
 * fail the check, so it only stops on problems that are new.
 */
'use strict';

// Does the entry "known" describe this problem on this page? "page" is a part
// of the page name, so one entry can cover a page of the node and the cluster.
function matches(known, page, problem) {
    return page.includes(known.page) && known.rule === problem.rule && known.place === problem.place;
}

// Split "found" ([{page, problem}]) into new and known problems. "gone" lists
// the entries that matched nothing: somebody repaired them.
function compare(found, known) {
    const isKnown = ({page, problem}) => known.some(entry => matches(entry, page, problem));
    return {
        fresh: found.filter(item => !isKnown(item)),
        known: found.filter(isKnown),
        gone: known.filter(entry => !found.some(({page, problem}) => matches(entry, page, problem))),
    };
}

module.exports = {compare};
