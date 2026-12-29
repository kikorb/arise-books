"""Construye los ePubs del catálogo a partir de Wikisource y archive.org.

Cada función devuelve (etiqueta, [párrafos]) para un libro concreto.
Ejecutar: python3 tools/build.py <destino-directorio>
"""

import os
import re
import sys
import time
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mkbook import build, ws_get, html_paragraphs, archive_text

ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII",
         "XIV", "XV", "XVI", "XVII", "XVIII", "XIX", "XX", "XXI", "XXII", "XXIII", "XXIV",
         "XXV", "XXVI", "XXVII", "XXVIII", "XXIX", "XXX", "XXXI", "XXXII", "XXXIII",
         "XXXIV", "XXXV", "XXXVI", "XXXVII", "XXXVIII", "XXXIX", "XL"]

CAP_RE = re.compile(r"(?m)^[ \t]*CAP[IÍ]TULO[ \t.]+([0-9IVXLCDM]+)[ \t.]*")
PART_RE = re.compile(r"(?m)^[ \t]*(PRIMERA|SEGUNDA|TERCERA|CUARTA|QUINTA|SEXTA|S[EÉ]PTIMA)"
                     r"[ \t]+PARTE")
PAGE_MARK = re.compile(r"(?m)^[ \t]*[-–=]{0,2}\s*\d{1,4}\s*[-–=]{0,2}[ \t]*$")
PART_WORDS = {"PRIMERA": 1, "SEGUNDA": 2, "TERCERA": 3, "CUARTA": 4, "QUINTA": 5,
              "SEXTA": 6, "SÉPTIMA": 7, "SEPTIMA": 7}


FURNITURE = [
    re.compile(r"^[\d\s.\-–=“”\"'’*†‡]+$"),
    re.compile(r"^(PART\.|CAP\.|CAP[IÍ]TULO\b)"),
    re.compile(r"^\(\d+\)\s"),
    re.compile(r"^(PRIMERA|SEGUNDA|TERCERA|CUARTA|QUINTA|SEXTA|S[EÉ]PTIMA)\s+PARTE\.?$"),
]


NOTE_LINE = re.compile(r"^\d{1,2}[.)]?[ \t]")
CACHE_DIR = os.environ.get("ARISE_CACHE", "")


def _is_furniture(text):
    plain = re.sub(r"[“”\"'’*†‡.\-–=\s]", "", text)
    if not plain:
        return True
    if len(text) <= 32 and re.search(r"\d", text) and re.search(r"[A-ZÁÉÍÓÚÑ]", text):
        return True
    return any(pattern.match(text) for pattern in FURNITURE)


def _ocr_paragraphs(body):
    body = PAGE_MARK.sub("\n", body)
    paragraphs = []
    for chunk in re.split(r"\n\s*\n", body):
        lines = [re.sub(r"\s+", " ", line).strip() for line in chunk.split("\n")]
        lines = [line for line in lines if line]
        if not lines:
            continue
        joined = lines[0]
        for line in lines[1:]:
            joined += ("" if joined.endswith(("-", "\u00ac")) else " ") + line
        joined = joined.replace("\u00ac", "")
        joined = re.sub(r"(?<=[A-Za-zÁÉÍÓÚÑ])[-=](?=[A-Za-zÁÉÍÓÚÑ])", "", joined)
        joined = re.sub(r"\s+", " ", joined).strip()
        if len(joined) >= 5 and not _is_furniture(joined):
            paragraphs.append(joined)
    return paragraphs


def _uppercase_ratio(text):
    cased = [char for char in text if char.isalpha()]
    if not cased:
        return 0.0
    return sum(char.isupper() for char in cased) / len(cased)


ROMAN_WORD = re.compile(r"^[IVXLCDM]+$")
SMALL_WORDS = {"de", "del", "la", "las", "los", "y", "en", "a", "o", "que", "para",
               "por", "con", "sin", "el", "se", "da", "mas", "más"}
CAMINO_FIX = [(r"Lñ\.?", "LA"), (r"\bONRRA\b", "HONRA"), (r"\bSIGÜRAS\b", "SEGURAS"),
              (r"\bEXTERIORÍCENTE\b", "EXTERIORMENTE"), (r"\bECELENCIA\b", "EXCELENCIA"),
              (r"\bGRA NECESIDAD\b", "GRAN NECESIDAD"), (r"\bGUARDAB\b", "GUARDAR"),
              (r"\bDIZE\b", "DICE")]


def _heading_case(text):
    words = []
    for index, word in enumerate(text.split()):
        core = re.sub(r"[^A-Za-zÁÉÍÓÚÑ]", "", word)
        if core and len(core) >= 2 and ROMAN_WORD.match(core.upper()):
            words.append(word)
        elif index and core.lower() in SMALL_WORDS:
            words.append(word.lower())
        elif core:
            position = re.search(r"[A-Za-zÁÉÍÓÚÑ]", word).start()
            words.append(word[:position] + word[position].upper() + word[position + 1:].lower())
        else:
            words.append(word)
    return " ".join(words)


def _heading_from(paragraphs):
    """Devuelve (enunciado, párrafos que ocupa, resto) si el título va en mayúsculas."""
    if not paragraphs:
        return "", 0, ""
    first = paragraphs[0]
    for wrong, right in CAMINO_FIX:
        first = re.sub(wrong, right, first)
    words = first.split()
    kept = []
    for word in words:
        letters = re.sub(r"[^A-ZÁÉÍÓÚÑa-záéíóúñ]", "", word)
        if kept and letters and any(char.islower() for char in letters):
            break
        kept.append(word)
    heading = re.sub(r"-\s*(?=[A-ZÁÉÍÓÚÑ])", "", " ".join(kept))
    heading = re.sub(r"\s+", " ", heading).strip()
    leftover = " ".join(words[len(kept):])
    heading = _heading_case(heading).rstrip(" ,;:")
    if len(heading) < 20:
        return "", 0, ""
    if len(heading) > 90:
        heading = heading[:90]
        cut = heading.rfind(" ")
        if cut > 40:
            heading = heading[:cut]
        heading = heading.rstrip(" ,;:") + "…"
    return heading, 1, leftover


def _roman(number):
    if number <= len(ROMAN):
        return ROMAN[number - 1]
    symbols = [(1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"),
               (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"),
               (5, "V"), (4, "IV"), (1, "I")]
    out = ""
    for value, symbol in symbols:
        while number >= value:
            out += symbol
            number -= value
    return out


PAGE_NUMBER = re.compile(r"^[ \t]*\d{1,4}[ \t]*$")


def _is_continuation(raw, match):
    """Un encabezado seguido de un número de página es una cabecera de página."""
    for line in raw[match.end():match.end() + 60].split("\n"):
        line = line.strip()
        if line:
            return bool(PAGE_NUMBER.match(line))
    return False


def _body_chapters(raw, min_chars=900):
    """Parte un OCR por encabezados de capítulo, descartando el índice.

    El índice va antes del texto; el cuerpo arranca en el primer
    encabezado de capítulo con sustancia debajo. Las cabeceras de
    página repiten el rótulo del capítulo en medio del texto.
    """
    matches = list(CAP_RE.finditer(raw))
    if not matches:
        return []
    spans = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(raw)
        paragraphs = _ocr_paragraphs(raw[match.end():end])
        spans.append((match, paragraphs, sum(len(p) for p in paragraphs)))
    start = next((i for i, span in enumerate(spans) if span[2] >= min_chars), 0)
    parts = [(m.start(), PART_WORDS.get(m.group(1).upper(), 1)) for m in PART_RE.finditer(raw)]
    chapters = []
    part, counter = 1, 0
    for index in range(start, len(spans)):
        match, paragraphs, _ = spans[index]
        if chapters and _is_continuation(raw, match):
            chapters[-1][1].extend(paragraphs)
            continue
        before = [value for position, value in parts if position < match.start()]
        if before and before[-1] != part:
            part, counter = before[-1], 0
        counter += 1
        label = "Capítulo %d" % counter
        if part > 1:
            label = "Parte %d · %s" % (part, label)
        heading, used, extra = _heading_from(paragraphs)
        if heading:
            label += " · " + heading
            paragraphs = paragraphs[used:]
            if extra:
                paragraphs = [extra] + paragraphs
        chapters.append([label, paragraphs])
    return [(label, paragraphs) for label, paragraphs in chapters]


def vida_santa_teresa():
    chapters = []
    for numeral in ROMAN:
        page = "Su vida (Santa Teresa de Jesús)/Capítulo " + numeral
        data = ws_get({"action": "parse", "page": page, "prop": "text", "format": "json"})
        markup = data.get("parse", {}).get("text", {}).get("*", "")
        if not markup:
            print("  falta", page, flush=True)
            continue
        paragraphs = html_paragraphs(markup)
        start = next((i for i, p in enumerate(paragraphs)
                      if re.match(r"(?i)CAP[IÍ]TULO\b", p)), 0)
        body = [p for p in paragraphs[start:] if not p.startswith("↑")]
        if body and re.match(r"(?i)CAP[IÍ]TULO\b", body[0]):
            body = body[1:]
        chapters.append(("Capítulo " + numeral, body))
        print("  Vida cap", numeral, len(body), flush=True)
        time.sleep(1)
    return chapters


def poesias_juan_de_la_cruz():
    pages = [("Noche oscura", "Noche oscura"),
             ("Cántico espiritual", "Cántico espiritual"),
             ("Llama de amor viva", "Llama de amor viva")]
    chapters = []
    for page, label in pages:
        data = ws_get({"action": "parse", "page": page, "prop": "text", "format": "json"})
        markup = data.get("parse", {}).get("text", {}).get("*", "")
        paragraphs = [p for p in html_paragraphs(markup)
                      if not p.startswith("↑") and not (len(p) < 30 and " " not in p)]
        chapters.append((label, paragraphs))
        print("  Poesía", label, len(paragraphs), flush=True)
        time.sleep(1)
    return chapters


def _cached(identifier):
    path = os.path.join(CACHE_DIR, "arise-%s.txt" % identifier)
    if os.path.exists(path):
        with open(path, encoding="utf8") as handle:
            return handle.read()
    text = archive_text(identifier)
    if text and CACHE_DIR:
        with open(path, "w", encoding="utf8") as handle:
            handle.write(text)
    return text


def _roman_value(token):
    """Valor de un número romano, tolerante con los errores del OCR."""
    token = unicodedata.normalize("NFKD", token).encode("ascii", "ignore").decode()
    token = re.sub(r"[^A-Z]", "", token.upper()).replace("!", "I")
    if not token:
        return None
    values = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
    total = previous = 0
    for char in reversed(token):
        if char not in values:
            return None
        value = values[char]
        if value < previous:
            total -= value
        else:
            total += value
            previous = value
    return total or None


def _strip_notes(body):
    """Quita los párrafos de nota al pie y los marcadores (n) del texto."""
    kept = []
    for chunk in re.split(r"\n\s*\n", body):
        lines = [line.strip() for line in chunk.split("\n") if line.strip()]
        if lines and NOTE_LINE.match(lines[0]):
            continue
        kept.append(chunk)
    return re.sub(r"\((\d{1,2})\)", "", "\n\n".join(kept))


def _numbered_chapters(text, heading, label, min_chars=600):
    """Parte un OCR por encabezados numerados en orden creciente.

    Las cabeceras de página repiten el rótulo del capítulo a mitad de
    texto; se detectan porque el número no crece.
    """
    matches = list(heading.finditer(text))
    chapters = []
    last = 0
    for index, match in enumerate(matches):
        stop = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        paragraphs = _ocr_paragraphs(_strip_notes(text[match.end():stop]))
        value = _roman_value(match.group(1))
        if chapters and (value is None or value <= last
                         or sum(len(p) for p in paragraphs) < min_chars):
            chapters[-1][1].extend(paragraphs)
            continue
        number = value or last + 1
        last = number
        numeral = _roman(number)
        title, used, extra = _heading_from(paragraphs)
        body = paragraphs[used:]
        if extra:
            body = [extra] + body
        chapters.append([label(numeral) + (" · " + title if title else ""), body])
    return [(name, paragraphs) for name, paragraphs in chapters]


CAMINO_ID = "BMC3ObrasDeSantaTeresaDeJessTomoIIICaminoDePerfecciin"
CAMINO_CAP = re.compile(r"(?m)^[ \t]*CAP[IÍ]TUL[OQ][ \t.]+([A-Za-z0-9]+)")
CAMINO_HEADER = re.compile(r"(?m)^[ \t]*CAMINO\s+\S+\s+PERFECCI\w*[!']?\s*$")


def camino_de_perfeccion():
    raw = _cached(CAMINO_ID)
    start = raw.find("PROLOGO")
    end = raw.find("APENDICES")
    body = PAGE_MARK.sub("\n", CAMINO_HEADER.sub("\n", raw[start:end]))
    first = CAMINO_CAP.search(body)
    prologue = re.sub(r"(?m)^[ \t]*PROLOGO[ \t]*\n", "", body[:first.start()], count=1)
    return ([("Prólogo", _ocr_paragraphs(_strip_notes(prologue)))]
            + _numbered_chapters(body[first.start():], CAMINO_CAP,
                                 lambda numeral: "Capítulo " + numeral))


SUBIDA_ID = "subida-del-monte-carmelo"
SUBIDA_LIBRO = re.compile(r"(?m)^[ \t]*(?:[_~\-—]\s*)?LIBRO (PRIMERO|SEGUNDO|TERCERO)\b")
SUBIDA_CAP = re.compile(r"(?m)^[ \t]*:? *[ \t]*\S{0,2}[ \t]*CAP[IÍ]TULO[ \t.]+([A-Z0-9]+)")
SUBIDA_END = re.compile(r"(?m)^[ \t]*FIN DE LA SUBIDA")
SUBIDA_HEAD = re.compile(r"(?m)^[ \t]*(?:(?:PROLOGO DE LOS EDITORES)|ARGUMENTO|(?:E )?CANCIONES|PR[ÓO]LOGO)\b[ \t.]*$")
SUBIDA_ROMAN = {"PRIMERO": "I", "SEGUNDO": "II", "TERCERO": "III"}
SUBIDA_ORDINAL = {"PRIMERO": 1, "SEGUNDO": 2, "TERCERO": 3, "CUARTO": 4, "QUINTO": 5,
                  "SEXTO": 6, "SÉPTIMO": 7, "SEPTIMO": 7, "OCTAVO": 8, "NOVENO": 9,
                  "DECIMO": 10, "UNDECIMO": 11, "DUODECIMO": 12}
SUBIDA_OCR = {"XIL": "XII", "1V": "IV"}


SUBIDA_TITLES = {"PROLOGODELOSEDITORES": "Prologo de los editores", "ARGUMENTO": "Argumento",
                 "ECANCIONES": "Canciones", "CANCIONES": "Canciones",
                 "PROLOGO": "Prologo", "PRÓLOGO": "Prólogo"}


def _subida_title(text):
    token = re.sub(r"[^A-ZÓÉÍ]", "", text.upper().replace(" ", ""))
    return SUBIDA_TITLES.get(token, text.strip())


def _subida_number(token):
    token = re.sub(r"[^A-Z0-9]", "", token.upper())
    for wrong, right in SUBIDA_OCR.items():
        token = token.replace(wrong, right)
    value = SUBIDA_ORDINAL.get(token)
    if value is None:
        value = _roman_value(token)
    return value


def subida_monte_carmelo():
    raw = _cached(SUBIDA_ID)
    finish = SUBIDA_END.search(raw)
    body = raw[:finish.start()] if finish else raw
    first = SUBIDA_LIBRO.search(body)
    front = list(SUBIDA_HEAD.finditer(body[:first.start()]))
    marks = [(match.end(), _subida_title(match.group(0)), "front", "") for match in front]
    marks += [(first.start() + match.end(), None, "libro", match.group(1))
              for match in SUBIDA_LIBRO.finditer(body[first.start():])]
    marks += [(first.start() + match.end(), None, "cap", match.group(1))
              for match in SUBIDA_CAP.finditer(body[first.start():])]
    marks.sort()
    chapters = []
    libro = ""
    for index, (end, title, kind, token) in enumerate(marks):
        stop = marks[index + 1][0] if index + 1 < len(marks) else len(body)
        if kind == "libro":
            libro = SUBIDA_ROMAN[token]
            continue
        paragraphs = _ocr_paragraphs(body[end:stop])
        if not paragraphs:
            continue
        if kind == "front":
            chapters.append((title, paragraphs))
            continue
        value = _subida_number(token)
        label = "Libro %s · Capítulo %s" % (libro, _roman(value) if value else "?")
        summary = paragraphs[0].strip(" .") if len(paragraphs[0]) < 300 else ""
        if summary:
            label += " · " + _truncate(summary, 80)
            paragraphs = paragraphs[1:]
        chapters.append((label, paragraphs))
    return chapters


EJERC_ID = "ignaciodeloyolaejerciciosespiritualesremoved"
EJERC_PARA = re.compile(r"^\[(\d{1,3})\][ \t]*")
EJERC_LIMIT = 16000
EJERC_IGNORE = {"TITULO"}
EJERC_FIX = {"MISTERIOS VIDA XTO": "MISTERIOS DE LA VIDA DE CRISTO",
             "REGLAS-1 a SEMANA": "REGLAS DE LA PRIMERA SEMANA",
             "REGLAS 2 a SEMANA": "REGLAS DE LA SEGUNDA SEMANA",
             "ANNOTACIONES PARA TOMAR ALGUNA INTELIGENCIA EN LOS EXERCICIOS "
             "SPIRITUALES QUE SE SIGUEN, Y PARA AYUDARSE, ASÍ EL QUE LOS HA DE DAR, "
             "COMO EL QUE LOS HA DE RESCIBIR.":
             "ANOTACIONES PARA ENTENDER LOS EJERCICIOS ESPIRITUALES"}


def _title_case(text):
    text = text.strip().capitalize()
    small = ("de ", "del ", "la ", "las ", "los ", "y ", "en ", "a ", "o ", "que ",
             "para ", "por ", "con ", "sin ", "el ")
    words = text.split(" ")
    for index, word in enumerate(words):
        if index and word.lower() in small:
            words[index] = word.lower()
    return " ".join(words)


EJERC_DANGLING = {"Y", "E", "O", "U", "DE", "DEL", "DA", "EN", "POR", "PARA", "A", "LA",
                  "EL", "LOS", "LAS", "UN", "UNA", "QUE", "QUI", "SI", "SE", "SU", "SUS",
                  "MI", "MIS", "TU", "LO", "LES", "LE", "NOS", "OS", "ME", "TE", "MAS",
                  "DESDE", "HASTA", "CON", "SIN", "SOBRE", "COMO", "ANSI", "NUM", "NÚM"}


def _ejerc_caps(line):
    return _uppercase_ratio(line) >= 0.8 and len(line) >= 4


def _ejerc_dangling(lines):
    """True si el bloque termina a media frase y el OCR partió un título."""
    if not lines or not _ejerc_caps(lines[-1]):
        return False
    text = " ".join(lines)
    return len(text) >= 30 and not text.rstrip().endswith(".")


def _ejerc_blocks(raw):
    """Agrupa el OCR en bloques: sección, título o cuerpo."""
    blocks = []
    for line in raw.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        match = EJERC_PARA.match(stripped)
        if match:
            blocks.append([stripped[match.end():]])
            continue
        if _ejerc_caps(stripped):
            if blocks and _ejerc_dangling(blocks[-1]):
                blocks[-1].append(stripped)
            else:
                blocks.append([stripped])
            continue
        if blocks:
            blocks[-1].append(stripped)
        else:
            blocks.append([stripped])
    return [" ".join(block) for block in blocks]


def _truncate(text, limit=90):
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text.rfind(" ", 0, limit)
    return text[:cut if cut > limit // 2 else limit].rstrip(" ,;:") + "…"


def _ejerc_title(text):
    """Separa el enunciado en mayúsculas del cuerpo de un bloque."""
    for match in re.finditer(r"[.!?](?:[ \t]|$)", text):
        head = text[:match.start() + 1].strip()
        if len(head) >= 12 and _uppercase_ratio(head) >= 0.8:
            return head, text[match.end():].strip()
    return "", text


def _ejerc_ords(text):
    for pattern, replacement in ((r"(?<![A-Za-zÁÉÍÓÚÑáéíóúñ0-9])[Ii][ ]?[Oo](?![A-Za-zÁÉÍÓÚÑáéíóúñ0-9])", "1.º"),
                                 (r"\b([1-9]) o\b", r"\1.º"),
                                 (r"\b([1-9])°", r"\1.º"),
                                 (r"\b([1-9]) (?=[Ss]obre\b)", r"\1.º ")):
        text = re.sub(pattern, replacement, text)
    return text


def _ejerc_label(text):
    text = re.sub(r",?\s*N[UÚ]M\.$", "", text.strip())
    text = _ejerc_ords(EJERC_FIX.get(text, text))
    return _title_case(_truncate(text))


def ejercicios_espirituales():
    blocks = _ejerc_blocks(_cached(EJERC_ID))
    chapters = []
    section = ""
    label = ""
    body = []
    seen = {}

    def flush():
        text = _ejerc_ords(" ".join(body).strip())
        if not text:
            return
        paragraphs = _ocr_paragraphs(text)
        if not paragraphs:
            return
        key = label or section
        seen[key] = seen.get(key, 0) + 1
        name = key if seen[key] == 1 else "%s (%d)" % (key, seen[key])
        chapters.append((name, paragraphs))

    for text in blocks:
        title, rest = _ejerc_title(text)
        if not title:
            if _uppercase_ratio(text) >= 0.8 and len(text) >= 6:
                if text not in EJERC_IGNORE:
                    new_section = _ejerc_label(text)
                    if new_section == section:
                        continue
                    flush()
                    body = []
                    section = new_section
                    label = new_section
                continue
            body.append(rest or text)
            if sum(len(part) for part in body) > EJERC_LIMIT:
                flush()
                body = []
            continue
        new_label = _ejerc_label(title)
        if section:
            new_label = section + " · " + new_label
        if new_label == label:
            body.extend([rest] if rest else [])
            continue
        flush()
        label = new_label
        body = [rest] if rest else []
    flush()
    return chapters


def combate_espiritual():
    raw = _cached("elcombateespiritualpadrelorenzoscupolitraduccionmodernaperovalida")
    return _body_chapters(raw)


def introduccion_vida_devota():
    raw = _cached("introduccion-a-la-vida-devota-ano-1793")
    return _body_chapters(raw)


CAUSSADE_ID = "33528733-caussade-jean-pierre-abandono-en-providencia"
CAUSSADE_CAP = re.compile(r"(?m)^[ \t]*Cap[íi]tulo\b[^\n]*")
CAUSSADE_TOC = re.compile(r"^(?:(\d{1,2})\s*\.)?\s*\.?\s+(.+)$")


def _caussade_toc(front):
    entries = []
    for line in front.split("\n"):
        line = line.strip()
        match = CAUSSADE_TOC.match(line)
        if match and (line.startswith(".") or line[0].isdigit()):
            entries.append(match.group(2).strip())
        elif entries and line:
            entries[-1] += " " + line
    return [re.sub(r"\s*\.\s*$", "", entry) for entry in entries]


def caussade_abandono():
    raw = _cached(CAUSSADE_ID)
    matches = list(CAUSSADE_CAP.finditer(raw))
    toc = _caussade_toc(raw[:matches[0].start()] if matches else raw)
    chapters = []
    for index, match in enumerate(matches):
        stop = matches[index + 1].start() if index + 1 < len(matches) else len(raw)
        paragraphs = _ocr_paragraphs(raw[match.end():stop])
        if not paragraphs:
            continue
        head, body = paragraphs[0], paragraphs[1:]
        title = head
        for entry in toc:
            if head.lower().startswith(entry.lower()):
                title = entry
                rest = head[len(entry):].strip()
                if rest:
                    body = [rest] + body
                break
        label = "Capítulo %s" % _roman(index + 1)
        if title:
            label += " · " + _truncate(title, 90)
        chapters.append((label, body))
    return chapters


MONTFORT_ID = "tratado-de-la-verdadera-devocion-a-la-santisima-virgen_202606"
MONTFORT_PARTE = re.compile(r"(?m)^[ \t]*(PRIMERA|SEGUNDA|TERCERA)[ \t]+PARTE[ \t]*$")
MONTFORT_CAP = re.compile(r"(?m)^[ \t]*CAP[IÍ]TULO[ \t.]+[A-Za-z0-9]+")
MONTFORT_ART_RAW = re.compile(r"(?m)^([ \t]*)ART[IÍ]CULO[ \t.]+[A-Za-z0-9]+[ \t]*")
MONTFORT_ART1 = re.compile(r"^Artículo I\b")
MONTFORT_PREF = re.compile(r"(?m)^[ \t]*PREFACIO DEL PADRE FABER[ \t]*$")
MONTFORT_PARTE_NOMBRE = {"PRIMERA": "Primera Parte", "SEGUNDA": "Segunda Parte",
                         "TERCERA": "Tercera Parte"}
MONTFORT_FIX = {"devocion": "devoción", "Devocion": "Devoción",
                "Vizgen": "Virgen", "Santisima": "Santísima", "santisima": "santísima"}


def _montfort_title(text):
    text = text.strip().strip(".·").strip()
    for wrong, right in MONTFORT_FIX.items():
        text = text.replace(wrong, right)
    return text


def _montfort_is_orphan(text):
    if len(text) > 90 or len(text.split()) < 2:
        return False
    if text[0].isdigit() or text.isupper():
        return False
    return True


def _montfort_mark(text):
    """Reescribe los rótulos 'ARTICULO <ocr>' como 'Artículo <romano>' consecutivos.

    El numeral romano evita el dígito y así el rótulo sobrevive al filtro de
    mobiliario de _ocr_paragraphs (que descarta líneas cortas con número).
    """
    counter = iter(range(1, 1000))
    def replace(match):
        return "%sArtículo %s" % (match.group(1), _roman(next(counter)))
    return MONTFORT_ART_RAW.sub(replace, text)


def montfort_verdadera_devocion():
    raw = _cached(MONTFORT_ID)
    partes = list(MONTFORT_PARTE.finditer(raw))
    caps = [m for m in MONTFORT_CAP.finditer(raw)
            if partes and m.start() >= partes[0].start()]
    chapters = []
    counts = {}
    prefacio = MONTFORT_PREF.search(raw)
    if prefacio and partes:
        body = _ocr_paragraphs(raw[prefacio.end():partes[0].start()])
        if body:
            chapters.append(("Prefacio del P. Faber", body))
    for index, match in enumerate(caps):
        stop = caps[index + 1].start() if index + 1 < len(caps) else len(raw)
        paragraphs = _ocr_paragraphs(_montfort_mark(raw[match.end():stop]))
        if not paragraphs:
            continue
        parte = ""
        for candidate in partes:
            if candidate.start() < match.start():
                parte = MONTFORT_PARTE_NOMBRE[candidate.group(1)]
        parts = [(_montfort_title(paragraphs[0]), paragraphs[1:])]
        body = parts[0][1]
        for position in range(len(body)):
            if (position + 1 < len(body) and MONTFORT_ART1.match(body[position + 1])
                    and _montfort_is_orphan(body[position])):
                parts = [(parts[0][0], body[:position]),
                         (_montfort_title(body[position]), body[position + 1:])]
                break
        for title, chapter_body in parts:
            counts[parte] = counts.get(parte, 0) + 1
            label = "%s · Capítulo %s" % (parte, _roman(counts[parte])) if parte \
                else "Capítulo %s" % _roman(counts[parte])
            if title:
                label += " · " + _truncate(title, 90)
            chapters.append((label, chapter_body))
    return chapters


BOOKS = [
    ("vida-santa-teresa", "Vida", "Santa Teresa de Jesús", vida_santa_teresa),
    ("poesias-juan-de-la-cruz", "Poesía mística", "San Juan de la Cruz", poesias_juan_de_la_cruz),
    ("combate-espiritual", "Combate espiritual", "Lorenzo Scupoli", combate_espiritual),
    ("introduccion-vida-devota", "Introducción a la vida devota", "San Francisco de Sales",
     introduccion_vida_devota),
    ("camino-de-perfeccion", "Camino de perfección", "Santa Teresa de Jesús",
     camino_de_perfeccion),
    ("subida-del-monte-carmelo", "Subida del monte Carmelo", "San Juan de la Cruz",
     subida_monte_carmelo),
    ("ejercicios-espirituales", "Ejercicios espirituales", "San Ignacio de Loyola",
     ejercicios_espirituales),
    ("abandono-divina-providencia", "El abandono en la Divina Providencia",
     "Jean Pierre de Caussade", caussade_abandono),
    ("montfort-verdadera-devocion", "Tratado de la verdadera devoción",
     "San Luis María Grignion de Montfort", montfort_verdadera_devocion),
]


def main(destination, only=()):
    os.makedirs(destination, exist_ok=True)
    for slug, title, author, loader in BOOKS:
        if only and slug not in only:
            continue
        print("==>", title, flush=True)
        chapters = loader()
        count = build(os.path.join(destination, slug + ".epub"), title, author, chapters)
        size = os.path.getsize(os.path.join(destination, slug + ".epub"))
        print("    %d capítulos, %.0f kB" % (count, size / 1024), flush=True)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "build", sys.argv[2:])
