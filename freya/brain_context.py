"""Deterministic bounded lexical windows; source text never becomes authority."""
import math
from pathlib import PurePosixPath
import re


STOP = set('the and for this that with what which should project code how does do '
           'are is a an to of in on from by as it its be been was were would could '
           'can you your we our explain describe tell me about work works visible '
           'source supplied independent runtime verification behavior require'.split())
WRITING_STOP = set('single improvement suggest tradeoff cite selected claiming without'.split())
STRATEGIES = {'ranked-multi-window-v1', 'ranked-multi-window-v2'}


def _words(text):
    result = set()
    for word in re.findall(r'[^\W_]+', text.lower()):
        if len(word) < 3: continue
        # Small lexical normalization, not semantic understanding.
        word = {'routing': 'route', 'rejection': 'reject'}.get(word, word)
        if len(word) > 5 and word.endswith('ed'): word = word[:-2]
        elif len(word) > 4 and word.endswith('s'): word = word[:-1]
        result.add(word)
    return result


def query_terms(question, *, strategy='ranked-multi-window-v1'):
    if strategy not in STRATEGIES: raise ValueError('unknown excerpt strategy')
    if strategy == 'ranked-multi-window-v1':
        return _words(question) - _words(' '.join(STOP))
    # Strip this response-format instruction, not domain words such as tests
    # from genuine testing questions. Preserve explicit filename mentions too.
    cleaned = re.sub(r'\bwithout claiming (?:that )?tests? (?:were )?run\b', '', question, flags=re.I)
    terms = _words(cleaned) - _words(' '.join(STOP | WRITING_STOP))
    for filename in re.findall(r'\b[\w./-]+\.[A-Za-z0-9]+\b', question):
        terms.update(_words(filename))
    return terms


def _window(lines, anchor):
    start = max(0, anchor - 5)
    anchor_bytes = min(2400, len(lines[anchor].encode()))
    while start < anchor and (sum(len(s.encode()) for s in lines[start:anchor]) > 1200
            or sum(len(s.encode()) for s in lines[start:anchor]) + anchor_bytes > 2400):
        start += 1
    text = ''; end = start
    for index in range(start, min(len(lines), start + 40)):
        if len((text + lines[index]).encode()) > 2400:
            if not text:
                text = lines[index].encode()[:2400].decode('utf-8', errors='ignore'); end = index + 1
            break
        text += lines[index]; end = index + 1
    return {'text': text, 'start_line': start + 1, 'end_line': end,
            'truncated': text != ''.join(lines[start:end])}


def source_windows(files, terms):
    vocabulary = [_words(rel + '\n' + item['text']) for rel, item in files.items()]
    frequency = {t: sum(t in words for words in vocabulary) for t in terms}
    weights = {t: 1 + math.log((1 + len(files)) / (1 + count)) for t, count in frequency.items()}
    candidates = []
    for rel, item in sorted(files.items()):
        lines = item['text'].splitlines(keepends=True)
        if not lines: continue
        path_score = .5 * sum(weights[t] for t in sorted(terms & _words(rel)))
        anchors = []
        for index, line in enumerate(lines):
            matched = terms & _words(line)
            if not matched: continue
            definition = bool(re.match(r'\s*(?:async\s+)?(?:def|class|function|func|fn)\b', line))
            score = sum(weights[t] for t in sorted(matched)) * (2.5 if definition else 1) + path_score
            anchors.append((score, index))
        chosen = []
        for score, anchor in sorted(anchors, key=lambda pair: (-pair[0], pair[1])) or [(path_score, 0)]:
            window = _window(lines, anchor)
            if any(window['start_line'] <= old['end_line'] and old['start_line'] <= window['end_line'] for old in chosen):
                continue
            window.update(path=rel, score=score / (1 + len(chosen) * .5), index=len(chosen))
            chosen.append(window)
            if len(chosen) == 3: break
        candidates.extend(chosen)
    return sorted(candidates, key=lambda w: (-w['score'], w['index'],
        0 if PurePosixPath(w['path']).name.lower().startswith('readme') else 1, w['path'], w['start_line']))
