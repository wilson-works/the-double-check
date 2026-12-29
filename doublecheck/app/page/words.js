(function (root) {
  'use strict';
  var NONE = 'Nothing to compare yet: no scorecard has been made on the test files.';
  var ONE = 'One scorecard so far, so there is nothing to compare it with yet. Its counts are below.';

  function scoreNote(s) {
    if (!s || !s.state) return s && s.why ? String(s.why) : NONE;
    if (s.state === 'none') return s.why ? String(s.why) : NONE;
    if (s.state === 'one') return s.why ? String(s.why) : ONE;
    if (s.state === 'ready') return '';
    return s.why ? String(s.why) : NONE;
  }

  function readAction(run) {
    var s = run && run.state;
    if (!s || s === 'waiting') return 'Read it';
    if (s === 'running' || s === 'queued') return '';
    return 'Read again';
  }

  function namesUnchecked(st) { return /did not run/.test((st && st.second_look) || ''); }

  var KIND_GROUPS = ['Bank, card and loan', 'Payroll and sales', 'Tax forms', 'Books reports', 'Bills, invoices and receipts', 'Letters and other papers'];
  var DOC_KINDS = [
    ['bank-statement', 'Bank statement', 0, 'books'], ['credit-card-statement', 'Credit card statement', 0, 'books'],
    ['loan-statement', 'Loan statement', 0, 'books'], ['mortgage-statement', 'Mortgage statement', 0, 'books'],
    ['payroll-report', 'Payroll report', 1, 'books'], ['sales-report', 'Sales or processor report', 1, 'books'],
    ['w-2', 'W-2', 2, 'tax-prep'], ['1099-nec', '1099-NEC', 2, 'tax-prep'], ['1099-misc', '1099-MISC', 2, 'tax-prep'],
    ['1099-int', '1099-INT', 2, 'tax-prep'], ['1099-div', '1099-DIV', 2, 'tax-prep'], ['1099-b', '1099-B', 2, 'tax-prep'],
    ['1099-k', '1099-K', 2, 'tax-prep'], ['1099', '1099, another kind', 2, 'tax-prep'], ['1098', '1098', 2, 'tax-prep'],
    ['k-1', 'K-1', 2, 'tax-prep'], ['tax-notice', 'Tax notice or letter', 2, 'tax-prep'],
    ['trial-balance', 'Trial balance', 3, 'books'], ['profit-and-loss', 'Profit and loss', 3, 'books'],
    ['balance-sheet', 'Balance sheet', 3, 'books'], ['general-ledger', 'General ledger', 3, 'books'],
    ['invoice', 'Invoice', 4, 'books'], ['receipt', 'Receipt', 4, 'books'], ['bill', 'Bill to pay', 4, 'books'],
    ['letter', 'Letter', 5, ''], ['contract', 'Contract or agreement', 5, ''], ['form', 'Form or application', 5, ''],
    ['id-document', 'ID document', 5, '']];
  var KIND_WORDS = {};
  DOC_KINDS.forEach(function (k) { KIND_WORDS[k[0]] = k[1]; });

  function sendFor(kind) {
    for (var i = 0; i < DOC_KINDS.length; i++) if (DOC_KINDS[i][0] === kind) return DOC_KINDS[i][3];
    return '';
  }

  var USES = [
    { id: 'personal', name: 'Personal', what: 'Your own papers and your family\u2019s', is: 'person', kinds: [0, 2, 4, 5], ask: ['Whose paper is this?', 'Whose papers are these?'], more: 'Family, or anyone else named in them. Put a comma between names.' },
    { id: 'business', name: 'Business', what: 'Bills, invoices and bank papers', is: 'business', kinds: [4, 0, 1, 5], ask: ['Whose paper is this?', 'Whose papers are these?'], more: 'Owners, staff, customers. Put a comma between names.' },
    { id: 'firm', name: 'Accounting or tax firm', what: 'Your clients\u2019 books and taxes', is: 'business', kinds: [0, 1, 2, 3, 4, 5], ask: ['Which client is this from?', 'Which client are these from?'], more: 'Owners, staff, family. Put a comma between names.' },
    { id: 'law', name: 'Law office', what: 'Client and case papers', is: 'person', kinds: [5, 0, 4], ask: ['Whose matter is this for?', 'Whose matter are these for?'], more: 'The other side, witnesses, family. Put a comma between names.' },
    { id: 'hr', name: 'HR', what: 'Papers about employees', is: 'person', kinds: [5, 1, 2], ask: ['Which employee is this about?', 'Which employee are these about?'], more: 'Family, managers, references. Put a comma between names.' }];
  function useOf(id) { return USES.filter(function (u) { return u.id === id; })[0] || USES[1]; }
  function fillKinds(sel, doc, use) {
    sel.textContent = '';
    function opt(v, t, into) { var o = doc.createElement('option'); o.value = v; o.textContent = t; into.appendChild(o); }
    opt('', 'Choose', sel);
    var first = use ? useOf(use).kinds : KIND_GROUPS.map(function (g, gi) { return gi; });
    function group(label, mine) {
      var og = doc.createElement('optgroup');
      og.label = label;
      DOC_KINDS.forEach(function (k) { if (mine(k[2])) opt(k[0], k[1], og); });
      sel.appendChild(og);
    }
    first.forEach(function (gi) { group(KIND_GROUPS[gi], function (g) { return g === gi; }); });
    if (first.length < KIND_GROUPS.length) group('More kinds', function (g) { return first.indexOf(g) < 0; });
    opt('other', 'Other: type it', sel);
  }

  var NEXT_ON = 'After a send, open the next file to review';

  var alone = false;
  function onItsOwn() {
    alone = true;
    document.body.classList.add('alone');
    [['next-on-words', 'Then open the next file to review']].forEach(function (w) {
      document.getElementById(w[0]).textContent = w[1];
    });
  }

  var FOUND = { 'pay-app': 'A name after a payment app', identity: 'A detail you gave', 'last-look': 'Found in the last look over the page',
    model: 'A name the model found', column: 'A column that holds private details' };

  var FOUND_ALONE = { people: 'A person the papers name', named: 'May be a name you gave', 'SCAN-HELD': 'The two readers did not agree' };
  var KIND = { SSN: 'A Social Security number', ITIN: 'A taxpayer number', EIN: 'An employer number', ACCOUNT: 'An account number', CARD: 'A card number',
    ROUTING: 'A routing number', NAME: 'A name', ADDRESS: 'An address', PHONE: 'A phone number', EMAIL: 'An email address', WEB: 'A web address', AMOUNT: 'An amount' };
  function whyMasked(rule, kind) { return rule === 'identity' && kind === 'NAME' ? 'A name you gave' : FOUND[rule] || alone && FOUND_ALONE[rule] || KIND[kind] || 'A private detail'; }

  function heldWords(h, own) {
    return own && h.read ? FOUND_ALONE['SCAN-HELD'] : own && h.words ? 'May be a person\u2019s name. Not hidden.' : 'Held: ' + h.reason;
  }
  function mayBeNames(n) {
    return !n ? '' : n === 1 ? '1 word may be a name. It stays in the clean copy unless you hide it.'
      : n + ' words may be names. They stay in the clean copy unless you hide them.';
  }
  function groups() { return ['To review', 'Confirmed, not sent', 'Sent']; }
  function afterSend(sent, next) {
    if (alone) return 'Sent the clean copy of ' + sent.name + '.' + (next ? '' : ' That was the last file to review. Your clean copies are on Home.');
    var where = sent.purpose === 'copy' ? '' : ' for ' + (sent.purpose === 'tax-prep' ? 'tax prep' : 'books');
    return 'Sent ' + sent.name + where + '.' + (next ? '' : ' That was the last file to review.');
  }
  function about(name, words) { return 'About ' + name + ', not the file open now. ' + words; }

  function leftAsking(asked, meta, last) {
    if (asked.what === 'confirm') {
      return meta.confirmed_at ? { ok: true, words: 'Its redactions are confirmed.' }
        : last ? { words: 'It is not confirmed. You left it before the answer came: open it and press Confirm redactions to see why.' } : null;
    }
    return (meta.sent || []).length > asked.sent ? { ok: true, words: 'It was sent.' }
      : last ? { words: 'It does not show as sent yet. You left it before the answer came: open it to see, and press Send again if it still is not.' } : null;
  }
  function queueWords(at, of, left) {
    return (of ? 'File ' + at + ' of ' + of : 'No files read yet') + ' · ' + (left ? left + ' to review' : 'none left to review');
  }

  var FROM_FIRM = 'From the firm';
  function fromFirm(meta) { return meta && meta.case ? FROM_FIRM : ''; }

  var api = { scoreNote: scoreNote, readAction: readAction, namesUnchecked: namesUnchecked, NONE: NONE, ONE: ONE,
    DOC_KINDS: DOC_KINDS, KIND_GROUPS: KIND_GROUPS, KIND_WORDS: KIND_WORDS, sendFor: sendFor, fillKinds: fillKinds, USES: USES, useOf: useOf,
    NEXT_ON: NEXT_ON, onItsOwn: onItsOwn, groups: groups, whyMasked: whyMasked, heldWords: heldWords, mayBeNames: mayBeNames, afterSend: afterSend, about: about, leftAsking: leftAsking, queueWords: queueWords, FROM_FIRM: FROM_FIRM, fromFirm: fromFirm };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.DCWords = api;
})(this);
