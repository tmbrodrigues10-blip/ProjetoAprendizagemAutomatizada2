"""Recolha de acórdãos da DGSI e extração dos factos provados e da pena.

Uso (Colab):
  !pip install requests beautifulsoup4 pandas
  !python recolha.py "URL_DA_LISTA_OU_PESQUISA" --max 500
Correr uma vez por cada Relação. O URL é copiado da barra do browser.
As páginas ficam em cache (pasta html/), por isso pode ser interrompido e retomado.
"""
import argparse, hashlib, re, time
from itertools import zip_longest
from pathlib import Path
from urllib.parse import urljoin

import pandas as pd
import requests
from bs4 import BeautifulSoup

CACHE = Path("html")
PAUSA = 6        # segundos entre pedidos
MAX_SEGUIDAS = 5  # parar se o site continuar a recusar
DOC = re.compile(r"/jt\w+\.nsf/[0-9a-f]{32}/[0-9a-f]{32}\?opendocument", re.I)
INICIO = re.compile(
    r"(factos\s+(dados\s+como\s+)?provados|(consider\w+|deu\w*)\s+(como\s+)?(provad|assente)\w*"
    r"|mat[ée]ria\s+de\s+facto\s+provada)", re.I)
FIM = re.compile(r"(factos?\s+n[ãa]o\s+provad|n[ãa]o\s+se\s+(provou|provaram)|motiva[çc][ãa]o\s+d[ae]"
                 r"|fundamenta[çc][ãa]o\s+da\s+(decis[ãa]o|mat[ée]ria|convic))", re.I)
EXT = r"(?:\s*\([^)]{1,30}\))?"          # "2 (dois) anos"
DUR = (rf"(?:(\d{{1,2}}){EXT}\s*anos?(?:\s*(?:e|,)\s*(\d{{1,2}}){EXT}\s*m[êe]s(?:es)?)?"
       rf"|(\d{{1,3}}){EXT}\s*m[êe]s(?:es)?)")
UNICA = re.compile(rf"pena\s+[úu]nica\s+(?:conjunta\s+)?de\s+{DUR}", re.I)
PENA = re.compile(rf"(?:na\s+pena\s+de\s+{DUR}\s+de\s+pris[ãa]o|na\s+pena\s+de\s+pris[ãa]o\s+de\s+{DUR})", re.I)
MENCAO = re.compile(r"\bpenas?\b|\bpris[ãa]o\b|\bmulta\b", re.I)
# apanha também listas: "artigos 203.º, n.º 1 e 204.º"
ARTIGO = re.compile(r"\b(?:artigos?|arts?\.)\s*(\d{2,3}\s*\.?\s*º(?:(?:\s*,\s*|\s+e\s+)(?:n\.?\s*º\s*\d+|al[íi]nea\s+\w\)|\d{2,3}\s*\.?\s*º))*)", re.I)


def no_cache(url):
    return CACHE / (hashlib.md5(url.encode()).hexdigest() + ".html")


def descarregar(sessao, url):
    CACHE.mkdir(exist_ok=True)
    f = no_cache(url)
    if f.exists():
        return f.read_text(encoding="utf-8")
    for pausa in (30, 120, None):
        time.sleep(PAUSA)  # não sobrecarregar o servidor
        try:
            r = sessao.get(url, timeout=60)
            r.raise_for_status()
            break
        except requests.RequestException:
            if pausa is None:
                raise
            print(f"  sem resposta, espero {pausa}s", flush=True)
            time.sleep(pausa)
    r.encoding = r.apparent_encoding
    f.write_text(r.text, encoding="utf-8")
    return r.text


def listar(sessao, url, maximo):
    docs, vistas = [], set()
    while url and url not in vistas and len(docs) < maximo:
        vistas.add(url)
        if Path(url).is_file():  # página de resultados guardada com Ctrl+S
            html = Path(url).read_bytes()
            url = "https://www.dgsi.pt/jtrp.nsf/pesquisa" if b"jtrp.nsf" in html else "https://www.dgsi.pt/"
        else:
            html = descarregar(sessao, url)
        sopa = BeautifulSoup(html, "html.parser")
        seguinte = None
        for a in sopa.find_all("a", href=True):
            alvo = urljoin(url, a["href"]).split("&Highlight")[0]
            if DOC.search(alvo) and alvo not in docs:
                docs.append(alvo)
            texto = a.get_text(" ", strip=True).lower()
            if "seguinte" in texto or "next" in texto or a.find("img", alt=re.compile("seguinte|next", re.I)):
                seguinte = alvo
        url = seguinte
        print(f"{len(docs)} links")
    return docs[:maximo]


def meses(m):
    g = m.groups()
    for i in range(0, len(g), 3):
        anos, resto, so_meses = g[i:i + 3]
        if anos:
            return 12 * int(anos) + int(resto or 0)
        if so_meses:
            return int(so_meses)


# títulos reconhecidos linha a linha (evita menções nas alegações do recurso)
NUM = r"""^[\s«“"'*]*(?:(?:[IVX]{1,6}|\d{1,2}|[A-Za-z])(?:\.\d{1,2}){0,3}(?:\s*[.)\-–—_]{1,3}\s*|\s+)){0,3}[\s«“"'*]*"""
TITULO = re.compile(NUM + r"(?:factos\s+(?:dados\s+como\s+)?(?:provados|assentes)|(?:da\s+)?(?:mat[ée]ria\s+de\s+facto|factualidade)\s+(?:dada\s+como\s+)?(?:provada|assente))"
                    r"(?:\s*\([^)]*\))?(?:\s+(?:com|na|no|pel[ao]|do|da)\b[^.;]{0,60})?\s*[:.]?\s*$", re.I)
FRASE = re.compile(r"(?:prov|assent|factos|mat[ée]ria).*:\s*$", re.I)
INTRO = re.compile(r"(?:result\w+|consider\w+|deu|deram|julg\w+|mostram|encontram)\b.{0,60}?(?:provad|assente)|(?:provad[oa]s?|assentes?)\s+(?:os\s+seguintes|a\s+seguinte)", re.I)
PARAR = re.compile(NUM + r"(?:(?:dos\s+)?factos?\s+n[ãa]o\s+(?:se\s+)?(?:provad|apurad|demonstrad)|(?:da\s+)?(?:mat[ée]ria(?:\s+de\s+facto)?|factualidade)\s+n[ãa]o\s+provada"
                   r"|n[ãa]o\s+(?:resultaram|se\s+(?:provou|provaram)|ficou\s+provado|se\s+consideram)|(?:da\s+)?motiva[çc][ãa]o|(?:da\s+)?fundamenta[çc][ãa]o\s+(?:da|de\s+direito|jur[íi]dica)|convic[çc][ãa]o)", re.I)


def bloco_factos(texto):
    """(início, fim) do bloco de factos provados, ou None."""
    linhas = texto.split("\n")
    pos, p = [], 0
    for l in linhas:
        pos.append(p)
        p += len(l) + 1
    blocos = []
    for i, l in enumerate(linhas):
        c = l.strip()
        if not c or len(c) > 250 or re.search(r"n[ãa]o\s+(?:\w+\s+)?provad", c, re.I):
            continue
        if not (TITULO.match(c) or (FRASE.search(c) and INTRO.search(c))):
            continue
        for j in range(i + 1, len(linhas)):
            if PARAR.match(linhas[j].strip()):
                corpo = texto[pos[i] + len(l):pos[j]]
                if 100 <= len(corpo.split()) <= 15000:
                    blocos.append((pos[i] + len(l), pos[j]))
                break
    # o primeiro bloco válido é o da decisão recorrida
    return blocos[0] if blocos else None


# penas de condenações anteriores (certificado do registo criminal)
ANTECEDENTE = re.compile(r"transitad|tr[âa]nsito\s+em\s+julgado|foi\s+(?:o\s+arguido\s+|a\s+arguida\s+)?(?:j[áa]\s+)?condenad[oa]\s+(?:em|por|pela)|"
                         r"foi\s+condenad[oa],?\s+no\s+[âa]mbito|por\s+(?:senten[çc]a|ac[óo]rd[ãa]o|decis[ãa]o)\s+(?:de|datad|proferid)|sofreu\s+as\s+seguintes|antecedentes|registo\s+criminal", re.I)


def anterior(texto, m):
    antes = re.split(r"de\s+pris[ãa]o", texto[max(0, m.start() - 350):m.start()])[-1]
    depois = texto[m.end():m.end() + 120].split("\n")[0]
    return bool(ANTECEDENTE.search(antes) or ANTECEDENTE.search(depois))


def extrair_pena(texto):
    """Última pena única; na falta dela, a última pena nominal. Rever à mão!"""
    for padrao, tipo in ((UNICA, "unica"), (PENA, "simples")):
        achados = [m for m in padrao.finditer(texto) if not anterior(texto, m)]
        if achados:
            m = achados[-1]
            return meses(m), tipo, texto[max(0, m.start() - 200):m.end() + 100]
    return None, None, None


CRIMES = {  # todos os padrões têm de aparecer junto à pena
    "homicidio_tentado": [r"homic[íi]dio", r"tentad|tentativa"],
    "violencia_domestica": [r"viol[êe]ncia\s+dom[ée]stica"],
    "furto_qualificado": [r"furto\s+qualificado"],
    "roubo": [r"\broubos?\b"],
    "trafico": [r"tr[áa]fico"],
}


def pena_do_crime(texto, crime):
    """Última pena parcelar com o nome do crime por perto."""
    achado = (None, None)
    for m in PENA.finditer(texto):
        if anterior(texto, m):
            continue
        antes = texto[max(0, m.start() - 350):m.start()]
        # só o que vem depois da pena anterior, para não herdar o crime dela
        antes = re.split(r"de\s+pris[ãa]o", antes)[-1]
        if all(re.search(p, antes, re.I) for p in CRIMES[crime]):
            achado = (meses(m), antes + texto[m.start():m.end()])
    return achado


def limpar_input(factos):
    # remove frases que falem de penas (inclui antecedentes): evita leakage
    frases = re.split(r"(?<=[.;])\s+|\n+", factos)
    return " ".join(f for f in frases if not MENCAO.search(f))


def processar(html, url, crime="homicidio_tentado"):
    sopa = BeautifulSoup(re.sub(r"[\r\n]+", " ", html), "html.parser")
    for t in sopa(["script", "style"]):
        t.decompose()
    for t in sopa(["br", "p", "div", "tr", "li", "table"]):
        t.insert_before("\n")
        t.append("\n")
    # sem separador: o realce das palavras pesquisadas não parte as palavras
    texto = sopa.get_text("").replace("\xa0", " ")
    proc = re.search(r"Processo:\s*\n*\s*([\w./-]+)", texto)
    bloco = bloco_factos(texto)
    factos, resto = None, texto
    if bloco:
        factos = texto[bloco[0]:bloco[1]].strip(" :.\n")
        # penas dentro dos factos provados são antecedentes: não contam
        resto = texto[:bloco[0]] + "\n" + texto[bloco[1]:]
    # apensos (-A.L1, -B.C1...) decidem incidentes, não a pena
    if proc and re.search(r"-[A-Z]{1,2}\.[A-Z]+\d", proc.group(1)):
        factos, resto = None, ""
    pena, tipo, contexto = extrair_pena(resto)
    ph, ctx_h = pena_do_crime(resto, crime)
    return {
        "url": url,
        "processo": proc.group(1) if proc else None,
        "factos": limpar_input(factos) if factos else None,
        "artigos": " ".join(sorted({n for g in ARTIGO.findall(texto[-5000:])
                                   for n in re.findall(r"(?<!n\.º )(?<!\d)(\d{2,3})\s*\.?\s*º", g)}, key=int)),
        "pena_meses": pena,
        "tipo_pena": tipo,
        "contexto_pena": contexto,
        "crime": crime,
        "pena_crime": ph,
        "contexto_crime": ctx_h,
    }


TRIBUNAIS = ["porto", "lisboa", "coimbra", "guimaraes", "evora"]
FICHEIROS = {"homicidio": "homicidio_tentado", "vd": "violencia_domestica",
             "furto": "furto_qualificado", "roubo": "roubo", "trafico": "trafico"}


def gravar(linhas, saida):
    if not linhas:
        return
    df = pd.DataFrame(linhas)
    if Path(saida).exists():
        df = pd.concat([pd.read_csv(saida, dtype={"artigos": str}), df])
    df.drop_duplicates(["url", "crime"], keep="last").to_csv(saida, index=False)
    linhas.clear()


def recolher(sessao, filas, saida, cada=20):
    """Um acórdão de cada ficheiro à vez, para a amostra ficar variada."""
    linhas, seguidas, falhas, n = [], 0, 0, 0
    try:
        for ronda in zip_longest(*filas):
            for item in filter(None, ronda):
                url, crime, tribunal = item
                try:
                    linha = processar(descarregar(sessao, url), url, crime)
                except requests.RequestException as e:
                    print("falhou", url, type(e).__name__, flush=True)
                    seguidas += 1
                    falhas += 1
                    if seguidas >= MAX_SEGUIDAS:
                        print("PAREI: o site está a recusar os pedidos. Tentar mais tarde.")
                        return
                    continue
                seguidas = 0
                linha["tribunal"] = tribunal
                linhas.append(linha)
                n += 1
                if n % cada == 0:
                    gravar(linhas, saida)
                    print(f"gravados {n} (falhas: {falhas})", flush=True)
    finally:  # também grava se a célula for interrompida
        gravar(linhas, saida)
        print(f"fim: {n} processados, {falhas} falhas")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--max", type=int, default=100, help="máximo por ficheiro")
    p.add_argument("--so-cache", action="store_true", help="reprocessar sem pedir nada à DGSI")
    p.add_argument("--saida", default="dados.csv")
    p.add_argument("--pasta", default=".", help="pasta com as páginas de pesquisa")
    a = p.parse_args()
    s = requests.Session()
    s.headers["User-Agent"] = "projeto academico ML II"
    faltam, filas = [], []
    # nomes sem distinguir maiúsculas de minúsculas
    paginas = {f.name.lower(): str(f) for f in Path(a.pasta).glob("*.[hH][tT][mM][lL]")}
    for tribunal in TRIBUNAIS:
        for curto, crime in FICHEIROS.items():
            ficheiro = f"{tribunal}_{curto}.html"
            caminho = paginas.get(ficheiro)
            if not caminho:
                faltam.append(ficheiro)
                continue
            links = listar(s, caminho, a.max)
            if a.so_cache:
                links = [u for u in links if no_cache(u).exists()]
            filas.append([(u, crime, tribunal) for u in links])
    recolher(s, filas, a.saida, cada=1000 if a.so_cache else 20)
    print("Ficheiros em falta:", faltam or "nenhum")
    if not Path(a.saida).exists():
        raise SystemExit("Nada recolhido: confirmar os nomes dos ficheiros.")
    df = pd.read_csv(a.saida)
    cand = df[df.factos.notna() & df.pena_crime.notna()]
    # a mesma pena atribuída a dois crimes é ambígua: excluir
    cand = cand[~cand.duplicated(["url", "pena_crime"], keep=False)]
    cand = cand.drop_duplicates("url")  # um acórdão, uma linha
    cand.to_csv("candidatos.csv", index=False)
    print(f"total={len(df)} candidatos={len(cand)}")
    print(cand.groupby(["tribunal", "crime"]).size())


if __name__ == "__main__":
    main()
