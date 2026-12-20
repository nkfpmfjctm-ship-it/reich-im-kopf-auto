#!/usr/bin/env python3
"""Reich im Kopf – Tagesvideo (ca. 15 Min.) komplett automatisch.
Ablauf: Nachrichten -> Chefredaktion -> Experten-KIs -> Faktencheck -> Kursdaten
-> ElevenLabs (Helmut) -> Vorlage rendern -> Upload (YouTube-API oder GitHub-Release)."""
import os, sys, json, re, time, math, base64, subprocess, datetime, html
import urllib.request, urllib.parse, urllib.error
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'out')
STATE = os.path.join(ROOT, 'state', 'history.json')
sys.path.insert(0, os.path.join(ROOT, 'render'))
os.makedirs(OUT, exist_ok=True)
E = os.environ
KONZEPT = open(os.path.join(ROOT, 'pipe', 'konzept.md'), encoding='utf-8').read()
TODAY = datetime.date.today()
DISC = ("Hinweis: Dieses Video dient nur der allgemeinen Information und Bildung und ist keine Anlage-, "
        "Steuer- oder Rechtsberatung. Investieren ist mit Risiken verbunden, bis hin zum Totalverlust. "
        "Dieses Video wurde mit Unterstützung von KI erstellt (Recherche, Text, Stimme, Grafik).")


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def http(url, data=None, headers=None, method=None, timeout=90):
    h = {'User-Agent': 'Mozilla/5.0 (RIK-Bot)'}
    h.update(headers or {})
    if isinstance(data, (dict, list)):
        data = json.dumps(data).encode()
        h.setdefault('Content-Type', 'application/json')
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# ---------------- Nachrichten ----------------
FEEDS = [
    'https://www.tagesschau.de/wirtschaft/index~rss2.xml',
    'https://www.tagesschau.de/wirtschaft/finanzen/index~rss2.xml',
    'https://www.spiegel.de/wirtschaft/index.rss',
    'https://www.faz.net/rss/aktuell/finanzen/',
    'https://www.handelsblatt.com/contentexport/feed/finanzen',
    'https://www.ecb.europa.eu/rss/press.html',
]


def news():
    items = []
    for f in FEEDS:
        try:
            root = ET.fromstring(http(f, timeout=30))
            for it in root.iter('item'):
                t = (it.findtext('title') or '').strip()
                d = re.sub('<[^>]+>', '', html.unescape(it.findtext('description') or '')).strip()
                l = (it.findtext('link') or '').strip()
                if t:
                    items.append({'t': t, 'd': d[:300], 'l': l, 'src': urllib.parse.urlparse(f).netloc})
                if sum(1 for x in items if x['src'] == urllib.parse.urlparse(f).netloc) >= 15:
                    break
        except Exception as ex:
            log('Feed-Fehler', f, ex)
    log('Nachrichten:', len(items))
    return items


# ---------------- KI-Arbeiter (Gratis-Anbieter, reihum) ----------------
PROVIDERS = [
    ('FREELLM_KEY', E.get('FREELLM_BASE', ''), E.get('FREELLM_MODEL', 'auto')),
    ('GEMINI_API_KEY', 'https://generativelanguage.googleapis.com/v1beta/openai', 'gemini-flash-latest'),
    ('GEMINI_API_KEY', 'https://generativelanguage.googleapis.com/v1beta/openai', 'gemini-2.5-flash'),
    ('GEMINI_API_KEY', 'https://generativelanguage.googleapis.com/v1beta/openai', 'gemini-flash-lite-latest'),
    ('GROQ_API_KEY', 'https://api.groq.com/openai/v1', 'llama-3.3-70b-versatile'),
    ('CEREBRAS_API_KEY', 'https://api.cerebras.ai/v1', 'llama-3.3-70b'),
    ('MISTRAL_API_KEY', 'https://api.mistral.ai/v1', 'mistral-small-latest'),
    ('OPENROUTER_API_KEY', 'https://openrouter.ai/api/v1', 'meta-llama/llama-3.3-70b-instruct:free'),
]
_dead = set()


def llm(system, user, temp=0.6, max_tokens=3000, as_json=False):
    last = None
    for rnd in range(3):
        for env, base, model in PROVIDERS:
            key = E.get(env, '').strip()
            if not key or not base or env in _dead or (env, model) in _dead:
                continue
            try:
                body = {'model': model, 'temperature': temp, 'max_tokens': max(max_tokens, 8192),
                        'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]}
                if as_json:
                    body['response_format'] = {'type': 'json_object'}
                if 'googleapis' in base:
                    body['reasoning_effort'] = 'low'
                r = json.loads(http(base.rstrip('/') + '/chat/completions', body,
                                    {'Authorization': 'Bearer ' + key}, timeout=240))
                txt = r['choices'][0]['message']['content'] or ''
                txt = re.sub(r'<think>.*?</think>', '', txt, flags=re.S).strip()
                if txt:
                    return txt
            except urllib.error.HTTPError as ex:
                last = '%s %s %s' % (env, model, ex.code)
                if ex.code in (401, 403):
                    _dead.add(env)
                elif ex.code == 404:
                    _dead.add((env, model))
            except Exception as ex:
                last = '%s %s' % (env, ex)
            log('KI-Anbieter fehlgeschlagen:', last)
        time.sleep(20 * (rnd + 1))
    raise RuntimeError('Kein KI-Anbieter erreichbar: %s' % last)


def jparse(txt):
    txt = re.sub(r'^```(json)?|```$', '', txt.strip(), flags=re.M)
    a, b = txt.find('{'), txt.rfind('}')
    return json.loads(txt[a:b + 1])


def ljson(system, user, **kw):
    for i in range(3):
        try:
            return jparse(llm(system, user + '\n\nAntworte NUR mit gültigem JSON.', as_json=True, **kw))
        except (ValueError, KeyError) as ex:
            log('JSON kaputt, neuer Versuch', ex)
    raise RuntimeError('KI liefert kein gültiges JSON')


EXP = {
    'Boerse': 'Börsen- und Aktienmarkt-Experte, erklärt Indizes, Kurse und Marktpsychologie verständlich',
    'Geldanlage': 'Experte für langfristigen Vermögensaufbau, Sparen, Zinseszins und Risikostreuung (ohne Produktempfehlung)',
    'Rente': 'Experte für Altersvorsorge und gesetzliche Rente in Deutschland',
    'Steuern': 'Experte für Steuern und Abgaben für Arbeitnehmer in Deutschland',
    'Zinsen': 'Experte für Leitzins, EZB, Kredite und Sparzinsen',
    'Makro': 'Volkswirt, erklärt Inflation, Konjunktur und Arbeitsmarkt alltagsnah',
    'Rohstoffe': 'Experte für Gold, Öl und Rohstoffpreise',
    'Alltag': 'Experte für Alltagsfinanzen: Budget, Konsum, Schulden, Ratenkauf, Verträge',
    'Mindset': 'Experte für Geld-Psychologie und die Denkweisen aus bekannten Finanzbüchern',
}
RULES = ("REGELN: Deutsch, Du-Form, kurze klare Sätze, gesprochen (kein Markdown, keine Aufzählungszeichen, "
         "keine Emojis, Zahlen als Ziffern). Keine Kauf- oder Verkaufsempfehlung, keine Renditeversprechen, "
         "keine Anlageberatung. Nur Fakten nennen, die in den gelieferten Nachrichten stehen oder allgemein "
         "gesichertes Wissen sind; erfinde keine Zahlen, Studien oder Zitate.")
STORY = ("ERZÄHLWEISE – DOPAMIN-SCHLEIFE (Pflicht): Erzähle Finanzwissen als Geschichte, nicht als Vortrag. "
         "Jede Schleife hat 4 Schritte: "
         "1) EINSATZ: eine Figur, mit der man mitfiebert (z. B. „Lisa, 24, Azubi“ oder der Zuschauer selbst als „du“), "
         "etwas Konkretes, das auf dem Spiel steht (Geld, Wohnung, Freiheit, Rente), und Zeitdruck (Frist, Datum, Alter). "
         "2) GROSSE FRAGE: gerade so viel Kontext, dass im Kopf eine Frage aufploppt („Schafft sie es?“, „Was passiert mit dem Geld?“). "
         "3) FINTE: breche die Erwartung – wenn alles auf A hindeutet, zeige überraschend B (Kontrast, unerwartete Zahl, die Wahrheit hinter dem Mythos). "
         "4) NEUER HAKEN: sofort die nächste offene Frage setzen, damit die nächste Schleife beginnt. "
         "Schleifen greifen ineinander; die große Frage wird erst am Ende ganz aufgelöst. "
         "Erfundene Beispielfiguren sind erlaubt, müssen aber als Beispiel erkennbar sein („Stell dir vor …“, „Nehmen wir Lisa …“); "
         "erfinde nie echte Personen, Firmen, Studien, Zitate oder Nachrichten. Alle Zahlen müssen realistisch und rechnerisch korrekt sein.")
BAN = ['garantierte rendite', 'garantierter gewinn', 'sicherer gewinn', 'kauf jetzt', 'kaufe jetzt', 'jetzt kaufen', 'risikofrei', 'ohne risiko',
       'verdopple', 'schnell reich']
CHARTS = {'dax': ('DAX', '%5EGDAXI'), 'sp500': ('S&P 500', '%5EGSPC'), 'gold': ('Gold (USD/Unze)', 'GC%3DF'),
          'eurusd': ('Euro in US-Dollar', 'EURUSD%3DX'), 'btc': ('Bitcoin (USD)', 'BTC-USD'),
          'msci': ('MSCI World (ETF-Kurs, USD)', 'URTH')}


def load_hist():
    try:
        return json.load(open(STATE, encoding='utf-8'))
    except Exception:
        return []


def outline(items, hist):
    recent = [h['thema'] for h in hist[-21:]]
    ntext = '\n'.join('- [%d] %s: %s' % (i, x['t'], x['d'][:180]) for i, x in enumerate(items[:80]))
    sysm = 'Du bist Chefredakteur des YouTube-Kanals „Reich im Kopf“.\n' + KONZEPT + '\n' + RULES
    usr = ('Heute ist %s. Hier die aktuellen Wirtschafts- und Finanznachrichten:\n%s\n\n'
           'Bereits behandelte Themen (NICHT wiederholen): %s\n\n'
           'Wähle EIN Hauptthema von heute, das junge Menschen in Deutschland beim eigenen Geld betrifft, und plane '
           'ein ca. 9-minütiges Video. Gib JSON:\n'
           '{"thema": "kurz", "title": "YouTube-Titel max 70 Zeichen, neugierig, ehrlich", '
           '"hook": "worum es geht, 1 Satz", "news_ids": [Nummern der genutzten Nachrichten], '
           '"chapters": [ genau 5 Objekte {"label": "Kapitelname max 4 Wörter", '
           '"expert": einer von %s, "goal": "was dieses Kapitel erklärt", '
           '"chart": einer von %s oder null} ], '
           '"quote": {"text": "wörtliches, sicher belegtes, bekanntes Zitat auf Deutsch", "author": "Autor, Buch"} oder null, '
           '"tags": [10 Suchbegriffe], "description": "2-3 Sätze für die Videobeschreibung"}\n'
           'Baue das ganze Video als Finanz-Story mit Dopamin-Schleifen: ' + STORY + ' Eine Hauptfigur zieht sich durch alle Kapitel. '
           'Jedes Kapitel ist eine Schleife (Einsatz, Frage, Finte, neuer Haken). Kapitel 1 setzt den großen Einsatz mit der Nachricht des Tages, '
           'die letzten Kapitel lösen auf: die Mindset-Lehre und was man konkret tun kann. Beschreibe im Feld goal die Finte des Kapitels. '
           'Nutze höchstens 2 Charts.') % (TODAY.strftime('%d.%m.%Y'), ntext, ', '.join(recent) or 'keine',
                                            list(EXP), list(CHARTS))
    o = ljson(sysm, usr, temp=0.7)
    assert len(o['chapters']) >= 4
    return o


def write_part(o, ctx, kind, ch=None, prev=''):
    if kind == 'intro':
        sysm = 'Du bist Sprecher-Autor von „Reich im Kopf“.\n' + KONZEPT + '\n' + RULES
        task = ('Schreibe den Einstieg (ca. 130 Wörter): ' + STORY + ' Setze sofort den Einsatz (Hauptfigur, was auf dem Spiel steht, Zeitdruck) '
                'mit der Nachricht des Tages, stelle die große Frage des Videos und ende mit einem Haken. Kein „Hallo und willkommen“.')
    elif kind == 'outro':
        sysm = 'Du bist Sprecher-Autor von „Reich im Kopf“.\n' + KONZEPT + '\n' + RULES
        q = o.get('quote')
        task = ('Schreibe den Schluss (ca. 140 Wörter): ' +
                ('beginne mit diesem Zitat, wörtlich: „%s“ von %s. Erkläre kurz, was es bedeutet. ' % (q['text'], q['author']) if q else '') +
                'Fasse die 3 wichtigsten Erkenntnisse zusammen, ein Satz: das ist keine Anlageberatung, '
                'dann bitte freundlich um ein Abo für „Reich im Kopf“.')
    else:
        sysm = ('Du bist %s und schreibst ein Kapitel für „Reich im Kopf“.\n' % EXP.get(ch['expert'], EXP['Mindset'])
                + KONZEPT + '\n' + RULES)
        task = ('Kapitel „%s“: %s\nSchreibe ca. 210 Wörter Sprechtext als eine Dopamin-Schleife: ' % (ch['label'], ch['goal']) + STORY +
                ' Führe die Geschichte der Hauptfigur weiter, baue die Finte ein und ende mit einem neuen Haken zum nächsten Kapitel. '
                'Knüpfe natürlich an das vorige Kapitel an '
                '(Ende vorher: „%s“), keine Wiederholung. ' % (prev[-200:],) +
                ('Erwähne den Kursverlauf der letzten 6 Monate (%s), den der Zuschauer gerade als Chart sieht: %s. '
                 % (ch['chart'], ch.get('chart_text', '')) if ch.get('chart_text') else ''))
    usr = ('Video: „%s“ – %s\nNachrichten dazu:\n%s\n\n%s\nGib JSON: {"text": "Sprechtext", '
           '"points": [4 bis 6 sehr kurze Kernaussagen, je max 8 Wörter, möglichst mit konkreter Zahl]}') % (
        o['title'], o['hook'], ctx, task)
    part = ljson(sysm, usr, temp=0.65)
    # Faktencheck
    chk = ljson('Du bist strenger Faktenprüfer und Lektor für ein deutsches Finanz-Video. ' + RULES,
                'Nachrichten:\n%s\n\nText:\n%s\n\nKernaussagen: %s\n\nEntferne oder korrigiere jede Aussage, die nicht '
                'durch die Nachrichten oder gesichertes Allgemeinwissen gedeckt ist, jede Empfehlung zu Kauf/Verkauf '
                'und jedes Versprechen. Länge und Stil beibehalten. Gib JSON {"text": "...", "points": [...]}'
                % (ctx, part['text'], json.dumps(part['points'], ensure_ascii=False)), temp=0.2)
    if len(chk.get('text', '').split()) > 0.6 * len(part['text'].split()):
        part = chk
    part['text'] = re.sub(r'[*#_>`]', '', part['text']).strip()
    return part


# ---------------- Kursdaten ----------------
def chart(key):
    name, sym = CHARTS[key]
    d = json.loads(http('https://query1.finance.yahoo.com/v8/finance/chart/%s?range=6mo&interval=1d' % sym))
    ys = [round(v, 2) for v in d['chart']['result'][0]['indicators']['quote'][0]['close'] if v]
    assert len(ys) > 30
    return {'name': name, 'ys': ys, 'source': 'Yahoo Finance'}


def de(n, d=2):
    return ('{:,.%df}' % d).format(n).replace(',', 'X').replace('.', ',').replace('X', '.')


# ---------------- Stimme (ElevenLabs, Helmut) ----------------
def el(path, data=None):
    return json.loads(http('https://api.elevenlabs.io' + path, data, {'xi-api-key': E['ELEVEN_KEY']}, timeout=300))


def voice_id():
    if E.get('ELEVEN_VOICE_ID'):
        return E['ELEVEN_VOICE_ID']
    name = E.get('ELEVEN_VOICE_NAME', 'Helmut').lower()
    for v in el('/v1/voices')['voices']:
        if name in v['name'].lower():
            log('Stimme:', v['name'])
            return v['voice_id']
    raise RuntimeError('Stimme „%s“ nicht in deinen ElevenLabs-Stimmen gefunden' % name)


def ffdur(p):
    return float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                                          '-of', 'csv=p=0', p]).decode().strip())


_CHARS = [0]


ENGINE = ['eleven']


def tts_all(texts):
    if ENGINE[0] == 'eleven':
        try:
            r = tts_eleven(texts)
            _CHARS[0] += sum(len(t) for t in texts)
            return r
        except urllib.error.HTTPError as ex:
            body = ''
            try:
                body = ex.read().decode()[:300]
            except Exception:
                pass
            log('ElevenLabs abgelehnt (%s %s) – wechsle zur kostenlosen Stimme' % (ex.code, body))
            ENGINE[0] = 'piper'
    return tts_piper(texts)


PIPER_MODEL = os.environ.get('PIPER_MODEL', os.path.join(ROOT, 'voices', 'de_DE-thorsten-high.onnx'))


def tts_piper(texts):
    """Kostenlose Stimme (Piper Thorsten). Satzweise erzeugt, Wortzeiten proportional zur Wortlänge."""
    segs = []
    for i, t in enumerate(texts):
        sents = [x for x in re.split(r'(?<=[.!?…])\s+', t.strip()) if x]
        wavs, words, chars, off = [], [], [], 0.0
        for k, snt in enumerate(sents):
            w = os.path.join(OUT, 'p%02d_%03d.wav' % (i, k))
            subprocess.run(['piper', '--model', PIPER_MODEL, '--output_file', w, '--length_scale',
                            E.get('PIPER_SPEED', '0.95'), '--sentence_silence', '0.15'],
                           input=snt.encode(), check=True, capture_output=True)
            d = ffdur(w)
            wavs.append(w)
            ws = snt.split()
            tot = sum(len(x) + 1 for x in ws) or 1
            cur = off + 0.05
            span = max(d - 0.25, 0.3)
            for x in ws:
                dd = span * (len(x) + 1) / tot
                words.append([x, round(cur, 3), round(cur + dd * 0.92, 3)])
                for c in x + ' ':
                    chars.append((c, cur))
                cur += dd
            off += d
        lst = os.path.join(OUT, 'p%02d.txt' % i)
        open(lst, 'w').write(''.join("file '%s'\n" % x for x in wavs))
        wav = os.path.join(OUT, 'seg%02d.wav' % i)
        subprocess.check_call(['ffmpeg', '-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', lst,
                               '-af', 'apad=pad_dur=0.7', '-ar', '44100', '-ac', '2', wav])
        segs.append({'wav': wav, 'dur': ffdur(wav), 'words': words, 'chars': chars})
        log('Gratis-Stimme Teil %d/%d: %.0f s' % (i + 1, len(texts), segs[-1]['dur']))
    lst = os.path.join(OUT, 'list.txt')
    open(lst, 'w').write(''.join("file '%s'\n" % x['wav'] for x in segs))
    audio = os.path.join(OUT, 'audio.wav')
    subprocess.check_call(['ffmpeg', '-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', lst, '-c', 'copy', audio])
    return segs, audio


def tts_eleven(texts):
    model = E.get('ELEVEN_MODEL', 'eleven_multilingual_v2')
    vid = voice_id()
    segs = []
    for i, t in enumerate(texts):
        r = el('/v1/text-to-speech/%s/with-timestamps?output_format=mp3_44100_128' % vid, {
            'text': t, 'model_id': model,
            'previous_text': texts[i - 1][-300:] if i else None,
            'next_text': texts[i + 1][:300] if i + 1 < len(texts) else None,
            'voice_settings': {'stability': 0.5, 'similarity_boost': 0.8, 'style': 0.15, 'use_speaker_boost': True}})
        mp3 = os.path.join(OUT, 'seg%02d.mp3' % i)
        open(mp3, 'wb').write(base64.b64decode(r['audio_base64']))
        wav = mp3[:-4] + '.wav'
        subprocess.check_call(['ffmpeg', '-y', '-v', 'error', '-i', mp3, '-af', 'apad=pad_dur=0.7',
                               '-ar', '44100', '-ac', '2', wav])
        al = r.get('alignment') or r.get('normalized_alignment')
        words, cur, st = [], '', None
        for c, a, b in zip(al['characters'], al['character_start_times_seconds'], al['character_end_times_seconds']):
            if c.isspace():
                if cur:
                    words.append([cur, st, b])
                cur, st = '', None
            else:
                if not cur:
                    st = a
                cur += c
                en = b
        if cur:
            words.append([cur, st, en])
        segs.append({'wav': wav, 'dur': ffdur(wav), 'words': words,
                     'chars': list(zip(al['characters'], al['character_start_times_seconds']))})
        log('Ton Teil %d/%d: %.0f s' % (i + 1, len(texts), segs[-1]['dur']))
    lst = os.path.join(OUT, 'list.txt')
    open(lst, 'w').write(''.join("file '%s'\n" % s['wav'] for s in segs))
    audio = os.path.join(OUT, 'audio.wav')
    subprocess.check_call(['ffmpeg', '-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', lst, '-c', 'copy', audio])
    return segs, audio


# ---------------- Video-Plan für die Vorlage ----------------
def build_spec(o, parts, segs, charts):
    scenes, words, t = [], [], 0.0
    n = len(parts) - 2
    for i, (p, s) in enumerate(zip(parts, segs)):
        t0, d = t, s['dur']
        words += [[w, round(a + t0, 3), round(b + t0, 3)] for w, a, b in s['words']]
        if i == 0:
            scenes.append({'type': 'intro', 'heading': o['title'], 't0': t0, 't1': t0 + d})
        elif i == len(parts) - 1:
            q = o.get('quote')
            if q:
                cut = t0 + min(d * 0.45, 30)
                scenes.append({'type': 'quote', 'label': 'Gedanke zum Schluss', 'heading': 'Zitat', 'idx': n - 1,
                               'quote': q, 't0': t0, 't1': cut})
                t0 = cut
            scenes.append({'type': 'outro', 'heading': 'Abonniere Reich im Kopf', 't0': t0, 't1': t + d})
        else:
            ch = o['chapters'][i - 1]
            k = i - 1
            if charts.get(k):
                cut = t0 + min(d * 0.4, 30)
                scenes.append({'type': 'chart', 'label': ch['label'], 'heading': ch['label'], 'idx': k,
                               'chart': charts[k], 't0': t0, 't1': cut})
                t0 = cut
            pts = [x for x in p.get('points', []) if x][:6] or [ch['label']]
            groups = [pts[j:j + 3] for j in range(0, len(pts), 3)]
            gd = (t + d - t0) / len(groups)
            for g, grp in enumerate(groups):
                scenes.append({'type': 'points', 'label': ch['label'], 'heading': ch['label'], 'idx': k,
                               'points': grp, 'n0': g * 3, 'merke': g == len(groups) - 1 and len(grp) >= 2,
                               't0': t0 + g * gd, 't1': t0 + (g + 1) * gd})
        t += d
    return {'duration': t, 'nchap': n, 'words': words, 'chapters': scenes}


def fmt(s):
    s = int(s)
    return '%d:%02d' % (s // 60, s % 60)


# ---------------- YouTube-Upload ----------------
def yt_upload(video, thumb, meta):
    if not (E.get('YT_CLIENT_ID') and E.get('YT_CLIENT_SECRET') and E.get('YT_REFRESH_TOKEN')):
        log('Keine YouTube-Zugangsdaten – Video geht ins GitHub-Release.')
        return None
    tok = json.loads(http('https://oauth2.googleapis.com/token', urllib.parse.urlencode({
        'client_id': E['YT_CLIENT_ID'], 'client_secret': E['YT_CLIENT_SECRET'],
        'refresh_token': E['YT_REFRESH_TOKEN'], 'grant_type': 'refresh_token'}).encode(),
        {'Content-Type': 'application/x-www-form-urlencoded'}))['access_token']
    size = os.path.getsize(video)
    body = {'snippet': {'title': meta['title'], 'description': meta['description'], 'tags': meta['tags'],
                        'categoryId': '27', 'defaultLanguage': 'de', 'defaultAudioLanguage': 'de'},
            'status': {'privacyStatus': E.get('YT_PRIVACY', 'public'), 'selfDeclaredMadeForKids': False,
                       'containsSyntheticMedia': True}}
    req = urllib.request.Request(
        'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status',
        data=json.dumps(body).encode(), method='POST',
        headers={'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/json; charset=UTF-8',
                 'X-Upload-Content-Type': 'video/mp4', 'X-Upload-Content-Length': str(size)})
    loc = urllib.request.urlopen(req, timeout=60).headers['Location']
    with open(video, 'rb') as f:
        req = urllib.request.Request(loc, data=f, method='PUT',
                                     headers={'Authorization': 'Bearer ' + tok, 'Content-Type': 'video/mp4',
                                              'Content-Length': str(size)})
        vid = json.loads(urllib.request.urlopen(req, timeout=3600).read())['id']
    log('YouTube-Upload fertig:', vid)
    try:
        req = urllib.request.Request('https://www.googleapis.com/upload/youtube/v3/thumbnails/set?videoId=' + vid,
                                     data=open(thumb, 'rb').read(), method='POST',
                                     headers={'Authorization': 'Bearer ' + tok, 'Content-Type': 'image/jpeg'})
        urllib.request.urlopen(req, timeout=120)
    except Exception as ex:
        log('Thumbnail nicht gesetzt (Kanal evtl. nicht verifiziert):', ex)
    return vid


# ---------------- Hauptablauf ----------------
def make_long(items, hist):
    import render
    o = outline(items, hist)
    log('Thema:', o['thema'], '|', o['title'])
    used = [items[i] for i in o.get('news_ids', []) if isinstance(i, int) and 0 <= i < len(items)][:12] or items[:8]
    ctx = '\n'.join('- %s: %s (%s)' % (x['t'], x['d'], x['src']) for x in used)
    charts = {}
    for k, ch in enumerate(o['chapters']):
        if ch.get('chart') in CHARTS and len(charts) < 2:
            try:
                c = chart(ch['chart'])
                chg = (c['ys'][-1] / c['ys'][0] - 1) * 100
                ch['chart_text'] = 'Stand %s, %s %% in 6 Monaten' % (de(c['ys'][-1]), de(chg, 1))
                charts[k] = c
            except Exception as ex:
                log('Chart fehlgeschlagen', ch['chart'], ex)
    parts = [write_part(o, ctx, 'intro')]
    for ch in o['chapters']:
        parts.append(write_part(o, ctx, 'chapter', ch, parts[-1]['text']))
        log('Kapitel fertig:', ch['label'], len(parts[-1]['text'].split()), 'Wörter')
    parts.append(write_part(o, ctx, 'outro', prev=parts[-1]['text']))
    full = ' '.join(p['text'] for p in parts)
    wc = len(full.split())
    log('Wörter gesamt:', wc)
    low = full.lower()
    bad = [b for b in BAN if b in low]
    if bad:
        raise RuntimeError('Verbotene Formulierung im Skript: %s' % bad)
    if wc < 1000:
        raise RuntimeError('Skript zu kurz (%d Wörter)' % wc)
    json.dump({'outline': o, 'parts': parts}, open(os.path.join(OUT, 'script.json'), 'w'), ensure_ascii=False, indent=1)

    segs, audio = tts_all([p['text'] for p in parts])
    spec = build_spec(o, parts, segs, charts)
    json.dump(spec, open(os.path.join(OUT, 'spec.json'), 'w'), ensure_ascii=False)
    log('Videolänge: %.1f Min.' % (spec['duration'] / 60))

    render.stills(spec, [2.5], os.path.join(OUT, 'thumbraw'))
    thumb = os.path.join(OUT, 'thumb.jpg')
    subprocess.check_call(['ffmpeg', '-y', '-v', 'error', '-i', os.path.join(OUT, 'thumbraw_002.5.jpg'),
                           '-vf', 'scale=1280:720', '-q:v', '3', thumb])
    video = os.path.join(OUT, 'video.mp4')
    t0 = time.time()
    render.video(spec, audio, video)
    log('Gerendert in %.0f Min.' % ((time.time() - t0) / 60))

    marks = []
    for s in spec['chapters']:
        lab = 'Einstieg' if s['type'] == 'intro' else ('Fazit' if s['type'] in ('quote', 'outro') else s['label'])
        if not marks or marks[-1][1] != lab:
            marks.append((s['t0'], lab))
    marks[0] = (0, marks[0][1])
    srcs = '\n'.join('- %s' % x['l'] for x in used if x['l'])
    desc = '%s\n\nKapitel:\n%s\n\nQuellen:\n%s\n- Kursdaten: Yahoo Finance\n\n%s\n\n#Finanzen #Geld #ReichImKopf' % (
        o.get('description', o['hook']), '\n'.join('%s %s' % (fmt(a), b) for a, b in marks), srcs, DISC)
    meta = {'title': o['title'][:100], 'description': desc[:4900],
            'tags': [t for t in o.get('tags', []) if isinstance(t, str)][:15]}
    json.dump(meta, open(os.path.join(OUT, 'meta.json'), 'w'), ensure_ascii=False, indent=1)
    open(os.path.join(OUT, 'description.txt'), 'w').write(meta['title'] + '\n\n' + desc)

    vid = yt_upload(video, thumb, meta)
    return {'thema': o['thema'], 'title': o['title'], 'youtube': vid, 'minuten': round(spec['duration'] / 60, 1)}



# ================= SHORTS =================
SHORT_ANGLES = ['aktuelle Nachricht des Tages', 'Denkfehler beim Geld', 'Rechenbeispiel mit Zinseszins',
                'Zitat aus einem bekannten Finanzbuch', 'Alltagsfalle (Abo, Raten, Konsum)', 'Gewohnheit reicher Menschen',
                'Mythos vs. Wahrheit', 'Gehalt und Netto verstehen']


def short_plan(items, hist):
    recent = [h['thema'] for h in hist[-40:]]
    angle = SHORT_ANGLES[len(hist) % len(SHORT_ANGLES)]
    last = next((h.get('serie') for h in reversed(hist) if h.get('mode') == 'short'), None)
    if isinstance(last, dict) and last.get('part', 3) < last.get('of', 3):
        n, of = last['part'] + 1, last['of']
        serie_txt = ('SERIE: Dies ist TEIL %d von %d der Serie „%s“. Bisherige Handlung: %s Der letzte offene Haken war: %s '
                     'Setze genau dort an, gleiche Hauptfigur. %s' % (n, of, last['name'], last.get('recap', ''), last.get('next_hook', ''),
                     'Teil %d löst die große Frage ganz auf und endet mit einem Hinweis auf eine neue Geschichte.' % of if n == of
                     else 'Löse nur einen Teil auf und setze am Ende einen neuen Haken für Teil %d.' % (n + 1)))
    else:
        n, of = 1, 3
        serie_txt = ('SERIE: Dies ist TEIL 1 von 3 einer neuen Mini-Serie mit EINER Hauptfigur (Vorname, Alter, Beruf) und einer großen Frage, '
                     'die erst in Teil 3 aufgelöst wird. Teil 1 endet mit einem Cliffhanger, der Teil 2 unbedingt erzwingt.')
    ntext = '\n'.join('- [%d] %s: %s' % (i, x['t'], x['d'][:160]) for i, x in enumerate(items[:60]))
    sysm = ('Du bist Kurzvideo-Autor für „Reich im Kopf“ (YouTube Shorts, TikTok, Instagram Reels). '
            'Du weißt genau, was in den ersten 2 Sekunden fesselt und Leute bis zum Ende schauen lässt.\n' + KONZEPT + '\n' + RULES)
    usr = ('Heute ist %s. Aktuelle Finanznachrichten:\n%s\n\nSchon gemachte Themen (nicht wiederholen): %s\n\n'
           'Blickwinkel für dieses Short: %s.\n' + serie_txt.replace('%', '%%') + '\n'
           'Schreibe eine Finanz-Story als Short von 63 bis 72 Sekunden (ca. 165 bis 185 gesprochene Wörter). '
           + STORY + ' Für das Short: Satz 1 ist zugleich Einsatz und Haken (max 12 Wörter, Figur + Risiko + Zeitdruck oder schockierende Zahl). '
           'Mindestens 2 ineinandergreifende Schleifen, die Finte kurz nach der Mitte, die Auflösung erst in den letzten 10 Sekunden. '
           'Letzter Satz: neuer Haken plus Aufruf, „Reich im Kopf“ zu folgen (z. B. „Was Lisa danach gemacht hat, siehst du im nächsten Video – folge Reich im Kopf.“). Keine Begrüßung.\n'
           'Teile den Text in 7 bis 10 Takte. Jeder Takt hat gesprochenen Text und eine Bildschirm-Szene.\n'
           'Szenentypen: "hook" (text, groß, max 8 Wörter), "text" (Aussage max 8 Wörter), '
           '"number" (value: große Zahl wie "18.000 €" oder "7 %%", text: Erklärung max 6 Wörter), '
           '"card" (label in Großbuchstaben wie DENKFEHLER/MERKE/FAKT/GEGEN-SATZ, text max 8 Wörter, style: "p" pink für Fehler, "g" grün für Lösung, "" blau neutral), '
           '"chart" (chart: einer von %s, nur wenn passend, höchstens einmal), "cta" (text, letzter Takt). '
           'Markiere in Szenentexten 1 Schlüsselwort mit **so** (gold) oder __so__ (pink).\n'
           'Gib JSON: {"thema":"kurz","title":"Titel max 70 Zeichen, neugierig","beats":[{"say":"...","type":"...","text":"...","value":"...","label":"...","style":"","chart":null}],'
           '"caption":"Beschreibung 1-2 Sätze","hashtags":["8 passende deutsche Hashtags ohne #"],"news_ids":[genutzte Nummern],'
           '"serie":"Name der Serie (gleich für alle Teile)","recap":"Handlung bisher in 2 Sätzen","next_hook":"offene Frage am Ende dieses Teils"}'
           ) % (TODAY.strftime('%d.%m.%Y'), ntext, ', '.join(recent) or 'keine', angle, list(CHARTS))
    o = ljson(sysm, usr, temp=0.85, max_tokens=3000)
    used = [items[i] for i in o.get('news_ids', []) if isinstance(i, int) and 0 <= i < len(items)][:6]
    ctx = '\n'.join('- %s: %s' % (x['t'], x['d']) for x in used) or '(keine Nachricht genutzt, nur Allgemeinwissen)'
    chk = ljson('Du bist strenger Faktenprüfer für deutsche Finanz-Kurzvideos. ' + RULES,
                'Nachrichten:\n%s\n\nShort als JSON:\n%s\n\nPrüfe jede Zahl und Aussage. Korrigiere oder entferne alles, '
                'was nicht gedeckt oder falsch ist, jede Kauf-/Verkaufsempfehlung und jedes Versprechen. Zitate nur, wenn '
                'sicher wörtlich belegt, sonst als sinngemäß kennzeichnen. Struktur, Länge und Hook beibehalten. '
                'Gib dasselbe JSON zurück.' % (ctx, json.dumps(o, ensure_ascii=False)), temp=0.2, max_tokens=3000)
    if len(chk.get('beats', [])) >= 5:
        o.update({k: chk[k] for k in ('beats', 'title', 'caption') if chk.get(k)})
    for _ in range(3):
        wc = len(' '.join(b.get('say', '') for b in o['beats']).split())
        if wc >= 160:
            break
        log('Short zu kurz (%d Wörter) – lasse verlängern' % wc)
        try:
          ext = ljson('Du bist Kurzvideo-Autor für „Reich im Kopf“. ' + RULES + ' ' + STORY,
                    'Dieses Short hat nur %d gesprochene Wörter. Es muss 170 bis 185 Wörter haben (über 61 Sekunden). '
                    'Verlängere es: mehr Spannung, eine zusätzliche Schleife mit Finte, ein konkretes Rechenbeispiel. '
                    'Hook und Schluss-Haken beibehalten, gleiche JSON-Struktur, 8 bis 11 Takte. Zähle die Wörter.\n\n%s'
                    % (wc, json.dumps(o, ensure_ascii=False)), temp=0.6, max_tokens=3500)
        except RuntimeError as ex:
            log('Verlängern fehlgeschlagen:', ex)
            continue
        if len(ext.get('beats', [])) >= 5:
            o.update({k: ext[k] for k in ('beats', 'title', 'caption', 'hashtags') if ext.get(k)})
    for b in o['beats']:
        b['say'] = re.sub(r'[*#_>`]', '', b.get('say', '')).strip()
    o['beats'] = [b for b in o['beats'] if b['say']]
    o['used'] = used
    o['part'] = 'TEIL %d/%d' % (n, of)
    o['title'] = re.sub(r'\s*[(\[–-]?\s*Teil\s*\d+(\s*/\s*\d+)?\s*[)\]]?', '', o.get('title', ''), flags=re.I).strip()[:60] + ' (Teil %d/%d)' % (n, of)
    name = (last or {}).get('name') if n > 1 else (o.get('serie') or o.get('thema') or 'Serie')
    o['serie_state'] = {'name': name, 'part': n, 'of': of, 'recap': str(o.get('recap', ''))[:400], 'next_hook': str(o.get('next_hook', ''))[:300]}
    return o


def make_short(items, hist):
    import render
    if E.get('SERIES_FILE'):
        ser = json.load(open(os.path.join(ROOT, E['SERIES_FILE']), encoding='utf-8'))
        o = dict(ser['parts'][int(E.get('SERIES_PART', '1')) - 1])
        o['used'] = []
        log('Serie:', ser['name'], o['part'])
    else:
        o = short_plan(items, hist)
    text = ' '.join(b['say'] for b in o['beats'])
    wc = len(text.split())
    log('Short:', o['title'], '|', wc, 'Wörter')
    bad = [b for b in BAN if b in text.lower()]
    if bad:
        log('Kritische Formulierung %s – lasse umschreiben' % bad)
        for bt in o['beats']:
            if any(b in bt['say'].lower() for b in bad):
                try:
                    bt['say'] = llm('Du bist Lektor für ein deutsches Finanz-Video. ' + RULES,
                                    'Formuliere diesen Satz neutral um, ohne Versprechen oder Kaufaufforderung, ohne die Wörter %s. '
                                    'Gib nur den neuen Satz zurück:\n%s' % (bad, bt['say']), temp=0.3).strip().strip('"„“')
                except RuntimeError:
                    pass
        text = ' '.join(b['say'] for b in o['beats'])
        wc = len(text.split())
    bad = [b for b in BAN if b in text.lower()]
    if wc < int(E.get('SHORT_MIN_WORDS', 140)) or bad:
        raise RuntimeError('Short-Skript unbrauchbar (%d Wörter, kritisch: %s)' % (wc, bad))
    segs, audio = tts_all([text])
    seg = segs[0]
    # Takt-Grenzen aus Zeichenzeiten
    starts, pos = [], 0
    for b in o['beats']:
        starts.append(seg['chars'][min(pos, len(seg['chars']) - 1)][1])
        pos += len(b['say']) + 1
    dur = seg['dur']
    scenes = []
    for k, b in enumerate(o['beats']):
        t0 = 0 if k == 0 else max(starts[k] - 0.1, 0)
        t1 = dur if k == len(o['beats']) - 1 else max(starts[k + 1] - 0.1, t0 + 0.6)
        sc = {'type': b.get('type') or 'text', 'text': b.get('text') or b['say'][:60], 't0': t0, 't1': t1,
              'label': (b.get('label') or '').upper(), 'value': b.get('value') or '', 'style': b.get('style') or ''}
        if sc['type'] == 'chart':
            try:
                sc['chart'] = chart(b.get('chart') or 'dax')
            except Exception as ex:
                log('Chart fehlgeschlagen', ex)
                sc['type'] = 'text'
        if sc['type'] == 'number' and not sc['value']:
            sc['type'] = 'text'
        scenes.append(sc)
    spec = {'format': 'short', 'fps': 60, 'part': o.get('part', ''), 'duration': dur, 'words': seg['words'], 'scenes': scenes}
    json.dump(spec, open(os.path.join(OUT, 'spec.json'), 'w'), ensure_ascii=False)
    log('Short-Länge: %.1f s' % dur)
    render.stills(spec, [min(1.2, dur / 2)], os.path.join(OUT, 'coverraw'))
    cover = os.path.join(OUT, 'thumb.jpg')
    raw = [f for f in os.listdir(OUT) if f.startswith('coverraw')][0]
    subprocess.check_call(['ffmpeg', '-y', '-v', 'error', '-i', os.path.join(OUT, raw), '-q:v', '2', cover])
    video = os.path.join(OUT, 'video.mp4')
    t0 = time.time()
    render.video(spec, audio, video)
    log('Gerendert in %.1f Min.' % ((time.time() - t0) / 60))
    tags = [h.strip('# ') for h in o.get('hashtags', []) if isinstance(h, str)][:8]
    for h in ('finanzen', 'geld', 'reichimkopf'):
        if h not in [t.lower() for t in tags]:
            tags.append(h)
    hashtags = ' '.join('#' + t.replace(' ', '') for t in tags)
    srcs = '\n'.join('Quelle: %s' % x['l'] for x in o['used'] if x.get('l'))
    desc = '%s\n\n%s\n\n%s\nKeine Anlageberatung. Mit KI erstellt.' % (o.get('caption', ''), hashtags, srcs)
    meta = {'title': (o['title'][:90] + ' #shorts')[:100], 'description': desc[:2000], 'caption': o.get('caption', ''),
            'hashtags': hashtags, 'tags': tags, 'format': 'short'}
    json.dump(meta, open(os.path.join(OUT, 'meta.json'), 'w'), ensure_ascii=False, indent=1)
    open(os.path.join(OUT, 'description.txt'), 'w').write(meta['title'] + '\n\n' + desc)
    vid = yt_upload(video, cover, meta)
    return {'thema': o['thema'], 'title': o['title'], 'youtube': vid, 'sekunden': round(dur), 'serie': o.get('serie_state')}


# ================= Planung & Budget =================
EST = {'short': 1250, 'long': 9500}   # geschätzte ElevenLabs-Zeichen pro Video
LONG_EVERY = 5                         # jedes 5. Video lang -> 80 % Shorts, 20 % lang


def next_mode(hist):
    if E.get('FORCE_MODE') in ('short', 'long'):
        return E['FORCE_MODE']
    since = 0
    for h in reversed(hist):
        if h.get('mode') == 'long':
            break
        since += 1
    return 'long' if since >= LONG_EVERY - 1 else 'short'


def budget_ok(need):
    """Verteilt das Monatskontingent gleichmäßig: nur produzieren, wenn das bis heute 'angesparte' Budget reicht."""
    now = time.time()
    cycle = 30 * 86400
    try:
        s = el('/v1/user/subscription')
        limit, used = s['character_limit'], s['character_count']
        reset = s.get('next_character_count_reset_unix') or 0
        elapsed = cycle - max(0, reset - now) if reset else cycle / 2
    except Exception as ex:
        # Schlüssel ohne Leserecht: selbst mitzählen (Kalendermonat)
        limit = int(E.get('ELEVEN_LIMIT') or 40000)
        ym = TODAY.strftime('%Y-%m')
        used = sum(h.get('chars', 0) for h in load_hist() if str(h.get('date', '')).startswith(ym))
        import calendar
        dim = calendar.monthrange(TODAY.year, TODAY.month)[1]
        elapsed = cycle * (TODAY.day - 0.5 + time.localtime().tm_hour / 24) / dim
        log('Abo-Abfrage nicht möglich (%s) – zähle selbst: %d von %d Zeichen diesen Monat' % (ex, used, limit))
    left = limit - used
    allowed = limit * min(1.0, max(0.0, elapsed / cycle)) + EST['short'] * 0.5
    log('ElevenLabs: Limit %d, verbraucht %d, frei %d, angespart bis jetzt %d, nötig %d' % (limit, used, left, allowed, need))
    if left < need:
        return False
    return True  # Chef-Vorgabe: Credits aufbrauchen, danach kostenlose Stimme


def main():
    hist = load_hist()
    mode = next_mode(hist)
    need = EST[mode]
    log('Geplant:', mode)
    if E.get('TTS_ENGINE') == 'piper' or not E.get('ELEVEN_KEY') or not budget_ok(need):
        log('ElevenLabs-Credits reichen nicht – dieses Video bekommt die kostenlose Stimme.')
        ENGINE[0] = 'piper'
    items = news()
    if len(items) < 10:
        raise RuntimeError('Zu wenige Nachrichten')
    rec = make_short(items, hist) if mode == 'short' else make_long(items, hist)
    rec['chars'] = _CHARS[0]
    rec['stimme'] = 'Helmut (ElevenLabs)' if ENGINE[0] == 'eleven' else 'Thorsten (kostenlos)'
    rec.update({'date': TODAY.isoformat(), 'time': time.strftime('%H:%M'), 'mode': mode,
                'tag': E.get('RELEASE_TAG', ''), 'uploaded': {'youtube': rec.get('youtube')}})
    open(os.path.join(OUT, 'mode.txt'), 'w').write(mode)
    if rec.get('youtube'):
        open(os.path.join(OUT, 'uploaded.txt'), 'w').write(rec['youtube'])
    hist.append(rec)
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(hist, open(STATE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    log('FERTIG', mode)


if __name__ == '__main__':
    main()
